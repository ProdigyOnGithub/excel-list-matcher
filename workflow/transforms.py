"""Transform strategy interfaces and registry for executing ColumnRules."""

from abc import ABC, abstractmethod
from typing import Dict
import pandas as pd

from workflow.schemas import ColumnRule, ExecutionContext, TransformType


class TransformStrategy(ABC):
    """Base strategy for validating inputs and computing one target column."""

    def validate(self, df: pd.DataFrame, rule: ColumnRule) -> None:
        """Verify rule parameters and required source columns before execution."""
        return None

    @abstractmethod
    def apply(
        self, df: pd.DataFrame, rule: ColumnRule, ctx: ExecutionContext
    ) -> pd.Series:
        """Compute and return the target column Series."""


class DirectTransform(TransformStrategy):
    """Maps a single source column directly to a target column."""

    def apply(
        self, df: pd.DataFrame, rule: ColumnRule, ctx: ExecutionContext
    ) -> pd.Series:
        raise NotImplementedError


class CoalesceTransform(TransformStrategy):
    """Selects the first non-empty value across prioritized source columns."""

    def apply(
        self, df: pd.DataFrame, rule: ColumnRule, ctx: ExecutionContext
    ) -> pd.Series:
        raise NotImplementedError


class ConcatTransform(TransformStrategy):
    """Joins multiple source columns/tokens using a configured separator."""

    def apply(
        self, df: pd.DataFrame, rule: ColumnRule, ctx: ExecutionContext
    ) -> pd.Series:
        raise NotImplementedError


class GroupSequenceTransform(TransformStrategy):
    """Assigns sequential group IDs per unique combination of grouping columns."""

    def apply(
        self, df: pd.DataFrame, rule: ColumnRule, ctx: ExecutionContext
    ) -> pd.Series:
        raise NotImplementedError


class FormulaTransform(TransformStrategy):
    """Evaluates a safe arithmetic expression over numeric source columns."""

    def apply(
        self, df: pd.DataFrame, rule: ColumnRule, ctx: ExecutionContext
    ) -> pd.Series:
        raise NotImplementedError


class LookupTransform(TransformStrategy):
    """Maps source values via a configured lookup dictionary (e.g., size charts)."""

    def apply(
        self, df: pd.DataFrame, rule: ColumnRule, ctx: ExecutionContext
    ) -> pd.Series:
        raise NotImplementedError


class ConstantTransform(TransformStrategy):
    """Populates a column with a configured default/override or empty value."""

    def apply(
        self, df: pd.DataFrame, rule: ColumnRule, ctx: ExecutionContext
    ) -> pd.Series:
        raise NotImplementedError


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
