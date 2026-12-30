"""PostgreSQL SQLAlchemy ORM models for the Excel-Matcher workflow."""

from datetime import datetime, timezone
import uuid
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import declarative_base

Base = declarative_base()
PG_JSONB = JSON().with_variant(JSONB(), "postgresql")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _uuid_str() -> str:
    return str(uuid.uuid4())


class UserModel(Base):
    """User account and login credentials table."""

    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    full_name = Column(String(255), nullable=True)
    password_hash = Column(String(255), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class AuthOtpModel(Base):
    """Single-use hashed Email OTP verification codes for passwordless sign-in."""

    __tablename__ = "auth_otp_codes"

    id = Column(String(36), primary_key=True, default=_uuid_str)
    email = Column(String(255), nullable=False, index=True)
    purpose = Column(String(40), nullable=False, default="login")
    code_hash = Column(String(128), nullable=False)
    attempts = Column(Integer, nullable=False, default=0)
    max_attempts = Column(Integer, nullable=False, default=5)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    consumed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)


class TemplateModel(Base):
    """User-uploaded variable Excel template schemas (stored by file path)."""

    __tablename__ = "templates"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    file_path = Column(String(512), nullable=False)
    sheet_name = Column(String(255), nullable=False)
    header_row_index = Column(Integer, nullable=False, default=0)
    category_headers_json = Column(JSONB, nullable=False, default=list)
    target_columns_json = Column(JSONB, nullable=False, default=list)
    file_hash = Column(String(64), nullable=False, default="")
    file_size_bytes = Column(BigInteger, nullable=False, default=0)
    is_deleted = Column(Boolean, nullable=False, default=False, index=True)
    deleted_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)


