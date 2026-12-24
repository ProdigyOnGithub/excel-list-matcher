"""Abstract database contract for users, templates, mappings, files, credentials, and uploads."""

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from workflow.schemas import (
    GeneratedSKUImageRecord,
    JobLogRecord,
    MappingProfileRecord,
    MappingSpec,
    MarketplaceAccountRecord,
    MarketplaceUploadRecord,
    ProcessedFileRecord,
    RawFileRecord,
    SKUImageGenerationResult,
    TemplateRecord,
    TemplateSchema,
    UserRecord,
)


class DatabaseInterface(ABC):
    """Storage-agnostic contract for persisting all Excel-Matcher workflow data."""

    @abstractmethod
    def init_schema(self) -> None:
        """Create database tables if they do not already exist."""

    @abstractmethod
    def health_check(self) -> bool:
        """Verify database connectivity."""

    # --- Users & Authentication ---
    @abstractmethod
    def create_user(
        self, email: str, password: str, full_name: Optional[str] = None
    ) -> UserRecord:
        """Create a new user with a securely hashed password."""

    @abstractmethod
    def authenticate_user(self, email: str, password: str) -> Optional[UserRecord]:
        """Verify email and password; return UserRecord if valid else None."""

    @abstractmethod
    def get_user_by_id(self, user_id: int) -> Optional[UserRecord]:
        """Fetch a user record by primary ID."""

    @abstractmethod
    def get_user_by_email(self, email: str) -> Optional[UserRecord]:
        """Fetch a user record by normalized email address."""

    # --- Variable Templates ---
    @abstractmethod
    def save_template(
        self, user_id: int, name: str, schema: TemplateSchema
    ) -> TemplateRecord:
        """Persist an uploaded target template schema (file path reference)."""

    @abstractmethod
    def get_template(
        self, template_id: int, user_id: int
    ) -> Optional[TemplateRecord]:
        """Fetch a template owned by `user_id`."""

    @abstractmethod
    def list_templates(self, user_id: int) -> List[TemplateRecord]:
        """List all templates owned by `user_id`."""

    @abstractmethod
    def delete_template(self, template_id: int, user_id: int) -> bool:
        """Delete a template owned by `user_id`. Returns True if deleted."""

    # --- Saved & Versioned Mappings ---
    @abstractmethod
    def save_mapping_profile(
        self, user_id: int, spec: MappingSpec
    ) -> MappingProfileRecord:
        """Create version 1 of a user-approved mapping profile."""

    @abstractmethod
    def update_mapping_profile(
        self, profile_id: int, user_id: int, spec: MappingSpec
    ) -> MappingProfileRecord:
        """Create a new version row for an updated mapping profile."""

    @abstractmethod
    def get_mapping_profile(
        self, profile_id: int, user_id: int
    ) -> Optional[MappingProfileRecord]:
        """Fetch a specific mapping profile version owned by `user_id`."""

    @abstractmethod
    def list_mapping_profiles(
        self,
        user_id: int,
        template_id: Optional[int] = None,
        active_only: bool = True,
    ) -> List[MappingProfileRecord]:
        """List saved mapping profiles for a user (optionally filtered by template/active)."""

    # --- Raw & Processed Files + Job Logs ---
    @abstractmethod
    def save_raw_file(
        self,
        user_id: int,
        filename: str,
        file_path: str,
        columns: Optional[List[str]] = None,
        row_count: int = 0,
    ) -> RawFileRecord:
        """Record an uploaded raw Excel file path and detected columns."""

    @abstractmethod
    def get_raw_file(
        self, raw_file_id: int, user_id: int
    ) -> Optional[RawFileRecord]:
        """Fetch a raw file record owned by `user_id`."""

    @abstractmethod
    def save_processed_file(
        self,
        user_id: int,
        raw_file_id: int,
        filename: str,
        output_path: str,
        mapping_profile_id: Optional[int] = None,
        row_count: int = 0,
    ) -> ProcessedFileRecord:
        """Record a final generated template Excel file path."""

    @abstractmethod
    def get_processed_file(
        self, file_id: int, user_id: int
    ) -> Optional[ProcessedFileRecord]:
        """Fetch a generated output file record owned by `user_id`."""

    @abstractmethod
    def list_processed_files(self, user_id: int) -> List[ProcessedFileRecord]:
        """List all generated output files owned by `user_id`."""

    @abstractmethod
    def log_job(
        self,
        user_id: int,
        raw_file_id: int,
        status: str,
        message: str = "",
        mapping_profile_id: Optional[int] = None,
        processed_file_id: Optional[int] = None,
    ) -> JobLogRecord:
        """Record mapping execution status and error details."""

    @abstractmethod
    def list_job_logs(
        self, user_id: int, raw_file_id: Optional[int] = None
    ) -> List[JobLogRecord]:
        """List execution job logs for a user."""

    # --- Marketplace Credentials & Uploads ---
    @abstractmethod
    def save_marketplace_credentials(
        self,
        user_id: int,
        marketplace: str,
        credentials: Dict[str, Any],
        account_label: str = "default",
    ) -> MarketplaceAccountRecord:
        """Encrypt and save (or update) marketplace API login details for a user."""

    @abstractmethod
    def get_marketplace_credentials(
        self,
        user_id: int,
        marketplace: str,
        account_label: str = "default",
    ) -> Optional[Dict[str, Any]]:
        """Decrypt and return saved marketplace API credentials for automated upload."""

    @abstractmethod
    def list_marketplace_accounts(
        self, user_id: int, marketplace: Optional[str] = None
    ) -> List[MarketplaceAccountRecord]:
        """List saved marketplace accounts (metadata only; secrets stay encrypted)."""

    @abstractmethod
    def delete_marketplace_credentials(
        self,
        user_id: int,
        marketplace: str,
        account_label: str = "default",
    ) -> bool:
        """Remove saved marketplace credentials for a user account."""

    @abstractmethod
    def create_marketplace_upload(
        self,
        user_id: int,
        processed_file_id: int,
        marketplace: str,
        status: str = "pending",
        credential_id: Optional[int] = None,
        external_feed_id: Optional[str] = None,
        message: str = "",
        raw_response: Optional[Dict[str, Any]] = None,
    ) -> MarketplaceUploadRecord:
        """Record a marketplace upload submission attempt."""

    @abstractmethod
    def update_marketplace_upload(
        self,
        upload_id: int,
        user_id: int,
        status: str,
        external_feed_id: Optional[str] = None,
        message: str = "",
        raw_response: Optional[Dict[str, Any]] = None,
    ) -> MarketplaceUploadRecord:
        """Update status and feed details on a marketplace upload record."""

    @abstractmethod
    def list_marketplace_uploads(
        self, user_id: int, processed_file_id: Optional[int] = None
    ) -> List[MarketplaceUploadRecord]:
        """List marketplace upload history for a user."""

    # --- AI Generated SKU Images ---
    @abstractmethod
    def save_generated_sku_images(
        self,
        user_id: int,
        result: SKUImageGenerationResult,
        raw_file_id: Optional[int] = None,
    ) -> GeneratedSKUImageRecord:
        """Persist hosted AI angle image URLs generated for a SKU base image."""

    @abstractmethod
    def get_generated_sku_images(
        self,
        user_id: int,
        sku_id: str,
        base_image_url: Optional[str] = None,
    ) -> Optional[GeneratedSKUImageRecord]:
        """Fetch previously generated AI image links for a SKU."""
