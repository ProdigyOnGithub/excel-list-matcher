"""Orchestration engine that executes 1-to-1, UUID, and Constant rules against raw Excel data."""

import os
from typing import Any, Dict, Optional
import pandas as pd

from workflow.schemas import (
    ColumnRule,
    ExecutionContext,
    MappingSpec,
    TemplateSchema,
    TransformType,
    detect_image_columns,
    validate_mapping_spec,
)
from workflow.templates import ExcelWriter
from workflow.transforms import TransformRegistry


class MappingEngine:
    """Validates raw columns & image requirements, executes 1-to-1/UUID rules, and writes target Excel."""

    def __init__(self, registry: TransformRegistry, writer: ExcelWriter) -> None:
        self.registry = registry
        self.writer = writer

    def run(
        self,
        raw_path: str,
        output_path: str,
        schema: TemplateSchema,
        spec: MappingSpec,
        info: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Execute full validation, transformation, and Excel export pipeline."""
        raw_df = pd.read_excel(raw_path)
        output_dir = os.path.dirname(output_path) if output_path else ""
        output_df = self._apply_mapping(
            raw_df, schema, spec, info=info, output_dir=output_dir
        )
        self.writer.write(output_df, output_path, schema)
        return output_path

    def preview(
        self,
        raw_df: pd.DataFrame,
        schema: TemplateSchema,
        spec: MappingSpec,
        info: Optional[Dict[str, Any]] = None,
        limit: int = 5,
    ) -> pd.DataFrame:
        """Run a lightweight in-memory preview on the first N raw rows."""
        sample_df = raw_df.head(limit).copy()
        return self._apply_mapping(sample_df, schema, spec, info=info)

    def _apply_mapping(
        self,
        raw_df: pd.DataFrame,
        schema: TemplateSchema,
        spec: MappingSpec,
        info: Optional[Dict[str, Any]] = None,
        output_dir: str = "",
    ) -> pd.DataFrame:
        """Validate rules and apply 1-to-1 / UUID / Constant transforms across all template columns."""
        validate_mapping_spec(spec, schema)

        df = raw_df.copy()
        resolved = self._resolve_and_validate_columns(df, spec, schema=schema)
        merged_info = {**spec.defaults, **(info or {})}

        ctx = ExecutionContext(
            working_df=pd.DataFrame(index=df.index),
            merged_info=merged_info,
            resolved_columns=resolved,
            job_output_dir=output_dir,
        )

        for target_col in schema.target_columns:
            rule = spec.get_rule(target_col)
            if rule is None:
                rule = ColumnRule(
                    target_column=target_col,
                    transform_type=TransformType.CONSTANT,
                    default_value=merged_info.get(target_col, ""),
                )

            strategy = self.registry.get(rule.transform_type)
            strategy.validate(df, rule)
            ctx.working_df[target_col] = strategy.apply(df, rule, ctx)

        return ctx.working_df.reindex(columns=schema.target_columns, fill_value="")

    def _resolve_and_validate_columns(
        self,
        df: pd.DataFrame,
        spec: MappingSpec,
        schema: Optional[TemplateSchema] = None,
    ) -> Dict[str, str]:
        """Verify 1-to-1 source columns exist in raw data and at least one image column resolves."""
        df.columns = [str(c).strip() for c in df.columns]
        raw_cols = set(df.columns)
        resolved: Dict[str, str] = {}

        for rule in spec.rules:
            if rule.transform_type != TransformType.DIRECT:
                continue

            cleaned = [str(c).strip() for c in rule.source_columns if str(c).strip()]
            if len(cleaned) != 1:
                raise ValueError(
                    f"Target column '{rule.target_column}' requires exactly 1 source column "
                    "for 1-to-1 direct mapping."
                )

            src_col = cleaned[0]
            if src_col in raw_cols:
                resolved[src_col] = src_col
            elif rule.required:
                raise ValueError(
                    f"column {src_col} is not present in the raw data, kindly provide it to proceed further"
                )

        if schema is not None:
            image_cols = schema.image_columns or detect_image_columns(schema.target_columns)
            if image_cols:
                image_col_set = set(image_cols)
                mapped_image_rules = [
                    r
                    for r in spec.rules
                    if r.target_column in image_col_set
                    and r.transform_type == TransformType.DIRECT
                    and len([c for c in r.source_columns if str(c).strip()]) == 1
                ]
                if not mapped_image_rules:
                    preview = ", ".join(image_cols[:5])
                    raise ValueError(
                        f"Template contains image columns ({preview}); kindly map a raw column "
                        "to at least one image column to proceed further."
                    )

                resolved_any_image = any(
                    r.source_columns[0].strip() in resolved for r in mapped_image_rules
                )
                if not resolved_any_image:
                    missing_src = mapped_image_rules[0].source_columns[0].strip()
                    raise ValueError(
                        f"column {missing_src} is not present in the raw data, kindly provide it to proceed further"
                    )

        return resolved
