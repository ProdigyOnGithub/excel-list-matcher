"""PostgreSQL SQLAlchemy ORM models for the Catazo UI workspace endpoints."""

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
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import declarative_base

PG_JSONB = JSON().with_variant(JSONB(), "postgresql")
WorkspaceBase = declarative_base()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _uuid_str() -> str:
    return str(uuid.uuid4())


class WorkspaceModel(WorkspaceBase):
    __tablename__ = "workspaces"

    id = Column(String(36), primary_key=True, default=_uuid_str)
    workspace_key = Column(String(64), unique=True, nullable=False, default="primary")
    name = Column(String(160), nullable=False, default="Email Fashion")
    owner_email = Column(String(255), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now)


class WorkspaceMemberModel(WorkspaceBase):
    __tablename__ = "workspace_members"
    __table_args__ = (
        UniqueConstraint("workspace_id", "email", name="uq_ws_member_workspace_email"),
    )

    id = Column(String(36), primary_key=True, default=_uuid_str)
    workspace_id = Column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, nullable=True, index=True)
    email = Column(String(255), nullable=False, index=True)
    full_name = Column(String(160), nullable=False, default="")
    role = Column(String(50), nullable=False, default="marketplace_manager")
    marketplace_keys = Column(PG_JSONB, nullable=False, default=list)
    status = Column(String(30), nullable=False, default="pending")
    invited_by = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    joined_at = Column(DateTime(timezone=True), nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now)


class WorkspaceActivityModel(WorkspaceBase):
    __tablename__ = "workspace_activity"

    id = Column(String(36), primary_key=True, default=_uuid_str)
    workspace_id = Column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    actor_user_id = Column(Integer, nullable=True)
    actor_email = Column(String(255), nullable=False, default="")
    actor_name = Column(String(160), nullable=False, default="")
    action = Column(String(100), nullable=False)
    entity_type = Column(String(60), nullable=False, default="workspace")
    entity_id = Column(String(64), nullable=True)
    details = Column(PG_JSONB, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now, index=True)


class WorkspaceTemplateModel(WorkspaceBase):
    __tablename__ = "marketplace_templates"

    id = Column(String(36), primary_key=True, default=_uuid_str)
    workspace_id = Column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    marketplace_key = Column(String(64), nullable=False, index=True)
    marketplace_label = Column(String(120), nullable=False)
    category = Column(String(120), nullable=False, default="General")
    template_name = Column(String(180), nullable=False)
    file_name = Column(String(255), nullable=False)
    storage_path = Column(String(512), nullable=False)
    content_type = Column(String(160), nullable=False, default="application/octet-stream")
    file_bytes = Column(BigInteger, nullable=False, default=0)
    header_row = Column(Integer, nullable=False, default=1)
    data_start_row = Column(Integer, nullable=False, default=2)
    sheet_name = Column(String(120), nullable=True)
    config = Column(PG_JSONB, nullable=False, default=dict)
    active = Column(Boolean, nullable=False, default=True)
    created_by = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)


class CatalogRunModel(WorkspaceBase):
    __tablename__ = "catalog_runs"

    id = Column(String(36), primary_key=True, default=_uuid_str)
    workspace_id = Column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    catalog_name = Column(String(160), nullable=False)
    input_type = Column(String(40), nullable=False, default="raw_catalog")
    catalog_status = Column(String(50), nullable=False, default="Processing")
    destination_status = Column(PG_JSONB, nullable=False, default=dict)
    source_filename = Column(String(255), nullable=False)
    source_storage_path = Column(String(512), nullable=False)
    source_bytes = Column(BigInteger, nullable=False, default=0)
    source_sheet = Column(String(120), nullable=True)
    source_headers = Column(PG_JSONB, nullable=False, default=list)
    marketplace_keys = Column(PG_JSONB, nullable=False, default=list)
    source_rows = Column(Integer, nullable=False, default=0)
    status = Column(String(40), nullable=False, default="uploaded")
    ready_count = Column(Integer, nullable=False, default=0)
    review_count = Column(Integer, nullable=False, default=0)
    error_count = Column(Integer, nullable=False, default=0)
    output_manifest = Column(PG_JSONB, nullable=False, default=list)
    created_by = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now, index=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now)


