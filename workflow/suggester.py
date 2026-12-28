"""Knowledge packs and auto-suggestion engine for 1-to-1 template mappings + UUID SKUs."""

from abc import ABC, abstractmethod
import re
from typing import Any, Dict, List, Optional, Tuple
import pandas as pd

from workflow.schemas import (
    ColumnRule,
    MappingSpec,
    TemplateSchema,
    TransformType,
    detect_image_columns,
    is_sku_column,
)


def _norm_col(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(name or "").strip().lower())


class KnowledgePack(ABC):
    """Base contract for domain-specific mapping aliases and defaults."""

    @property
    @abstractmethod
    def domain_name(self) -> str:
        """Identifier for the marketplace/domain knowledge pack."""

    @abstractmethod
    def get_aliases(self) -> Dict[str, List[str]]:
        """Return target-column to possible raw-column alias lists (1-to-1)."""

    @abstractmethod
    def get_defaults(self) -> Dict[str, Any]:
        """Return default constant values for the domain."""

    @abstractmethod
    def get_rule_hints(self, target_cols: List[str]) -> List[ColumnRule]:
        """Return pre-configured ColumnRule hints for matching target columns."""


class MyntraKnowledgePack(KnowledgePack):
    """Domain knowledge pack encapsulating Myntra dropship 1-to-1 mapping conventions."""

    @property
    def domain_name(self) -> str:
        return "myntra"

    def get_aliases(self) -> Dict[str, List[str]]:
        return {
            "brand": ["Brand", "Brand Name", "brand_name"],
            "vendorArticleName": ["Product Name", "Article Name", "Title", "Description", "style_name"],
            "vendorArticleNumber": ["Style Code", "Article Number", "Check", "Supplier Code"],
            "colour": ["Color", "Colour", "Shade", "Primary Color"],
            "size": ["Size", "Standard Size", "Garment Size"],
            "mrp": ["MRP", "Max Retail Price", "Retail Price", "Price"],
            "hsn": ["HSN", "HSN Code", "hsn_code"],
            "gender": ["Gender", "Target Gender", "Section"],
            "description": ["Description", "Product Description", "Details"],
            "Front Image": ["Front Image", "front_image", "img1", "image1", "main_image", "image", "image_url", "thumb", "thumbnail", "photo", "url"],
            "Side Image": ["Side Image", "side_image", "img2", "image2", "additional_image_1"],
            "Back Image": ["Back Image", "back_image", "img3", "image3", "additional_image_2"],
            "Detail Angle": ["Detail Angle", "detail_angle", "detail_image", "img4", "image4"],
            "Look Shot Image": ["Look Shot Image", "look_shot_image", "look_shot", "img5", "image5"],
        }

    def get_defaults(self) -> Dict[str, Any]:
        return {
            "Country of Origin": "India",
            "country_of_origin": "India",
        }

    def get_rule_hints(self, target_cols: List[str]) -> List[ColumnRule]:
        hints: List[ColumnRule] = []
        for col in target_cols:
            if is_sku_column(col):
                hints.append(
                    ColumnRule(
                        target_column=col,
                        transform_type=TransformType.UUID,
                        source_columns=[],
                        params={"prefix": "SKU-"},
                        required=False,
                        confidence=1.0,
                        suggested_by=self.domain_name,
                    )
                )
        return hints


