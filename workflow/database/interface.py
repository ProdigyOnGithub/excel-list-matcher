"""Abstract database contract for users, templates, mappings, files, credentials, and images."""

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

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

    # --- Catazo Multi-Workspace, Team & Activity ---
    @abstractmethod
    def list_user_workspaces(self, user: UserRecord) -> List[Dict[str, Any]]:
        """Auto-activate pending invites for user and list all active workspaces."""

    @abstractmethod
    def create_workspace(
        self, user: UserRecord, full_name: str, workspace_name: str
    ) -> Dict[str, Any]:
        """Create a new workspace owned by user."""

    @abstractmethod
    def get_workspace_context(
        self, user: UserRecord, workspace_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Resolve active workspace and membership for user."""

    @abstractmethod
    def list_workspace_team(
        self, user: UserRecord, workspace_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """List all members and pending invites for a workspace."""

    @abstractmethod
    def invite_workspace_member(
        self,
        user: UserRecord,
        email: str,
        full_name: str = "",
        role: str = "editor",
        marketplace_keys: Optional[List[str]] = None,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Invite or add a teammate to the workspace."""

    @abstractmethod
    def update_workspace_member(
        self,
        user: UserRecord,
        member_id: str,
        role: Optional[str] = None,
        marketplace_keys: Optional[List[str]] = None,
        status: Optional[str] = None,
        full_name: Optional[str] = None,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Update role, status, or marketplace permissions for a workspace member."""

    @abstractmethod
    def remove_workspace_member(
        self, user: UserRecord, member_id: str, workspace_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Remove a teammate from the workspace."""

    @abstractmethod
    def list_workspace_activity(
        self,
        user: UserRecord,
        limit: int = 80,
        action_filter: Optional[str] = None,
        q: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Return paginated workspace audit activity entries and plan history window."""

    @abstractmethod
    def record_workspace_activity(
        self,
        user: UserRecord,
        action: str,
        target_type: Optional[str] = None,
        target_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Append an activity event to the workspace audit log."""

    # --- Catazo Workspace Templates, Runs, Versions, Products & Reports ---
    @abstractmethod
    def list_workspace_templates(
        self, user: UserRecord, workspace_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """List workspace marketplace templates."""

    @abstractmethod
    def save_workspace_template(
        self,
        user: UserRecord,
        name: str,
        marketplace: str,
        category: str,
        sheet_name: str,
        header_row: int,
        file_name: str,
        file_data: bytes,
        config_dict: Optional[Dict[str, Any]] = None,
        template_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Upload or update a marketplace template in workspace storage."""

    @abstractmethod
    def get_workspace_template_file(
        self, user: UserRecord, template_id: str, workspace_id: Optional[str] = None
    ) -> Tuple[str, bytes]:
        """Download binary bytes for a workspace template."""

    @abstractmethod
    def update_workspace_template(
        self,
        user: UserRecord,
        template_id: str,
        config_dict: Optional[Dict[str, Any]] = None,
        name: Optional[str] = None,
        category: Optional[str] = None,
        sheet_name: Optional[str] = None,
        header_row: Optional[int] = None,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Update template metadata or saved column mapping config."""

    @abstractmethod
    def delete_workspace_template(
        self, user: UserRecord, template_id: str, workspace_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Delete a workspace template."""

    @abstractmethod
    def list_catalog_runs(
        self,
        user: UserRecord,
        summary_only: bool = False,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        limit: int = 50,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """List catalog runs or aggregated reporting summary for the workspace."""

    @abstractmethod
    def create_catalog_run(
        self,
        user: UserRecord,
        title: str,
        marketplace: str,
        template_id: Optional[str] = None,
        source_file_name: str = "",
        source_row_count: int = 0,
        summary: Optional[Dict[str, Any]] = None,
        state: Optional[Dict[str, Any]] = None,
        source_file_bytes: Optional[bytes] = None,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create a catalog run (and initial version v1 if source_file_bytes is provided)."""

    @abstractmethod
    def get_catalog_run(
        self, user: UserRecord, run_id: str, workspace_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Fetch a single catalog run owned by the workspace."""

    @abstractmethod
    def update_catalog_run(
        self,
        user: UserRecord,
        run_id: str,
        payload: Dict[str, Any],
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Update status, counts, destination_status, or output manifest on a catalog run."""

    @abstractmethod
    def list_catalog_versions(
        self,
        user: UserRecord,
        run_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """List saved workbook versions for a catalog run or workspace."""

    @abstractmethod
    def create_catalog_version(
        self,
        user: UserRecord,
        run_id: str,
        file_name: str,
        file_data: bytes,
        marketplace: str = "",
        template_id: Optional[str] = None,
        summary: Optional[Dict[str, Any]] = None,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create a numbered workbook version for a catalog run."""

    @abstractmethod
    def get_latest_catalog_version_file(
        self, user: UserRecord, run_id: str, workspace_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Fetch latest workbook version bytes (or fallback to archived report/source) for a run."""

    @abstractmethod
    def list_workspace_products(
        self,
        user: UserRecord,
        run_id: Optional[str] = None,
        status_filter: Optional[str] = None,
        search: Optional[str] = None,
        workspace_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """List workspace products with variants and marketplace listings."""

    @abstractmethod
    def import_workspace_products(
        self,
        user: UserRecord,
        rows: List[Dict[str, Any]],
        run_id: Optional[str] = None,
        template_ids: Optional[List[str]] = None,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Upsert products, variants, and marketplace listings from catalog rows."""

    @abstractmethod
    def list_report_exports(
        self, user: UserRecord, limit: int = 50, workspace_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """List archived report ZIP/workbook exports in the workspace."""

    @abstractmethod
    def create_report_export(
        self,
        user: UserRecord,
        file_name: str,
        file_data: bytes,
        mime_type: str = "application/zip",
        kind: str = "export_zip",
        marketplace: str = "",
        title: str = "",
        run_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Save an exported ZIP or report file in the workspace archive."""

    @abstractmethod
    def get_report_export(
        self, user: UserRecord, report_id: str, workspace_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Fetch report archive metadata and binary payload."""

    @abstractmethod
    def delete_report_export(
        self, user: UserRecord, report_id: str, workspace_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Delete an archived report export from the workspace."""

    # --- Catazo Workspace Media Studio ---
    @abstractmethod
    def get_media_summary(
        self,
        user: UserRecord,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Aggregate Media Studio counts, per-marketplace stats, and timeline."""

    @abstractmethod
    def list_media_assets(
        self,
        user: UserRecord,
        product_id: Optional[str] = None,
        run_id: Optional[str] = None,
        unassigned: bool = False,
        status_filter: Optional[str] = None,
        limit: int = 120,
        workspace_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """List workspace Media Studio assets."""

    @abstractmethod
    def lookup_media_targets(
        self,
        user: UserRecord,
        query: str,
        marketplace_key: Optional[str] = None,
        run_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Search workspace SKUs/variants for Media Studio."""

    @abstractmethod
    def resolve_media_pull_target(
        self,
        user: UserRecord,
        product_id: Optional[str] = None,
        variant_id: Optional[str] = None,
        marketplace_key: Optional[str] = None,
        explicit_url: str = "",
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Resolve source image URL and check for an existing pulled asset for a SKU."""

    @abstractmethod
    def create_media_asset(
        self,
        user: UserRecord,
        file_name: str,
        mime_type: str,
        image_data: bytes,
        sku: str = "",
        product_id: Optional[str] = None,
        variant_id: Optional[str] = None,
        role: str = "main",
        source: str = "upload",
        source_url: str = "",
        status: str = "pending_review",
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Persist a Media Studio image asset and return serialized metadata."""

    @abstractmethod
    def get_media_asset(
        self, user: UserRecord, asset_id: str, workspace_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Return Media Studio asset metadata and binary image bytes."""

    @abstractmethod
    def review_media_assets(
        self,
        user: UserRecord,
        asset_ids: List[str],
        review_status: str,
        workspace_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Approve or reject Media Studio assets."""

    @abstractmethod
    def assign_media_assets(
        self,
        user: UserRecord,
        asset_ids: List[str],
        product_id: str,
        variant_id: Optional[str] = None,
        marketplace_key: Optional[str] = None,
        workspace_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Assign approved Media Studio assets to a SKU/product."""

    # --- Catazo Workspace Seller Accounts ---
    @abstractmethod
    def list_workspace_marketplace_accounts(
        self, user: UserRecord, workspace_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """List saved marketplace seller accounts for the workspace."""

    @abstractmethod
    def save_workspace_marketplace_account(
        self,
        user: UserRecord,
        marketplace: str,
        account_name: str,
        seller_id: str = "",
        credentials: Optional[Dict[str, Any]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Save or update a workspace marketplace seller account."""

    @abstractmethod
    def delete_workspace_marketplace_account(
        self, user: UserRecord, account_id: str, workspace_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Remove a workspace marketplace seller account."""

    # --- Email OTP Authentication ---
    @abstractmethod
    def create_auth_otp(
        self,
        email: str,
        code_hash: str,
        expires_at: datetime,
        max_attempts: int = 5,
        cooldown_seconds: int = 60,
        purpose: str = "login",
    ) -> None:
        """Store a single-use hashed OTP for email authentication with resend cooldown."""

    @abstractmethod
    def verify_and_consume_auth_otp(
        self,
        email: str,
        code: str,
        verify_fn: Callable[[str, str], bool],
        purpose: str = "login",
    ) -> None:
        """Validate latest active OTP for email, increment attempt counter on mismatch, and consume."""

    @abstractmethod
    def get_or_create_email_user(
        self, email: str, full_name: Optional[str] = None
    ) -> UserRecord:
        """Return existing active user by email or create a new passwordless account."""
