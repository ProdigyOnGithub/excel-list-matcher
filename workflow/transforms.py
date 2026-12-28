"""Transform strategy implementations and registry (1-to-1 direct copy, UUID SKU, and constant)."""

from abc import ABC, abstractmethod
from typing import Dict
import uuid
import pandas as pd

from workflow.schemas import ColumnRule, ExecutionContext, TransformType


class TransformStrategy(ABC):
    """Base strategy for validating inputs and computing one target column."""

    def validate(self, df: pd.DataFrame, rule: ColumnRule) -> None:
        """Verify rule parameters and source columns before execution."""
        return None

    @abstractmethod
    def apply(
        self, df: pd.DataFrame, rule: ColumnRule, ctx: ExecutionContext
    ) -> pd.Series:
        """Compute and return the target column Series."""


class DirectTransform(TransformStrategy):
    """Maps a single source column 1-to-1 directly to a target column."""

    def validate(self, df: pd.DataFrame, rule: ColumnRule) -> None:
        cleaned = [str(c).strip() for c in rule.source_columns if str(c).strip()]
        if len(cleaned) != 1:
            raise ValueError(
                f"Target column '{rule.target_column}' requires exactly 1 source column "
                "for 1-to-1 direct mapping."
            )

    def apply(
        self, df: pd.DataFrame, rule: ColumnRule, ctx: ExecutionContext
    ) -> pd.Series:
        self.validate(df, rule)
        src_col = str(rule.source_columns[0]).strip()
        resolved_col = ctx.resolved_columns.get(src_col)
        if resolved_col is None or resolved_col not in df.columns:
            if rule.required:
                raise ValueError(
                    f"column {src_col} is not present in the raw data, kindly provide it to proceed further"
                )
            return pd.Series([rule.default_value] * len(df), index=df.index)

        series = df[resolved_col]
        return series.astype(object).where(series.notna(), rule.default_value)


class UUIDTransform(TransformStrategy):
    """Generates a unique UUID identifier per row (e.g., for unique SKU IDs)."""

    def apply(
        self, df: pd.DataFrame, rule: ColumnRule, ctx: ExecutionContext
    ) -> pd.Series:
        prefix = str(rule.params.get("prefix", "") or "")
        short = bool(rule.params.get("short", False))
        uppercase = bool(rule.params.get("uppercase", False))

        values = []
        for _ in range(len(df)):
            token = uuid.uuid4().hex[:12] if short else str(uuid.uuid4())
            if uppercase:
                token = token.upper()
            values.append(f"{prefix}{token}")

        return pd.Series(values, index=df.index, dtype="object")


class ConstantTransform(TransformStrategy):
    """Populates a column with a configured constant/override or empty string."""

    def apply(
        self, df: pd.DataFrame, rule: ColumnRule, ctx: ExecutionContext
    ) -> pd.Series:
        value = ctx.merged_info.get(rule.target_column, rule.default_value)
        if value is None:
            value = ""
        return pd.Series([value] * len(df), index=df.index)


class TransformRegistry:
    """Maps TransformType identifiers to concrete TransformStrategy instances."""

    def __init__(self) -> None:
        self._strategies: Dict[TransformType, TransformStrategy] = {}

    def register(
        self, transform_type: TransformType, strategy: TransformStrategy
    ) -> None:
        """Register a strategy implementation for a given TransformType."""
        self._strategies[transform_type] = strategy

    def get(self, transform_type: TransformType) -> TransformStrategy:
        """Retrieve the strategy registered for a given TransformType."""
        if transform_type not in self._strategies:
            raise KeyError(
                f"No TransformStrategy registered for transform type: {transform_type}"
            )
        return self._strategies[transform_type]


def create_default_registry() -> TransformRegistry:
    """Build a TransformRegistry registered with Direct, UUID, and Constant strategies."""
    registry = TransformRegistry()
    registry.register(TransformType.DIRECT, DirectTransform())
    registry.register(TransformType.UUID, UUIDTransform())
    registry.register(TransformType.CONSTANT, ConstantTransform())
    return registry