class AmazonKnowledgePack(KnowledgePack):
    """Domain knowledge pack encapsulating Amazon flat-file 1-to-1 mapping conventions."""

    @property
    def domain_name(self) -> str:
        return "amazon"

    def get_aliases(self) -> Dict[str, List[str]]:
        return {
            "item_name": ["Product Name", "Title", "Name", "Article Name", "Description"],
            "brand_name": ["Brand", "Brand Name", "brand"],
            "color_name": ["Color", "Colour", "Shade"],
            "size_name": ["Size", "Standard Size"],
            "list_price": ["MRP", "Price", "List Price"],
            "standard_price": ["Selling Price", "Offer Price", "Price", "MRP"],
            "product_description": ["Description", "Product Description", "Details"],
            "main_image_url": ["main_image_url", "Front Image", "Main Image", "img1", "image1", "image", "image_url", "thumb", "photo", "url"],
            "other_image_url1": ["other_image_url1", "Side Image", "img2", "image2"],
            "other_image_url2": ["other_image_url2", "Back Image", "img3", "image3"],
            "other_image_url3": ["other_image_url3", "Detail Angle", "img4", "image4"],
            "other_image_url4": ["other_image_url4", "Look Shot Image", "img5", "image5"],
        }

    def get_defaults(self) -> Dict[str, Any]:
        return {
            "country_of_origin": "India",
        }

    def get_rule_hints(self, target_cols: List[str]) -> List[ColumnRule]:
        hints: List[ColumnRule] = []
        for col in target_cols:
            if is_sku_column(col):
                hints.append(
                    ColumnRule(
                        target_column=col,
                        transform_type=TransformType.UUID,
                        source_columns=[],
                        params={"prefix": "AMZ-"},
                        required=False,
                        confidence=1.0,
                        suggested_by=self.domain_name,
                    )
                )
        return hints