class CatalogVersionModel(WorkspaceBase):
    __tablename__ = "catalog_versions"
    __table_args__ = (
        UniqueConstraint("workspace_id", "catalog_run_id", "version_number", name="uq_ws_cat_version"),
    )

    id = Column(String(36), primary_key=True, default=_uuid_str)
    workspace_id = Column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    catalog_run_id = Column(String(36), ForeignKey("catalog_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    version_number = Column(Integer, nullable=False)
    file_name = Column(String(255), nullable=False)
    storage_path = Column(String(512), nullable=False)
    content_type = Column(String(160), nullable=False, default="application/octet-stream")
    file_bytes = Column(BigInteger, nullable=False, default=0)
    source_rows = Column(Integer, nullable=False, default=0)
    version_note = Column(String(255), nullable=False, default="Catalog upload")
    created_by = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)


class WorkspaceProductModel(WorkspaceBase):
    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("workspace_id", "source_run_id", "product_key", name="uq_ws_product_run_key"),
    )

    id = Column(String(36), primary_key=True, default=_uuid_str)
    workspace_id = Column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    source_run_id = Column(String(36), ForeignKey("catalog_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    product_key = Column(String(180), nullable=False)
    title = Column(String(512), nullable=False, default="")
    brand = Column(String(180), nullable=True)
    category = Column(String(180), nullable=True)
    description = Column(Text, nullable=True)
    source_data = Column(PG_JSONB, nullable=False, default=dict)
    created_by = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now)


class WorkspaceVariantModel(WorkspaceBase):
    __tablename__ = "product_variants"
    __table_args__ = (
        UniqueConstraint("workspace_id", "product_id", "sku", name="uq_ws_variant_product_sku"),
    )

    id = Column(String(36), primary_key=True, default=_uuid_str)
    workspace_id = Column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    product_id = Column(String(36), ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True)
    sku = Column(String(180), nullable=False)
    source_row_index = Column(Integer, nullable=False, default=0)
    variant_data = Column(PG_JSONB, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now)


class MarketplaceListingModel(WorkspaceBase):
    __tablename__ = "marketplace_listings"
    __table_args__ = (
        UniqueConstraint("workspace_id", "product_id", "template_id", name="uq_ws_listing_prod_tpl"),
    )

    id = Column(String(36), primary_key=True, default=_uuid_str)
    workspace_id = Column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    product_id = Column(String(36), ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True)
    marketplace_key = Column(String(64), nullable=False, index=True)
    template_id = Column(String(36), ForeignKey("marketplace_templates.id"), nullable=False, index=True)
    listing_status = Column(String(60), nullable=False, default="In Catazo")
    seller_account_label = Column(String(160), nullable=False, default="Not connected")
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now)


class MediaAssetModel(WorkspaceBase):
    __tablename__ = "media_assets"

    id = Column(String(36), primary_key=True, default=_uuid_str)
    workspace_id = Column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    product_id = Column(String(36), ForeignKey("products.id", ondelete="CASCADE"), nullable=True, index=True)
    variant_id = Column(String(36), ForeignKey("product_variants.id", ondelete="CASCADE"), nullable=True, index=True)
    source_run_id = Column(String(36), ForeignKey("catalog_runs.id", ondelete="CASCADE"), nullable=True, index=True)
    parent_asset_id = Column(String(36), ForeignKey("media_assets.id"), nullable=True)
    source_url = Column(Text, nullable=False, default="")
    storage_path = Column(String(512), nullable=True)
    view_key = Column(String(50), nullable=False, default="main")
    asset_type = Column(String(30), nullable=False, default="original")
    review_status = Column(String(30), nullable=False, default="pending_review")
    generation_prompt = Column(Text, nullable=True)
    mime_type = Column(String(80), nullable=True)
    review_note = Column(Text, nullable=True)
    approved_by = Column(Integer, nullable=True)
    approved_at = Column(DateTime(timezone=True), nullable=True)
    asset_name = Column(String(180), nullable=True)
    marketplace_key = Column(String(64), nullable=True)
    created_by = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now, index=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now)


class MarketplaceAccountSetupModel(WorkspaceBase):
    __tablename__ = "marketplace_accounts"

    id = Column(String(36), primary_key=True, default=_uuid_str)
    workspace_id = Column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    marketplace_key = Column(String(64), nullable=False, index=True)
    account_name = Column(String(160), nullable=False, default="")
    seller_identifier = Column(String(180), nullable=True)
    auth_method = Column(String(80), nullable=False, default="setup_required")
    setup_status = Column(String(60), nullable=False, default="setup_required")
    connection_status = Column(String(60), nullable=False, default="Not connected")
    metadata_json = Column(PG_JSONB, nullable=False, default=dict)
    last_verified_at = Column(DateTime(timezone=True), nullable=True)
    last_error = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now)
