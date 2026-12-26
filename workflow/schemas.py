"""Central data models, enums, and schema definitions for the workflow package."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Union
import pandas as pd

if TYPE_CHECKING:
    from PIL.Image import Image as PILImage

ImageInput = Union[str, Path, bytes, "PILImage"]


class TransformType(str, Enum):
    """Supported column transformation strategies."""

    DIRECT = "direct"
    COALESCE = "coalesce"
    CONCAT = "concat"
    GROUP_SEQUENCE = "group_sequence"
    FORMULA = "formula"
    LOOKUP = "lookup"
    CONSTANT = "constant"


@dataclass
class TemplateSchema:
    """Represents the parsed structure of a user-uploaded target template."""

    template_id: str
    sheet_name: str
    header_row_index: int
    category_headers: List[str] = field(default_factory=list)
    target_columns: List[str] = field(default_factory=list)
    template_file_path: str = ""


@dataclass
class ColumnRule:
    """Declarative mapping rule for producing one target template column."""

    target_column: str
    transform_type: TransformType
    source_columns: List[str] = field(default_factory=list)
    aliases: Dict[str, List[str]] = field(default_factory=dict)
    params: Dict[str, Any] = field(default_factory=dict)
    required: bool = False
    default_value: Any = ""
    confidence: float = 0.0
    suggested_by: str = "unmapped"


@dataclass
class MappingSpec:
    """Complete, serializable mapping configuration for a target template."""

    name: str
    template_id: str
    version: int = 1
    rules: List[ColumnRule] = field(default_factory=list)
    defaults: Dict[str, Any] = field(default_factory=dict)

    def get_rule(self, target_col: str) -> Optional[ColumnRule]:
        """Return the rule matching a target column name."""
        for rule in self.rules:
            if rule.target_column == target_col:
                return rule
        return None

    def to_json(self) -> Dict[str, Any]:
        """Serialize this MappingSpec into a JSON-compatible dictionary."""
        return {
            "name": self.name,
            "template_id": self.template_id,
            "version": self.version,
            "defaults": dict(self.defaults),
            "rules": [
                {
                    "target_column": r.target_column,
                    "transform_type": r.transform_type.value,
                    "source_columns": list(r.source_columns),
                    "aliases": {k: list(v) for k, v in r.aliases.items()},
                    "params": dict(r.params),
                    "required": r.required,
                    "default_value": r.default_value,
                    "confidence": r.confidence,
                    "suggested_by": r.suggested_by,
                }
                for r in self.rules
            ],
        }

    @classmethod
    def from_json(cls, data: Dict[str, Any]) -> "MappingSpec":
        """Deserialize a MappingSpec from a JSON-compatible dictionary."""
        rules = [
            ColumnRule(
                target_column=r["target_column"],
                transform_type=TransformType(r["transform_type"]),
                source_columns=list(r.get("source_columns", [])),
                aliases={k: list(v) for k, v in r.get("aliases", {}).items()},
                params=dict(r.get("params", {})),
                required=bool(r.get("required", False)),
                default_value=r.get("default_value", ""),
                confidence=float(r.get("confidence", 0.0)),
                suggested_by=str(r.get("suggested_by", "unmapped")),
            )
            for r in data.get("rules", [])
        ]
        return cls(
            name=str(data["name"]),
            template_id=str(data["template_id"]),
            version=int(data.get("version", 1)),
            rules=rules,
            defaults=dict(data.get("defaults", {})),
        )


@dataclass
class ExecutionContext:
    """Shared runtime state passed across transforms during a mapping job."""

    working_df: pd.DataFrame
    merged_info: Dict[str, Any] = field(default_factory=dict)
    resolved_columns: Dict[str, str] = field(default_factory=dict)
    job_output_dir: str = ""


@dataclass(frozen=True)
class CredentialField:
    """Describes a credential input field collected from the user for a marketplace."""

    key: str
    label: str
    secret: bool = True
    required: bool = True
    description: str = ""
    default: Optional[str] = None


@dataclass
class UploadResult:
    """Standardized result returned after submitting or checking a marketplace upload."""

    marketplace: str
    feed_id: str
    status: str  # e.g., "submitted", "processing", "completed", "failed"
    message: str = ""
    raw_response: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SKUImageOption:
    """Represents one uploaded image option found in raw data for a product SKU."""

    index: int
    column_name: str
    url: str


@dataclass
class StagedAngleImages:
    """Candidate angle images generated from a processed file awaiting user approval."""

    batch_id: str
    sku_id: str
    base_image_column: str
    base_image_url: str
    processed_file_path: str = ""
    processed_file_id: Optional[int] = None
    requested_angles: List[str] = field(default_factory=list)
    images: Dict[str, Any] = field(default_factory=dict)
    preview_paths: Dict[str, str] = field(default_factory=dict)
    status: str = "pending_approval"  # pending_approval | approved | rejected | expired
    approved_angles: List[str] = field(default_factory=list)
    approved: bool = False
    created_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None


@dataclass
class SKUImageGenerationResult:
    """Result of hosting approved AI angle images and updating the final processed file."""

    sku_id: str
    base_image_column: str
    base_image_url: str
    generated_urls: Dict[str, str] = field(default_factory=dict)
    approved_angles: List[str] = field(default_factory=list)
    updated_template_path: str = ""
    processed_file_id: Optional[int] = None
    staged_batch_id: Optional[str] = None


@dataclass
class UserRecord:
    """Persisted user account metadata (excludes password hash)."""

    id: int
    email: str
    full_name: Optional[str] = None
    is_active: bool = True
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class TemplateRecord:
    """Persisted user-uploaded template record."""

    id: int
    user_id: int
    name: str
    schema: TemplateSchema
    file_hash: str = ""
    file_size_bytes: int = 0
    is_deleted: bool = False
    created_at: Optional[datetime] = None


@dataclass
class MappingProfileRecord:
    """Persisted versioned mapping profile record."""

    id: int
    user_id: int
    template_id: int
    name: str
    version: int
    is_active: bool
    spec: MappingSpec
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class RawFileRecord:
    """Persisted raw Excel upload record."""

    id: int
    user_id: int
    filename: str
    file_path: str
    columns: List[str] = field(default_factory=list)
    row_count: int = 0
    file_hash: str = ""
    file_size_bytes: int = 0
    is_deleted: bool = False
    uploaded_at: Optional[datetime] = None


@dataclass
class ProcessedFileRecord:
    """Persisted mapped Excel output record."""

    id: int
    user_id: int
    raw_file_id: int
    filename: str
    output_path: str
    template_id: Optional[int] = None
    mapping_profile_id: Optional[int] = None
    row_count: int = 0
    file_hash: str = ""
    file_size_bytes: int = 0
    is_deleted: bool = False
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class JobLogRecord:
    """Persisted processing job status and error log entry."""

    id: int
    user_id: int
    raw_file_id: int
    status: str
    job_type: str = "excel_mapping"
    message: str = ""
    mapping_profile_id: Optional[int] = None
    processed_file_id: Optional[int] = None
    created_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None


@dataclass
class MarketplaceAccountRecord:
    """Persisted marketplace account metadata (credentials remain encrypted at rest)."""

    id: int
    user_id: int
    marketplace: str
    account_label: str
    is_active: bool = True
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class MarketplaceUploadRecord:
    """Persisted marketplace upload/feed submission record."""

    id: int
    user_id: int
    processed_file_id: int
    marketplace: str
    status: str
    credential_id: Optional[int] = None
    external_feed_id: Optional[str] = None
    message: str = ""
    raw_response: Dict[str, Any] = field(default_factory=dict)
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class GeneratedSKUImageRecord:
    """Persisted AI-generated angle image links for a product SKU."""

    id: int
    user_id: int
    sku_id: str
    base_image_column: str
    base_image_url: str
    hosted_urls: Dict[str, str] = field(default_factory=dict)
    approved_angles: List[str] = field(default_factory=list)
    updated_template_path: str = ""
    processed_file_id: Optional[int] = None
    raw_file_id: Optional[int] = None
    staged_batch_id: Optional[str] = None
    created_at: Optional[datetime] = None


@dataclass
class ProcessedFileLineageRecord:
    """Complete end-to-end audit lineage for a processed Excel output file."""

    processed_file: ProcessedFileRecord
    job_logs: List[JobLogRecord] = field(default_factory=list)
    generated_sku_images: List[GeneratedSKUImageRecord] = field(default_factory=list)
    marketplace_uploads: List[MarketplaceUploadRecord] = field(default_factory=list)
