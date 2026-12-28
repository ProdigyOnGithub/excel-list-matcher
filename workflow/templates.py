"""Template parsing and Excel output writing implementations."""

from pathlib import Path
import re
from typing import Dict, List, Optional
import openpyxl
import pandas as pd

from workflow.schemas import TemplateSchema, detect_image_columns

_KNOWN_HEADER_HINTS = {
    "sku",
    "skucode",
    "vendorsku",
    "vendorskucode",
    "productid",
    "title",
    "name",
    "brand",
    "color",
    "colour",
    "size",
    "price",
    "mrp",
    "image",
    "img",
    "frontimage",
    "sideimage",
    "backimage",
    "mainimageurl",
    "hsn",
    "description",
    "gender",
    "category",
}


class TemplateParser:
    """Inspects a user-uploaded Excel template and extracts its TemplateSchema."""

    @staticmethod
    def _clean_row_values(row_vals) -> List[str]:
        return [str(v).strip() if v is not None else "" for v in row_vals]

    def detect_header_row(
        self, file_path: str, sheet_name: Optional[str] = None, max_scan_rows: int = 15
    ) -> int:
        """Detect the 0-based row index containing the actual target column headers."""
        path = Path(file_path)
        if not path.is_file():
            raise FileNotFoundError(f"Template file not found: {file_path}")

        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            ws = wb[sheet_name] if sheet_name else wb.active
            best_row = 0
            best_score = (-1, -1)

            for idx, row_vals in enumerate(
                ws.iter_rows(min_row=1, max_row=max_scan_rows, values_only=True)
            ):
                cleaned = [val for val in self._clean_row_values(row_vals) if val]
                if not cleaned:
                    continue
                distinct_count = len(set(cleaned))
                hint_hits = sum(
                    1
                    for val in cleaned
                    if re.sub(r"[^a-z0-9]+", "", val.lower()) in _KNOWN_HEADER_HINTS
                )
                score = (distinct_count, hint_hits)
                if score > best_score:
                    best_score = score
                    best_row = idx

            return best_row
        finally:
            wb.close()

    def parse(
        self,
        file_path: str,
        header_row: Optional[int] = None,
        sheet_name: Optional[str] = None,
    ) -> TemplateSchema:
        """Parse the template workbook into an ordered TemplateSchema."""
        path = Path(file_path)
        if not path.is_file():
            raise FileNotFoundError(f"Template file not found: {file_path}")

        hdr_idx = (
            int(header_row)
            if header_row is not None
            else self.detect_header_row(str(path), sheet_name=sheet_name)
        )
        if hdr_idx < 0:
            raise ValueError("header_row must be >= 0")

        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            ws = wb[sheet_name] if sheet_name else wb.active
            rows = list(ws.iter_rows(min_row=1, max_row=hdr_idx + 1, values_only=True))
            if hdr_idx >= len(rows):
                raise ValueError(
                    f"Header row index {hdr_idx} is out of bounds for template '{path.name}'."
                )

            header_vals = self._clean_row_values(rows[hdr_idx])
            target_columns = [col for col in header_vals if col]
            if not target_columns:
                raise ValueError(
                    f"No target columns found on header row {hdr_idx} of '{path.name}'."
                )

            category_headers: List[str] = []
            if hdr_idx > 0:
                cat_vals = self._clean_row_values(rows[hdr_idx - 1])
                category_headers = [val for val in cat_vals if val]

            selected_sheet = ws.title
        finally:
            wb.close()

        return TemplateSchema(
            template_id="",
            sheet_name=selected_sheet,
            header_row_index=hdr_idx,
            category_headers=category_headers,
            target_columns=target_columns,
            template_file_path=str(path),
            image_columns=detect_image_columns(target_columns),
        )


class ExcelWriter:
    """Exports the transformed DataFrame to an Excel file matching TemplateSchema."""

    def write(self, df: pd.DataFrame, output_path: str, schema: TemplateSchema) -> None:
        """Write transformed output, preserving template structure when template_file_path exists."""
        dest = Path(output_path)
        dest.parent.mkdir(parents=True, exist_ok=True)

        if schema.template_file_path and Path(schema.template_file_path).is_file():
            self._write_cloning_template(df, str(dest), schema)
        else:
            self._write_flat_excel(df, str(dest))

    def _write_cloning_template(
        self, df: pd.DataFrame, output_path: str, schema: TemplateSchema
    ) -> None:
        """Clone the original template workbook, clear sample rows, and populate data rows."""
        wb = openpyxl.load_workbook(schema.template_file_path)
        try:
            ws = (
                wb[schema.sheet_name]
                if schema.sheet_name and schema.sheet_name in wb.sheetnames
                else wb.active
            )
            header_row_1idx = schema.header_row_index + 1

            col_positions: Dict[str, int] = {}
            for col_idx in range(1, ws.max_column + 1):
                raw_header = ws.cell(row=header_row_1idx, column=col_idx).value
                if raw_header is None:
                    continue
                cleaned = str(raw_header).strip()
                if cleaned and cleaned not in col_positions:
                    col_positions[cleaned] = col_idx

            if ws.max_row > header_row_1idx:
                ws.delete_rows(header_row_1idx + 1, ws.max_row - header_row_1idx)

            clean_df = df.astype(object).where(df.notna(), "")
            for row_offset, (_, series_row) in enumerate(clean_df.iterrows(), start=1):
                excel_row = header_row_1idx + row_offset
                for col_name in schema.target_columns:
                    col_idx = col_positions.get(col_name)
                    if col_idx is None:
                        continue
                    val = series_row.get(col_name, "")
                    ws.cell(row=excel_row, column=col_idx, value=val)

            wb.save(output_path)
        finally:
            wb.close()

    def _write_flat_excel(self, df: pd.DataFrame, output_path: str) -> None:
        """Write a flat single-header Excel workbook."""
        clean_df = df.astype(object).where(df.notna(), "")
        clean_df.to_excel(output_path, index=False)
