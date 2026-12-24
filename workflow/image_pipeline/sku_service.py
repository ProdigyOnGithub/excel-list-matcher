"""Standalone service for inspecting a product's raw images by SKU and generating AI angles."""

from pathlib import Path
import re
from typing import Dict, List, Optional, Tuple, Union
import pandas as pd

from workflow.image_pipeline.pipeline import ImageGenerationPipeline
from workflow.schemas import SKUImageGenerationResult, SKUImageOption


class SKUImageGenerationService:
    """
    Handles AI image generation independently from Excel mapping logic.

    Workflow:
    1. Look up a product in raw data by `sku_id` and list its available raw image URLs.
    2. Accept the user's chosen base image (by index, column name, or URL) and generate
       up to 4 additional angles hosted via `ImageGenerationPipeline`.
    """

    DEFAULT_SKU_COLUMNS: Tuple[str, ...] = (
        "SKUCode",
        "vendorSkuCode",
        "SKU",
        "sku",
        "Style ID",
        "Check",
        "Parent ID",
    )

    IMAGE_COLUMN_PATTERN = re.compile(
        r"^(img\d*|thumb|thumbnail|image(\s*link|\s*url)?|front\s*image|side\s*image|back\s*image|detail\s*angle|look\s*shot\s*image|additional\s*image\s*\d*)$",
        re.IGNORECASE,
    )

    def __init__(self, pipeline: ImageGenerationPipeline) -> None:
        self.pipeline = pipeline

    @staticmethod
    def _load_dataframe(raw_data: Union[pd.DataFrame, str, Path]) -> pd.DataFrame:
        """Load raw data from a DataFrame or Excel file path and strip header whitespace."""
        if isinstance(raw_data, pd.DataFrame):
            df = raw_data.copy()
        else:
            df = pd.read_excel(raw_data)
        df.columns = [str(col).strip() for col in df.columns]
        return df

    @classmethod
    def _resolve_sku_column(
        cls, df: pd.DataFrame, sku_column: Optional[str] = None
    ) -> str:
        """Locate the SKU identifier column in raw data."""
        lower_to_col = {col.lower(): col for col in df.columns}
        if sku_column is not None:
            key = str(sku_column).strip().lower()
            if key not in lower_to_col:
                raise ValueError(
                    f"SKU column '{sku_column}' was not found in raw data."
                )
            return lower_to_col[key]

        for candidate in cls.DEFAULT_SKU_COLUMNS:
            match = lower_to_col.get(candidate.lower())
            if match is not None:
                return match

        raise ValueError(
            "Could not detect an SKU column in raw data. Pass `sku_column` explicitly."
        )

    @classmethod
    def _detect_image_columns(
        cls, df: pd.DataFrame, image_columns: Optional[List[str]] = None
    ) -> List[str]:
        """Identify columns in raw data that hold image URLs."""
        if image_columns is not None:
            lower_to_col = {col.lower(): col for col in df.columns}
            return [
                lower_to_col[str(c).strip().lower()]
                for c in image_columns
                if str(c).strip().lower() in lower_to_col
            ]

        detected: List[str] = []
        for col in df.columns:
            if cls.IMAGE_COLUMN_PATTERN.match(col):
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
        """Return all rows matching `sku_id`."""
        target = str(sku_id).strip()
        if not target:
            raise ValueError("sku_id must not be empty.")

        cleaned = df[sku_col].fillna("").astype(str).str.strip()
        matched = df[cleaned == target]
        if matched.empty:
            raise ValueError(
                f"SKU '{target}' was not found in column '{sku_col}'."
            )
        return matched

    def list_images_for_sku(
        self,
        raw_data: Union[pd.DataFrame, str, Path],
        sku_id: str,
        sku_column: Optional[str] = None,
        image_columns: Optional[List[str]] = None,
    ) -> List[SKUImageOption]:
        """Return all unique uploaded image URLs in raw data corresponding to `sku_id`."""
        df = self._load_dataframe(raw_data)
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
            raise ValueError("No uploaded images were found in raw data for this SKU.")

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
            f"Selected base image '{base_image}' does not match any raw image for this SKU. "
            f"Available options: {available}"
        )

    def generate_from_sku(
        self,
        raw_data: Union[pd.DataFrame, str, Path],
        sku_id: str,
        base_image: Union[int, str],
        num_images: int = ImageGenerationPipeline.MAX_IMAGES,
        angles: Optional[List[str]] = None,
        sku_column: Optional[str] = None,
        image_columns: Optional[List[str]] = None,
        product_context: Optional[str] = None,
        context_column: Optional[str] = None,
        aspect_ratio: Optional[str] = None,
    ) -> SKUImageGenerationResult:
        """
        Look up `sku_id`, let the user's chosen `base_image` act as the reference,
        generate up to 4 AI angle images, host them, and return their URLs.
        """
        df = self._load_dataframe(raw_data)
        resolved_sku_col = self._resolve_sku_column(df, sku_column=sku_column)
        sku_rows = self._filter_sku_rows(df, resolved_sku_col, sku_id)

        options = self.list_images_for_sku(
            raw_data=df,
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

        safe_sku = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(sku_id).strip()).strip("_") or "sku"
        hosted_urls = self.pipeline.process_image_url(
            source_url=chosen.url,
            angles=angles,
            num_images=num_images,
            product_context=resolved_context,
            filename_prefix=safe_sku,
            aspect_ratio=aspect_ratio,
        )

        return SKUImageGenerationResult(
            sku_id=str(sku_id).strip(),
            base_image_column=chosen.column_name,
            base_image_url=chosen.url,
            generated_urls=hosted_urls,
        )
