"""Standalone service for inspecting a product's images in a processed file, staging AI angles, approving, and updating the processed file."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
from typing import Dict, List, Optional, Tuple, Union
import uuid

import openpyxl
import pandas as pd
from PIL import Image

from workflow.image_pipeline.pipeline import ImageGenerationPipeline
from workflow.schemas import (
    SKUImageGenerationResult,
    SKUImageOption,
    StagedAngleImages,
    detect_image_columns,
)


class SKUImageGenerationService:
    """
    Operates strictly on the final processed Excel file (never raw data):
    1. Inspect image URLs present in the processed file for a given `sku_id`.
    2. Let the user choose a base image and exact angles to generate (max 4), staging them for review.
    3. Once the user selects and approves specific images, host ONLY those approved images
       and write their hosted URLs directly back into the processed Excel file.
    """

    DEFAULT_SKU_COLUMNS: Tuple[str, ...] = (
        "vendorSkuCode",
        "SKUCode",
        "sku",
        "SKU",
        "product_id",
        "Style ID",
        "Check",
        "Parent ID",
    )

    IMAGE_COLUMN_PATTERN = re.compile(
        r"^(front\s*image|side\s*image|back\s*image|detail\s*angle|look\s*shot\s*image|"
        r"additional\s*image\s*\d*|main_image_url|other_image_url\d*|"
        r"img\d*|thumb|thumbnail|image(\s*link|\s*url)?)$",
        re.IGNORECASE,
    )

    DEFAULT_ANGLE_COLUMN_ALIASES: Dict[str, Tuple[str, ...]] = {
        "side": ("Side Image", "side_image", "side", "Additional Image 1", "other_image_url1"),
        "back": ("Back Image", "back_image", "back", "Additional Image 2", "other_image_url2"),
        "detail": ("Detail Angle", "detail_angle", "detail", "other_image_url3"),
        "look_shot": ("Look Shot Image", "look_shot_image", "look_shot", "other_image_url4"),
        "three_quarter": ("Three Quarter Image", "three_quarter", "Additional Image 1", "other_image_url1"),
        "top_down": ("Top Down Image", "top_down", "Additional Image 2", "other_image_url2"),
    }

    def __init__(self, pipeline: ImageGenerationPipeline) -> None:
        self.pipeline = pipeline
        self._pending_batches: Dict[str, StagedAngleImages] = {}

    @classmethod
    def _find_header_row_and_columns(
        cls,
        ws,
        sku_column: Optional[str] = None,
        max_scan_rows: int = 5,
    ) -> Tuple[int, str, Dict[str, int]]:
        """Detect the header row in an openpyxl worksheet and return `(row_idx, sku_col_name, {col_name: col_idx})`."""
        candidate_sku_names = (
            [sku_column] if sku_column else list(cls.DEFAULT_SKU_COLUMNS)
        )

        for row_idx in range(1, min(ws.max_row, max_scan_rows) + 1):
            col_map: Dict[str, int] = {}
            lower_to_actual: Dict[str, str] = {}
            for col_idx in range(1, ws.max_column + 1):
                val = ws.cell(row=row_idx, column=col_idx).value
                if val is None:
                    continue
                header = str(val).strip()
                if header:
                    col_map[header] = col_idx
                    lower_to_actual.setdefault(header.lower(), header)

            for cand in candidate_sku_names:
                key = str(cand).strip().lower()
                if key in lower_to_actual:
                    return row_idx, lower_to_actual[key], col_map

        if sku_column:
            raise ValueError(
                f"SKU column '{sku_column}' was not found in the processed file."
            )
        raise ValueError(
            "Could not detect an SKU column in the processed file. Pass `sku_column` explicitly."
        )

    @classmethod
    def _load_processed_dataframe(
        cls,
        processed_file: Union[pd.DataFrame, str, Path],
        sku_column: Optional[str] = None,
        sheet_name: Optional[str] = None,
    ) -> Tuple[pd.DataFrame, Optional[str]]:
        """Load the final processed Excel (handling 1-row or multi-row headers) into a DataFrame."""
        if isinstance(processed_file, pd.DataFrame):
            df = processed_file.copy()
            df.columns = [str(col).strip() for col in df.columns]
            return df, None

        path = Path(processed_file)
        if not path.is_file():
            raise FileNotFoundError(f"Processed file not found: {path}")

        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            ws = wb[sheet_name] if sheet_name else wb.active
            header_row, _, col_map = cls._find_header_row_and_columns(
                ws, sku_column=sku_column
            )
            ordered_headers = [
                col_name for col_name, _ in sorted(col_map.items(), key=lambda kv: kv[1])
            ]
            col_indices = [col_map[h] for h in ordered_headers]
            rows = []
            for row_idx, row_vals in enumerate(
                ws.iter_rows(min_row=header_row + 1, values_only=True),
                start=header_row + 1,
            ):
                _ = row_idx
                extracted = [
                    row_vals[idx - 1] if idx - 1 < len(row_vals) else None
                    for idx in col_indices
                ]
                if not any(v is not None and str(v).strip() != "" for v in extracted):
                    continue
                rows.append(extracted)
        finally:
            wb.close()

        return pd.DataFrame(rows, columns=ordered_headers), str(path)

    @classmethod
    def _resolve_sku_column(
        cls, df: pd.DataFrame, sku_column: Optional[str] = None
    ) -> str:
        """Locate the SKU identifier column in the processed DataFrame."""
        lower_to_col = {col.lower(): col for col in df.columns}
        if sku_column is not None:
            key = str(sku_column).strip().lower()
            if key not in lower_to_col:
                raise ValueError(
                    f"SKU column '{sku_column}' was not found in the processed file."
                )
            return lower_to_col[key]

        for candidate in cls.DEFAULT_SKU_COLUMNS:
            match = lower_to_col.get(candidate.lower())
            if match is not None:
                return match

        raise ValueError(
            "Could not detect an SKU column in the processed file. Pass `sku_column` explicitly."
        )

    @classmethod
    def _detect_image_columns(
        cls, df: pd.DataFrame, image_columns: Optional[List[str]] = None
    ) -> List[str]:
        """Identify columns in the processed file that hold image URLs."""
        if image_columns is not None:
            lower_to_col = {col.lower(): col for col in df.columns}
            return [
                lower_to_col[str(c).strip().lower()]
                for c in image_columns
                if str(c).strip().lower() in lower_to_col
            ]

        detected: List[str] = []
        image_named_cols = set(detect_image_columns(list(df.columns)))
        for col in df.columns:
            if col in image_named_cols or cls.IMAGE_COLUMN_PATTERN.match(col):
                detected.append(col)
                continue

            series = df[col].dropna().astype(str).str.strip()
            if series.str.startswith(("http://", "https://")).any():
                detected.append(col)
        return detected

    @staticmethod
    def _filter_sku_rows(
        df: pd.DataFrame, sku_col: str, sku_id: str
    ) -> pd.DataFrame:
        """Return all rows in the processed file matching `sku_id`."""
        target = str(sku_id).strip()
        if not target:
            raise ValueError("sku_id must not be empty.")

        cleaned = df[sku_col].fillna("").astype(str).str.strip()
        matched = df[cleaned == target]
        if matched.empty:
            raise ValueError(
                f"SKU '{target}' was not found in processed column '{sku_col}'."
            )
        return matched

    def list_images_for_sku(
        self,
        processed_file: Union[pd.DataFrame, str, Path],
        sku_id: str,
        sku_column: Optional[str] = None,
        image_columns: Optional[List[str]] = None,
        sheet_name: Optional[str] = None,
    ) -> List[SKUImageOption]:
        """Return all unique image URLs present in the final processed file for `sku_id`."""
        df, _ = self._load_processed_dataframe(
            processed_file, sku_column=sku_column, sheet_name=sheet_name
        )
        resolved_sku_col = self._resolve_sku_column(df, sku_column=sku_column)
        sku_rows = self._filter_sku_rows(df, resolved_sku_col, sku_id)
        candidate_cols = self._detect_image_columns(df, image_columns=image_columns)

        options: List[SKUImageOption] = []
        seen: set[Tuple[str, str]] = set()
        for col in candidate_cols:
            for val in sku_rows[col]:
                if pd.isna(val):
                    continue
                url = str(val).strip()
                if not url.startswith(("http://", "https://")):
                    continue
                key = (col, url)
                if key in seen:
                    continue
                seen.add(key)
                options.append(
                    SKUImageOption(index=len(options), column_name=col, url=url)
                )
        return options

    @staticmethod
    def _select_base_image(
        options: List[SKUImageOption], base_image: Union[int, str]
    ) -> SKUImageOption:
        """Resolve the user's selected base image by index, column name, or URL."""
        if not options:
            raise ValueError("No uploaded images were found in the processed file for this SKU.")

        if isinstance(base_image, int) and not isinstance(base_image, bool):
            for opt in options:
                if opt.index == base_image:
                    return opt
            raise ValueError(
                f"Image index {base_image} is out of range (valid: 0..{len(options) - 1})."
            )

        choice = str(base_image).strip()
        if choice.isdigit():
            idx = int(choice)
            for opt in options:
                if opt.index == idx:
                    return opt

        for opt in options:
            if opt.column_name.lower() == choice.lower() or opt.url == choice:
                return opt

        available = ", ".join(f"[{o.index}] {o.column_name}" for o in options)
        raise ValueError(
            f"Selected base image '{base_image}' does not match any image in the processed file for this SKU. "
            f"Available options: {available}"
        )

    def generate_for_sku(
        self,
        processed_file: Union[pd.DataFrame, str, Path],
        sku_id: str,
        base_image: Union[int, str],
        angles: List[str],
        num_images: Optional[int] = None,
        sku_column: Optional[str] = None,
        image_columns: Optional[List[str]] = None,
        product_context: Optional[str] = None,
        context_column: Optional[str] = None,
        aspect_ratio: Optional[str] = None,
        preview_dir: Optional[Union[str, Path]] = None,
        processed_file_id: Optional[int] = None,
        sheet_name: Optional[str] = None,
    ) -> StagedAngleImages:
        """
        Step 1: Inspect the processed file for `sku_id`, generate ONLY the requested `angles` (max 4),
        stage them (with optional disk preview PNGs), and wait for user approval before hosting.
        """
        target_angles = self.pipeline.resolve_target_angles(
            angles=angles, num_images=num_images
        )

        df, file_path = self._load_processed_dataframe(
            processed_file, sku_column=sku_column, sheet_name=sheet_name
        )
        resolved_sku_col = self._resolve_sku_column(df, sku_column=sku_column)
        sku_rows = self._filter_sku_rows(df, resolved_sku_col, sku_id)

        options = self.list_images_for_sku(
            processed_file=df,
            sku_id=sku_id,
            sku_column=resolved_sku_col,
            image_columns=image_columns,
        )
        chosen = self._select_base_image(options, base_image)

        resolved_context = product_context
        if not resolved_context and context_column and context_column in sku_rows.columns:
            first_val = sku_rows[context_column].dropna()
            if not first_val.empty:
                resolved_context = str(first_val.iloc[0]).strip() or None

        generated_images = self.pipeline.generate_angles(
            source_image=chosen.url,
            angles=target_angles,
            product_context=resolved_context,
            aspect_ratio=aspect_ratio,
        )

        batch_id = uuid.uuid4().hex
        preview_paths: Dict[str, str] = {}
        if preview_dir is not None:
            out_dir = Path(preview_dir) / batch_id
            out_dir.mkdir(parents=True, exist_ok=True)
            safe_sku = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(sku_id).strip()).strip("_") or "sku"
            for angle, img in generated_images.items():
                safe_angle = re.sub(r"[^a-zA-Z0-9_-]+", "_", angle.lower()).strip("_") or "angle"
                dest = out_dir / f"{safe_sku}_{safe_angle}_preview.png"
                img.save(dest)
                preview_paths[angle] = str(dest)

        now = datetime.now(timezone.utc)
        staged = StagedAngleImages(
            batch_id=batch_id,
            sku_id=str(sku_id).strip(),
            base_image_column=chosen.column_name,
            base_image_url=chosen.url,
            processed_file_path=file_path or "",
            processed_file_id=processed_file_id,
            requested_angles=target_angles,
            images=generated_images,
            preview_paths=preview_paths,
            status="pending_approval",
            approved=False,
            created_at=now,
            expires_at=now + timedelta(hours=24),
        )
        self._pending_batches[batch_id] = staged
        return staged

    def get_staged_batch(self, batch_id: str) -> StagedAngleImages:
        """Retrieve a pending staged image batch from memory cache."""
        if batch_id not in self._pending_batches:
            raise ValueError(f"Staged batch '{batch_id}' was not found.")
        return self._pending_batches[batch_id]

    @staticmethod
    def _load_images_for_batch(batch: StagedAngleImages) -> Dict[str, Image.Image]:
        """Use in-memory PIL images or reload from staged preview PNGs (restart/multi-worker safe)."""
        if batch.images:
            return dict(batch.images)

        loaded: Dict[str, Image.Image] = {}
        for angle, path_str in batch.preview_paths.items():
            path = Path(path_str)
            if path.is_file():
                with Image.open(path) as img:
                    loaded[angle] = img.convert("RGB")
        return loaded

    @classmethod
    def _resolve_template_column_for_angle(
        cls,
        angle: str,
        col_map: Dict[str, int],
        angle_column_mapping: Optional[Dict[str, str]] = None,
    ) -> str:
        """Resolve which target column in the processed file receives a given angle's URL."""
        lower_to_actual = {col.lower(): col for col in col_map}

        if angle_column_mapping and angle in angle_column_mapping:
            explicit = str(angle_column_mapping[angle]).strip()
            matched = lower_to_actual.get(explicit.lower())
            if matched is None:
                raise ValueError(
                    f"Mapped column '{explicit}' for angle '{angle}' was not found in the processed file."
                )
            return matched

        angle_key = angle.strip().lower().replace(" ", "_").replace("-", "_")
        if angle.strip().lower() in lower_to_actual:
            return lower_to_actual[angle.strip().lower()]

        for alias in cls.DEFAULT_ANGLE_COLUMN_ALIASES.get(angle_key, ()):
            if alias.lower() in lower_to_actual:
                return lower_to_actual[alias.lower()]

        raise ValueError(
            f"No target column found in the processed file for approved angle '{angle}'. "
            "Pass `angle_column_mapping` explicitly."
        )

    @classmethod
    def apply_urls_to_processed_file(
        cls,
        processed_file_path: Union[str, Path],
        sku_id: str,
        hosted_urls: Dict[str, str],
        angle_column_mapping: Optional[Dict[str, str]] = None,
        sku_column: Optional[str] = None,
        output_path: Optional[Union[str, Path]] = None,
        sheet_name: Optional[str] = None,
    ) -> str:
        """
        Write hosted image URLs into the matching SKU row(s) of the final processed `.xlsx` file,
        preserving existing workbook structure and formatting.
        """
        src_path = Path(processed_file_path)
        if not src_path.is_file():
            raise FileNotFoundError(f"Processed file not found: {src_path}")

        dest_path = Path(output_path) if output_path else src_path
        dest_path.parent.mkdir(parents=True, exist_ok=True)

        wb = openpyxl.load_workbook(src_path)
        try:
            ws = wb[sheet_name] if sheet_name else wb.active
            header_row, resolved_sku_col, col_map = cls._find_header_row_and_columns(
                ws, sku_column=sku_column
            )

            target_cols: Dict[str, int] = {
                angle: col_map[
                    cls._resolve_template_column_for_angle(
                        angle, col_map, angle_column_mapping
                    )
                ]
                for angle in hosted_urls
            }

            sku_col_idx = col_map[resolved_sku_col]
            clean_target_sku = str(sku_id).strip()
            matched_rows = 0

            for row_idx in range(header_row + 1, ws.max_row + 1):
                cell_val = ws.cell(row=row_idx, column=sku_col_idx).value
                if cell_val is None or str(cell_val).strip() != clean_target_sku:
                    continue
                matched_rows += 1
                for angle, url in hosted_urls.items():
                    ws.cell(row=row_idx, column=target_cols[angle], value=url)

            if matched_rows == 0:
                raise ValueError(
                    f"SKU '{clean_target_sku}' was not found in processed column '{resolved_sku_col}'."
                )

            wb.save(dest_path)
        finally:
            wb.close()

        return str(dest_path)

    # Backwards-compatible alias
    apply_urls_to_template = apply_urls_to_processed_file

    def approve_and_publish(
        self,
        staged: Union[StagedAngleImages, str],
        approved_angles: List[str],
        processed_file_path: Optional[Union[str, Path]] = None,
        angle_column_mapping: Optional[Dict[str, str]] = None,
        sku_column: Optional[str] = None,
        output_path: Optional[Union[str, Path]] = None,
        sheet_name: Optional[str] = None,
        aspect_ratio: Optional[str] = None,
    ) -> SKUImageGenerationResult:
        """
        Step 2: Host ONLY the user's selected/approved images from a staged batch and insert
        their hosted URLs directly into the processed Excel file.
        """
        batch = (
            self.get_staged_batch(staged)
            if isinstance(staged, str)
            else staged
        )
        if batch.status == "approved" or batch.approved:
            raise ValueError(f"Staged batch '{batch.batch_id}' has already been approved.")

        target_file = processed_file_path or batch.processed_file_path
        if not target_file:
            raise ValueError(
                "No processed_file_path available on staged batch or request."
            )

        images_map = self._load_images_for_batch(batch)
        safe_sku = re.sub(r"[^a-zA-Z0-9_-]+", "_", batch.sku_id).strip("_") or "sku"
        hosted_urls = self.pipeline.publish_approved(
            generated_images=images_map,
            approved_angles=approved_angles,
            filename_prefix=safe_sku,
            source_url=batch.base_image_url,
            aspect_ratio=aspect_ratio,
        )

        updated_path = ""
        if hosted_urls:
            updated_path = self.apply_urls_to_processed_file(
                processed_file_path=target_file,
                sku_id=batch.sku_id,
                hosted_urls=hosted_urls,
                angle_column_mapping=angle_column_mapping,
                sku_column=sku_column,
                output_path=output_path,
                sheet_name=sheet_name,
            )

        batch.approved = True
        batch.status = "approved" if hosted_urls else "rejected"
        batch.approved_angles = list(hosted_urls.keys())
        self._pending_batches.pop(batch.batch_id, None)

        return SKUImageGenerationResult(
            sku_id=batch.sku_id,
            base_image_column=batch.base_image_column,
            base_image_url=batch.base_image_url,
            generated_urls=hosted_urls,
            approved_angles=list(hosted_urls.keys()),
            updated_template_path=updated_path,
            processed_file_id=batch.processed_file_id,
            staged_batch_id=batch.batch_id,
        )