class MappingSuggester:
    """
    Generates a draft MappingSpec using:
    - UUID generation for SKU identifier columns (so every SKU stays unique)
    - 1-to-1 column matching for remaining columns (no sums/concatenations)
    - At least one mapped image column whenever the template contains image slots
    """

    GENERIC_IMAGE_RAW_ALIASES: List[str] = [
        "front_image",
        "main_image",
        "main_image_url",
        "image",
        "image_url",
        "image_link",
        "img",
        "img1",
        "image1",
        "photo",
        "picture",
        "thumb",
        "thumbnail",
        "url",
    ]

    def __init__(self, packs: Optional[List[KnowledgePack]] = None) -> None:
        self.packs = packs or []

    def suggest(
        self,
        raw_df: pd.DataFrame,
        schema: TemplateSchema,
        name: Optional[str] = None,
    ) -> MappingSpec:
        """Produce a suggested 1-to-1 + UUID MappingSpec for user review and customization."""
        raw_cols = [str(c).strip() for c in raw_df.columns]
        merged_aliases: Dict[str, List[str]] = {}
        merged_defaults: Dict[str, Any] = {}

        for pack in self.packs:
            for target_key, alias_list in pack.get_aliases().items():
                norm_k = _norm_col(target_key)
                merged_aliases.setdefault(norm_k, [])
                for alias in alias_list:
                    if alias not in merged_aliases[norm_k]:
                        merged_aliases[norm_k].append(alias)
            merged_defaults.update(pack.get_defaults())

        template_image_cols = schema.image_columns or detect_image_columns(
            schema.target_columns
        )
        template_image_set = set(template_image_cols)

        rules: List[ColumnRule] = []
        mapped_image_count = 0

        for target_col in schema.target_columns:
            # 1. Generate unique UUIDs for SKU identifier columns
            if is_sku_column(target_col):
                rules.append(
                    ColumnRule(
                        target_column=target_col,
                        transform_type=TransformType.UUID,
                        source_columns=[],
                        params={"prefix": "SKU-"},
                        required=False,
                        confidence=1.0,
                        suggested_by="uuid_sku_generator",
                    )
                )
                continue

            # 2. Exact / alias 1-to-1 match against raw columns
            aliases = merged_aliases.get(_norm_col(target_col), [])
            matched_col, confidence = self._match_column(target_col, raw_cols, aliases)
            if matched_col is not None:
                if target_col in template_image_set:
                    mapped_image_count += 1
                rules.append(
                    ColumnRule(
                        target_column=target_col,
                        transform_type=TransformType.DIRECT,
                        source_columns=[matched_col],
                        required=target_col in template_image_set,
                        confidence=confidence,
                        suggested_by="auto_direct",
                    )
                )
                continue

            # 3. Unmapped columns default to CONSTANT (image slots checked right after loop)
            rules.append(
                ColumnRule(
                    target_column=target_col,
                    transform_type=TransformType.CONSTANT,
                    source_columns=[],
                    required=False,
                    default_value=merged_defaults.get(target_col, ""),
                    confidence=0.0,
                    suggested_by="default_constant",
                )
            )

        # 4. Ensure at least one template image column is mapped if template requires images
        if template_image_cols and mapped_image_count == 0:
            fallback_raw_img = self._find_any_raw_image_column(raw_df, raw_cols)
            primary_image_col = template_image_cols[0]
            for idx, rule in enumerate(rules):
                if rule.target_column == primary_image_col:
                    if fallback_raw_img is not None:
                        rules[idx] = ColumnRule(
                            target_column=primary_image_col,
                            transform_type=TransformType.DIRECT,
                            source_columns=[fallback_raw_img],
                            required=True,
                            confidence=0.75,
                            suggested_by="auto_primary_image",
                        )
                    else:
                        # Mark explicitly that user must map at least one image column
                        rules[idx] = ColumnRule(
                            target_column=primary_image_col,
                            transform_type=TransformType.DIRECT,
                            source_columns=[],
                            required=True,
                            confidence=0.0,
                            suggested_by="requires_user_image_mapping",
                        )
                    break

        return MappingSpec(
            name=name or f"Suggested Mapping ({schema.sheet_name})",
            template_id=schema.template_id,
            version=1,
            rules=rules,
            defaults=merged_defaults,
        )

    def _match_column(
        self, target: str, raw_cols: List[str], aliases: List[str]
    ) -> Tuple[Optional[str], float]:
        """Find a 1-to-1 matching raw column using exact then normalized alias matching."""
        lower_to_raw = {col.lower(): col for col in raw_cols}
        norm_to_raw = {_norm_col(col): col for col in raw_cols}

        t_lower = str(target).strip().lower()
        if t_lower in lower_to_raw:
            return lower_to_raw[t_lower], 1.0

        t_norm = _norm_col(target)
        if t_norm in norm_to_raw:
            return norm_to_raw[t_norm], 0.95

        for alias in aliases:
            a_lower = str(alias).strip().lower()
            if a_lower in lower_to_raw:
                return lower_to_raw[a_lower], 0.9
            a_norm = _norm_col(alias)
            if a_norm in norm_to_raw:
                return norm_to_raw[a_norm], 0.85

        return None, 0.0

    def _find_any_raw_image_column(
        self, raw_df: pd.DataFrame, raw_cols: List[str]
    ) -> Optional[str]:
        """Locate the best image/URL column in raw_df to satisfy at-least-one image requirement."""
        def _has_urls(col_name: str) -> bool:
            series = raw_df[col_name].dropna().astype(str).str.strip()
            return bool(series.str.startswith(("http://", "https://")).any())

        norm_to_raw = {_norm_col(c): c for c in raw_cols}
        # First pass: prefer columns that match image aliases AND actually contain URLs
        for alias in self.GENERIC_IMAGE_RAW_ALIASES:
            hit = norm_to_raw.get(_norm_col(alias))
            if hit is not None and _has_urls(hit):
                return hit

        for col in detect_image_columns(raw_cols):
            if col in raw_cols and _has_urls(col):
                return col

        for col in raw_cols:
            if _has_urls(col):
                return col

        # Fallback: column-name match even if sample preview has empty values
        for alias in self.GENERIC_IMAGE_RAW_ALIASES:
            hit = norm_to_raw.get(_norm_col(alias))
            if hit is not None:
                return hit

        for col in detect_image_columns(raw_cols):
            if col in raw_cols:
                return col

        return None
