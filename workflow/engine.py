"""Orchestration engine that executes a MappingSpec against raw Excel data."""

import os
from typing import Any, Dict, Optional
import pandas as pd

from workflow.schemas import (
    ColumnRule,
    ExecutionContext,
    MappingSpec,
    TemplateSchema,
    TransformType,
)
from workflow.templates import ExcelWriter
from workflow.transforms import TransformRegistry


class MappingEngine:
    """Validates raw columns, executes transform rules, and writes target Excel."""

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
        """Iterate over every template column and apply its configured mapping rule."""
        df = raw_df.copy()
        resolved = self._resolve_and_validate_columns(df, spec)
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
            ctx.working_df[target_col] = strategy.apply(df, rule, ctx)

        return ctx.working_df.reindex(columns=schema.target_columns, fill_value="")

    def _resolve_and_validate_columns(self, df: pd.DataFrame, spec: MappingSpec) -> Dict[str, str]:
        """Verify selected raw columns exist in df without fuzzy matching."""
        df.columns = [str(c).strip() for c in df.columns]
        raw_cols = set(df.columns)
        resolved: Dict[str, str] = {}

        for rule in spec.rules:
            missing_for_rule = []

            for src_col in rule.source_columns:
                if src_col in raw_cols:
                    resolved[src_col] = src_col
                else:
                    missing_for_rule.append(src_col)

            if rule.required and missing_for_rule:
                if rule.transform_type == TransformType.COALESCE:
                    if not any(c in resolved for c in rule.source_columns):
                        raise ValueError(
                            f"column {missing_for_rule[0]} is not present in the raw data, kindly provide it to proceed further"
                        )
                else:
                    raise ValueError(
                        f"column {missing_for_rule[0]} is not present in the raw data, kindly provide it to proceed further"
                    )

        return resolved