class MappingProfileModel(Base):
    """Versioned user-approved mapping specifications linked to a template."""

    __tablename__ = "mapping_profiles"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "template_id",
            "name",
            "version",
            name="uq_mapping_profile_user_tpl_name_ver",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    template_id = Column(Integer, ForeignKey("templates.id"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    version = Column(Integer, nullable=False, default=1)
    is_active = Column(Boolean, nullable=False, default=True)
    rules_json = Column(JSONB, nullable=False, default=list)
    defaults_json = Column(JSONB, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class RawFileModel(Base):
    """Uploaded raw Excel file references and detected column headers."""

    __tablename__ = "raw_files"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    filename = Column(String(255), nullable=False)
    file_path = Column(String(512), nullable=False)
    columns_json = Column(JSONB, nullable=False, default=list)
    row_count = Column(Integer, nullable=False, default=0)
    file_hash = Column(String(64), nullable=False, default="")
    file_size_bytes = Column(BigInteger, nullable=False, default=0)
    is_deleted = Column(Boolean, nullable=False, default=False, index=True)
    deleted_at = Column(DateTime(timezone=True), nullable=True)
    uploaded_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)


class ProcessedFileModel(Base):
    """Final generated Excel template file references."""

    __tablename__ = "processed_files"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    raw_file_id = Column(Integer, ForeignKey("raw_files.id"), nullable=False, index=True)
    template_id = Column(Integer, ForeignKey("templates.id"), nullable=True, index=True)
    mapping_profile_id = Column(
        Integer, ForeignKey("mapping_profiles.id"), nullable=True, index=True
    )
    filename = Column(String(255), nullable=False)
    output_path = Column(String(512), nullable=False)
    row_count = Column(Integer, nullable=False, default=0)
    file_hash = Column(String(64), nullable=False, default="")
    file_size_bytes = Column(BigInteger, nullable=False, default=0)
    is_deleted = Column(Boolean, nullable=False, default=False, index=True)
    deleted_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class JobLogModel(Base):
    """Execution audit logs for mapping runs and enrichment tasks."""

    __tablename__ = "job_logs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    raw_file_id = Column(Integer, ForeignKey("raw_files.id"), nullable=False, index=True)
    mapping_profile_id = Column(
        Integer, ForeignKey("mapping_profiles.id"), nullable=True, index=True
    )
    processed_file_id = Column(
        Integer, ForeignKey("processed_files.id"), nullable=True, index=True
    )
    job_type = Column(String(60), nullable=False, default="excel_mapping")
    status = Column(String(50), nullable=False)
    message = Column(Text, nullable=False, default="")
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    completed_at = Column(DateTime(timezone=True), nullable=True)


class MarketplaceCredentialModel(Base):
    """Encrypted marketplace API credentials saved per user."""

    __tablename__ = "marketplace_credentials"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "marketplace",
            "account_label",
            name="uq_mp_cred_user_marketplace_label",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    marketplace = Column(String(50), nullable=False, index=True)
    account_label = Column(String(120), nullable=False, default="default")
    encrypted_credentials = Column(Text, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class MarketplaceUploadModel(Base):
    """Tracks automated uploads of processed Excel files to external marketplaces."""

    __tablename__ = "marketplace_uploads"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    processed_file_id = Column(
        Integer, ForeignKey("processed_files.id"), nullable=False, index=True
    )
    credential_id = Column(
        Integer, ForeignKey("marketplace_credentials.id"), nullable=True, index=True
    )
    marketplace = Column(String(50), nullable=False, index=True)
    external_feed_id = Column(String(255), nullable=True, index=True)
    status = Column(String(50), nullable=False, default="pending")
    message = Column(Text, nullable=False, default="")
    raw_response_json = Column(JSONB, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class StagedImageBatchModel(Base):
    """Persistent staging records for AI angle images awaiting user review and approval."""

    __tablename__ = "staged_image_batches"

    id = Column(Integer, primary_key=True, index=True)
    batch_id = Column(String(64), unique=True, nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    processed_file_id = Column(
        Integer, ForeignKey("processed_files.id"), nullable=True, index=True
    )
    processed_file_path = Column(String(512), nullable=False)
    sku_id = Column(String(255), nullable=False, index=True)
    base_image_column = Column(String(120), nullable=False)
    base_image_url = Column(Text, nullable=False)
    requested_angles_json = Column(JSONB, nullable=False, default=list)
    preview_paths_json = Column(JSONB, nullable=False, default=dict)
    approved_angles_json = Column(JSONB, nullable=False, default=list)
    status = Column(String(50), nullable=False, default="pending_approval")
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    expires_at = Column(DateTime(timezone=True), nullable=True)


class GeneratedSKUImageModel(Base):
    """Persisted AI angle image generation results linked to a SKU and processed file."""

    __tablename__ = "generated_sku_images"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    raw_file_id = Column(Integer, ForeignKey("raw_files.id"), nullable=True, index=True)
    processed_file_id = Column(
        Integer, ForeignKey("processed_files.id"), nullable=True, index=True
    )
    staged_batch_id = Column(
        String(64),
        ForeignKey("staged_image_batches.batch_id"),
        nullable=True,
        index=True,
    )
    sku_id = Column(String(255), nullable=False, index=True)
    base_image_column = Column(String(120), nullable=False)
    base_image_url = Column(Text, nullable=False)
    approved_angles_json = Column(JSONB, nullable=False, default=list)
    hosted_urls_json = Column(JSONB, nullable=False, default=dict)
    updated_template_path = Column(String(512), nullable=False, default="")
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)


class WorkspaceModel(Base):
    """Multi-user Catazo catalog workspace."""

    __tablename__ = "workspaces"

    id = Column(String(36), primary_key=True, default=_uuid_str)
    workspace_key = Column(String(255), unique=True, nullable=False, index=True)
    name = Column(String(255), nullable=False)
    owner_email = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class WorkspaceMemberModel(Base):
    """Workspace membership and role/marketplace permissions."""

    __tablename__ = "workspace_members"
    __table_args__ = (
        UniqueConstraint("workspace_id", "email", name="workspace_members_workspace_email_uq"),
    )

    id = Column(String(36), primary_key=True, default=_uuid_str)
    workspace_id = Column(
        String(36),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    email = Column(String(255), nullable=False)
    full_name = Column(String(255), nullable=False, default="")
    role = Column(String(50), nullable=False, default="viewer")
    marketplace_keys = Column(PG_JSONB, nullable=False, default=list)
    status = Column(String(50), nullable=False, default="active")
    invited_by = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class WorkspaceActivityModel(Base):
    """Audit trail of catalog, team, media, and report actions inside a workspace."""

    __tablename__ = "workspace_activity"

    id = Column(String(36), primary_key=True, default=_uuid_str)
    workspace_id = Column(
        String(36),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    actor_user_id = Column(Integer, nullable=True)
    actor_email = Column(String(255), nullable=True)
    actor_name = Column(String(255), nullable=True)
    action = Column(String(120), nullable=False)
    target_type = Column(String(120), nullable=True)
    target_id = Column(String(120), nullable=True)
    details = Column(PG_JSONB, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)


class MarketplaceTemplateModel(Base):
    """Workspace-scoped marketplace Excel template files and saved column mappings."""

    __tablename__ = "marketplace_templates"

    id = Column(String(36), primary_key=True, default=_uuid_str)
    workspace_id = Column(
        String(36),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = Column(String(255), nullable=False)
    marketplace = Column(String(100), nullable=False)
    category = Column(String(255), nullable=False, default="Apparel")
    sheet_name = Column(String(255), nullable=False, default="Sheet1")
    header_row = Column(Integer, nullable=False, default=1)
    file_name = Column(String(255), nullable=False)
    file_size = Column(Integer, nullable=False, default=0)
    file_data = Column(LargeBinary, nullable=False)
    file_path = Column(String(512), nullable=False, default="")
    config = Column(PG_JSONB, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class CatalogRunModel(Base):
    """Persistent browser catalog mapping run state and validation summary."""

    __tablename__ = "catalog_runs"

    id = Column(String(36), primary_key=True, default=_uuid_str)
    workspace_id = Column(
        String(36),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title = Column(String(255), nullable=False)
    marketplace = Column(String(100), nullable=False)
    template_id = Column(
        String(36),
        ForeignKey("marketplace_templates.id", ondelete="SET NULL"),
        nullable=True,
    )
    source_file_name = Column(String(255), nullable=False, default="")
    source_row_count = Column(Integer, nullable=False, default=0)
    mapped_count = Column(Integer, nullable=False, default=0)
    status = Column(String(50), nullable=False, default="draft")
    summary = Column(PG_JSONB, nullable=False, default=dict)
    state = Column(PG_JSONB, nullable=False, default=dict)
    created_by = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class CatalogVersionModel(Base):
    """Versioned exported catalog workbooks saved per workspace/marketplace."""

    __tablename__ = "catalog_versions"

    id = Column(String(36), primary_key=True, default=_uuid_str)
    workspace_id = Column(
        String(36),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    run_id = Column(
        String(36),
        ForeignKey("catalog_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    version_number = Column(Integer, nullable=False)
    marketplace = Column(String(100), nullable=False)
    template_id = Column(
        String(36),
        ForeignKey("marketplace_templates.id", ondelete="SET NULL"),
        nullable=True,
    )
    file_name = Column(String(255), nullable=False)
    file_size = Column(Integer, nullable=False, default=0)
    file_data = Column(LargeBinary, nullable=False)
    file_path = Column(String(512), nullable=False, default="")
    summary = Column(PG_JSONB, nullable=False, default=dict)
    created_by = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)


class ProductModel(Base):
    """Centralized SKU product record inside a workspace."""

    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("workspace_id", "sku", name="products_workspace_sku_uq"),
    )

    id = Column(String(36), primary_key=True, default=_uuid_str)
    workspace_id = Column(
        String(36),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sku = Column(String(255), nullable=False, index=True)
    style_group_id = Column(String(255), nullable=False, default="")
    title = Column(String(500), nullable=False)
    brand = Column(String(255), nullable=False, default="")
    category = Column(String(255), nullable=False, default="")
    marketplace_primary = Column(String(100), nullable=False, default="myntra")
    primary_image_url = Column(Text, nullable=False, default="")
    status = Column(String(50), nullable=False, default="ready", index=True)
    attributes = Column(PG_JSONB, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class ProductVariantModel(Base):
    """Size/color/price/stock variants under a product."""

    __tablename__ = "product_variants"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "variant_sku",
            name="product_variants_workspace_variant_sku_uq",
        ),
    )

    id = Column(String(36), primary_key=True, default=_uuid_str)
    workspace_id = Column(
        String(36),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    product_id = Column(
        String(36),
        ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    variant_sku = Column(String(255), nullable=False)
    size = Column(String(100), nullable=False, default="")
    color = Column(String(100), nullable=False, default="")
    mrp = Column(Numeric(12, 2), nullable=False, default=0)
    selling_price = Column(Numeric(12, 2), nullable=False, default=0)
    stock_qty = Column(Integer, nullable=False, default=0)
    barcode = Column(String(255), nullable=False, default="")
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)


class MarketplaceListingModel(Base):
    """Marketplace-specific listing validation/publish state for a product."""

    __tablename__ = "marketplace_listings"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "product_id",
            "marketplace",
            name="marketplace_listings_workspace_prod_mp_uq",
        ),
    )

    id = Column(String(36), primary_key=True, default=_uuid_str)
    workspace_id = Column(
        String(36),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    product_id = Column(
        String(36),
        ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    marketplace = Column(String(100), nullable=False)
    listing_id = Column(String(255), nullable=False, default="")
    status = Column(String(50), nullable=False, default="ready")
    validation_errors = Column(PG_JSONB, nullable=False, default=list)
    last_run_id = Column(
        String(36),
        ForeignKey("catalog_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class MediaAssetModel(Base):
    """Workspace Media Studio asset (pulled URL, uploaded photo, or AI-generated angle)."""

    __tablename__ = "media_assets"

    id = Column(String(36), primary_key=True, default=_uuid_str)
    workspace_id = Column(
        String(36),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    product_id = Column(
        String(36),
        ForeignKey("products.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    sku = Column(String(255), nullable=False, default="", index=True)
    role = Column(String(50), nullable=False, default="angle")
    source = Column(String(50), nullable=False, default="upload")
    source_url = Column(Text, nullable=False, default="")
    file_path = Column(String(512), nullable=False, default="")
    mime_type = Column(String(120), nullable=False, default="image/jpeg")
    bytes_size = Column(Integer, nullable=False, default=0)
    status = Column(String(50), nullable=False, default="pending_review", index=True)
    image_data = Column(LargeBinary, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)


class MarketplaceAccountModel(Base):
    """Workspace-scoped marketplace seller account records and encrypted credentials."""

    __tablename__ = "marketplace_accounts"

    id = Column(String(36), primary_key=True, default=_uuid_str)
    workspace_id = Column(
        String(36),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    marketplace = Column(String(100), nullable=False)
    account_name = Column(String(255), nullable=False)
    seller_id = Column(String(255), nullable=False, default="")
    encrypted_credentials = Column(Text, nullable=False, default="")
    metadata_json = Column("metadata", PG_JSONB, nullable=False, default=dict)
    status = Column(String(50), nullable=False, default="connected")
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class ReportExportModel(Base):
    """Archived ZIP / workbook report exports per workspace."""

    __tablename__ = "report_exports"

    id = Column(String(36), primary_key=True, default=_uuid_str)
    workspace_id = Column(
        String(36),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    run_id = Column(
        String(36),
        ForeignKey("catalog_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    kind = Column(String(60), nullable=False, default="export_zip")
    marketplace = Column(String(100), nullable=False, default="")
    title = Column(String(255), nullable=False, default="")
    file_name = Column(String(255), nullable=False)
    mime_type = Column(String(150), nullable=False, default="application/zip")
    file_size = Column(Integer, nullable=False, default=0)
    file_data = Column(LargeBinary, nullable=False)
    file_path = Column(String(512), nullable=False, default="")
    metadata_json = Column("metadata", PG_JSONB, nullable=False, default=dict)
    created_by = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
