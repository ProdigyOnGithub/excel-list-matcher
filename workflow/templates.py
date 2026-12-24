"""Template parsing and Excel output writing interfaces."""

from typing import Optional
import pandas as pd

from workflow.schemas import TemplateSchema


class TemplateParser:
    """Inspects a user-uploaded Excel template and extracts its TemplateSchema."""

    def detect_header_row(self, file_path: str) -> int:
        """Detect which row contains the actual target column headers."""
        raise NotImplementedError

    def parse(self, file_path: str, header_row: Optional[int] = None) -> TemplateSchema:
        """Parse the template workbook into an ordered TemplateSchema."""
        raise NotImplementedError


class ExcelWriter:
    """Exports the transformed DataFrame to an Excel file matching TemplateSchema."""

    def write(self, df: pd.DataFrame, output_path: str, schema: TemplateSchema) -> None:
        """Write transformed output, preserving template structure when configured."""
        raise NotImplementedError

    def _write_cloning_template(
        self, df: pd.DataFrame, output_path: str, schema: TemplateSchema
    ) -> None:
        """Clone the original template workbook and populate data rows."""
        raise NotImplementedError

    def _write_flat_excel(self, df: pd.DataFrame, output_path: str) -> None:
        """Write a flat single-header Excel workbook."""
        raise NotImplementedError
