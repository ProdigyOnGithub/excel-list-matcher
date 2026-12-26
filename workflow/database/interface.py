"""Abstract database contract for users, templates, mappings, files, credentials, and images."""

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, Tuple

from workflow.schemas import (
    GeneratedSKUImageRecord,
    JobLogRecord,
    MappingProfileRecord,
    MappingSpec,
    MarketplaceAccountRecord,
    MarketplaceUploadRecord,
    ProcessedFileLineageRecord,
    ProcessedFileRecord,
    RawFileRecord,
    SKUImageGenerationResult,
    StagedAngleImages,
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
        self,
        user_id: int,
        name: str,
        schema: TemplateSchema,
        file_hash: str = "",
        file_size_bytes: int = 0,
    ) -> TemplateRecord:
        """Persist an uploaded target template schema (file path reference)."""

    @abstractmethod
    def get_template(
        self, template_id: int, user_id: int
    ) -> Optional[TemplateRecord]:
        """Fetch a non-deleted template owned by `user_id`."""

    @abstractmethod
    def list_templates(self, user_id: int) -> List[TemplateRecord]:
        """List all non-deleted templates owned by `user_id`."""

    @abstractmethod
    def delete_template(self, template_id: int, user_id: int) -> bool:
        """Soft-delete a template owned by `user_id`. Returns True if deleted."""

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
        file_hash: str = "",
        file_size_bytes: int = 0,
    ) -> RawFileRecord:
        """Record an uploaded raw Excel file path and detected columns."""

    @abstractmethod
    def get_raw_file(
        self, raw_file_id: int, user_id: int
    ) -> Optional[RawFileRecord]:
        """Fetch a raw file record owned by `user_id`."""

    @abstractmethod
    def list_raw_files(self, user_id: int) -> List[RawFileRecord]:
        """List all non-deleted raw Excel files uploaded by `user_id`."""

    @abstractmethod
    def save_processed_file(
        self,
        user_id: int,
        raw_file_id: int,
        filename: str,
        output_path: str,
        template_id: Optional[int] = None,
        mapping_profile_id: Optional[int] = None,
        row_count: int = 0,
        file_hash: str = "",
        file_size_bytes: int = 0,
    ) -> ProcessedFileRecord:
        """Record a final generated template Excel file path."""

    @abstractmethod
    def update_processed_file_metadata(
        self,
        file_id: int,
        user_id: int,
        output_path: Optional[str] = None,
        row_count: Optional[int] = None,
        file_hash: Optional[str] = None,
        file_size_bytes: Optional[int] = None,
    ) -> ProcessedFileRecord:
        """Update hash/size/path after an approved processed file is enriched in-place."""

    @abstractmethod
    def get_processed_file(
        self, file_id: int, user_id: int
    ) -> Optional[ProcessedFileRecord]:
        """Fetch a generated output file record owned by `user_id`."""

    @abstractmethod
    def list_processed_files(self, user_id: int) -> List[ProcessedFileRecord]:
        """List all non-deleted generated output files owned by `user_id`."""

    @abstractmethod
    def get_processed_file_lineage(
        self, file_id: int, user_id: int
    ) -> Optional[ProcessedFileLineageRecord]:
        """Return a processed file alongside its job logs, generated SKU images, and marketplace uploads."""

    @abstractmethod
    def log_job(
        self,
        user_id: int,
        raw_file_id: int,
        status: str,
        message: str = "",
        mapping_profile_id: Optional[int] = None,
        processed_file_id: Optional[int] = None,
        job_type: str = "excel_mapping",
    ) -> JobLogRecord:
        """Create a job log entry."""

    @abstractmethod
    def update_job_log(
        self,
        job_id: int,
        user_id: int,
        status: str,
        message: Optional[str] = None,
        processed_file_id: Optional[int] = None,
    ) -> JobLogRecord:
        """Update an existing job log status, message, and completion timestamp."""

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
    def get_marketplace_credential_bundle(
        self,
        user_id: int,
        marketplace: str,
        account_label: str = "default",
    ) -> Optional[Tuple[int, Dict[str, Any]]]:
        """Return `(credential_id, decrypted_credentials)` in a single lookup."""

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
    def get_marketplace_upload(
        self, upload_id: int, user_id: int
    ) -> Optional[MarketplaceUploadRecord]:
        """Fetch a single marketplace upload record owned by `user_id`."""

    @abstractmethod
    def update_marketplace_upload(
        self,
        upload_id: int,
        user_id: int,
        status: str,
        external_feed_id: Optional[str] = None,
        message: Optional[str] = None,
        raw_response: Optional[Dict[str, Any]] = None,
    ) -> MarketplaceUploadRecord:
        """Update status and feed details on a marketplace upload record."""

    @abstractmethod
    def list_marketplace_uploads(
        self, user_id: int, processed_file_id: Optional[int] = None
    ) -> List[MarketplaceUploadRecord]:
        """List marketplace upload history for a user."""

    # --- Staged & Published AI SKU Images ---
    @abstractmethod
    def create_staged_image_batch(
        self,
        user_id: int,
        staged: StagedAngleImages,
    ) -> StagedAngleImages:
        """Persist a staged AI angle batch awaiting user selection and approval."""

    @abstractmethod
    def get_staged_image_batch(
        self, batch_id: str, user_id: int
    ) -> Optional[StagedAngleImages]:
        """Load a staged AI angle batch owned by `user_id`."""

    @abstractmethod
    def update_staged_image_batch_status(
        self,
        batch_id: str,
        user_id: int,
        status: str,
        approved_angles: Optional[List[str]] = None,
    ) -> StagedAngleImages:
        """Update approval status and selected angles on a staged AI image batch."""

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

    @abstractmethod
    def list_generated_sku_images(
        self,
        user_id: int,
        processed_file_id: Optional[int] = None,
        sku_id: Optional[str] = None,
    ) -> List[GeneratedSKUImageRecord]:
        """List hosted AI SKU image records filtered by processed file or SKU."""
