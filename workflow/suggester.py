"""Knowledge packs and auto-suggestion engine for initial template mappings."""

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, Tuple
import pandas as pd

from workflow.schemas import ColumnRule, MappingSpec, TemplateSchema


class KnowledgePack(ABC):
    """Base contract for domain-specific mapping hints, aliases, and defaults."""

    @property
    @abstractmethod
    def domain_name(self) -> str:
        """Identifier for the marketplace/domain knowledge pack."""

    @abstractmethod
    def get_aliases(self) -> Dict[str, List[str]]:
        """Return canonical-to-raw-column alias mappings."""

    @abstractmethod
    def get_defaults(self) -> Dict[str, Any]:
        """Return default attribute values for the domain."""

    @abstractmethod
    def get_rule_hints(self, target_cols: List[str]) -> List[ColumnRule]:
        """Return pre-configured ColumnRule hints for matching target columns."""


class MyntraKnowledgePack(KnowledgePack):
    """Domain knowledge pack encapsulating Myntra dropship mapping conventions."""

    @property
    def domain_name(self) -> str:
        return "myntra"

    def get_aliases(self) -> Dict[str, List[str]]:
        raise NotImplementedError

    def get_defaults(self) -> Dict[str, Any]:
        raise NotImplementedError

    def get_rule_hints(self, target_cols: List[str]) -> List[ColumnRule]:
        raise NotImplementedError


class AmazonKnowledgePack(KnowledgePack):
    """Domain knowledge pack encapsulating Amazon flat-file mapping conventions."""

    @property
    def domain_name(self) -> str:
        return "amazon"

    def get_aliases(self) -> Dict[str, List[str]]:
        raise NotImplementedError

    def get_defaults(self) -> Dict[str, Any]:
        raise NotImplementedError

    def get_rule_hints(self, target_cols: List[str]) -> List[ColumnRule]:
        raise NotImplementedError


class MappingSuggester:
    """Generates an initial draft MappingSpec given raw data and a TemplateSchema."""

    def __init__(self, packs: Optional[List[KnowledgePack]] = None) -> None:
        self.packs = packs or []

    def suggest(self, raw_df: pd.DataFrame, schema: TemplateSchema) -> MappingSpec:
        """Produce a suggested MappingSpec for user review and customization."""
        raise NotImplementedError

    def _match_column(
        self, target: str, raw_cols: List[str], aliases: List[str]
    ) -> Tuple[Optional[str], float]:
        """Find the best matching raw column and confidence score for a target column."""
        raise NotImplementedError

    def _infer_composite_rule(
        self, target: str, raw_cols: List[str]
    ) -> Optional[ColumnRule]:
        """Infer multi-column or derived rules (e.g., SKUs, group IDs, formulas)."""
        raise NotImplementedError
