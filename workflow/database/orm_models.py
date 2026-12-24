"""PostgreSQL SQLAlchemy ORM models for the Excel-Matcher workflow."""

from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import declarative_base

Base = declarative_base()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class UserModel(Base):
    """User account and login credentials table."""

    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    full_name = Column(String(255), nullable=True)
    password_hash = Column(String(255), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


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
    uploaded_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)


class ProcessedFileModel(Base):
    """Final generated Excel template file references."""

    __tablename__ = "processed_files"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    raw_file_id = Column(Integer, ForeignKey("raw_files.id"), nullable=False, index=True)
    mapping_profile_id = Column(
        Integer, ForeignKey("mapping_profiles.id"), nullable=True, index=True
    )
    filename = Column(String(255), nullable=False)
    output_path = Column(String(512), nullable=False)
    row_count = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)


class JobLogModel(Base):
    """Execution audit logs for mapping runs."""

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
    status = Column(String(50), nullable=False)
    message = Column(Text, nullable=False, default="")
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)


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


class GeneratedSKUImageModel(Base):
    """Persisted AI angle image generation results linked to a SKU and base image URL."""

    __tablename__ = "generated_sku_images"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    raw_file_id = Column(Integer, ForeignKey("raw_files.id"), nullable=True, index=True)
    sku_id = Column(String(255), nullable=False, index=True)
    base_image_column = Column(String(120), nullable=False)
    base_image_url = Column(Text, nullable=False)
    hosted_urls_json = Column(JSONB, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
