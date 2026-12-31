# Excel-Matcher (Catazo) — Complete Codebase Guide

A comprehensive folder-by-folder, file-by-file, and function-by-function reference for the entire repository (backend Python modules, FastAPI routers, PostgreSQL ORM/persistence layer, mail and AI image pipelines, Catazo v2 frontend, and automated tests).

---

## Table of Contents

1. [Repository Folder Map](#1-repository-folder-map)
2. [Root Entrypoint & Config Files](#2-root-entrypoint--config-files)
3. [`workflow/` — Core Variable-Template Excel Mapping Engine](#3-workflow--core-variable-template-excel-mapping-engine)
4. [`workflow/database/` — ORM Models & PostgreSQL Persistence](#4-workflowdatabase--orm-models--postgresql-persistence)
5. [`workflow/image_pipeline/` — Two-Stage AI Image Pipeline](#5-workflowimage_pipeline--two-stage-ai-image-pipeline)
6. [`workflow/mail/` — Mail Provider Interface & Resend SMTP](#6-workflowmail--mail-provider-interface--resend-smtp)
7. [`workflow/marketplace_upload/` — Marketplace Upload Factory](#7-workflowmarketplace_upload--marketplace-upload-factory)
8. [`workflow/routers/` — FastAPI Routers, Dependencies & Schemas](#8-workflowrouters--fastapi-routers-dependencies--schemas)
9. [`frontend/public/` — Catazo v2 Web Studio](#9-frontendpublic--catazo-v2-web-studio)
10. [`tests/` — Automated Test Suite](#10-tests--automated-test-suite)

---

## 1. Repository Folder Map

```text
Excel-Matcher/
├── api.py                              # FastAPI entrypoint, startup lifespan, global error handler & UI routes
├── config.py                           # Centralized .env-backed Config dataclass & masked summary
├── requirements.txt                    # Python package dependencies
├── .env                                # Local runtime secrets (git-ignored)
├── .env.example                        # Safe environment variable template
├── .gitignore                          # Excludes venv, caches, .env, generated outputs & uploads
├── CHANGELOG_CATAZO_V2_INTEGRATION.md  # Detailed log of Catazo v2 integration & backend consolidation
├── CHANGELOG_ROLE_AND_GAP_FIXES.md     # Detailed log of Email OTP, role alignment & serializer fixes
├── CODEBASE_GUIDE.md                   # This document
├── REQUIRED_FEATURES_BY_PRIORITY.md    # Prioritized P0–P4 roadmap of remaining features & fixes
├── workflow/                           # All core backend domain packages
│   ├── __init__.py                     # Top-level re-exports for mapping classes
│   ├── schemas.py                      # Shared dataclasses, enums, constants, WorkspaceError & image/SKU helpers
│   ├── transforms.py                   # 1-to-1 Direct, UUID, and Constant transform strategies + registry
│   ├── templates.py                    # Excel TemplateParser & formatting-preserving ExcelWriter
│   ├── suggester.py                    # Marketplace knowledge packs (Myntra/Amazon) & MappingSuggester
│   ├── engine.py                       # MappingEngine orchestrating validation, preview, transform & export
│   ├── database/                       # SQLAlchemy ORM models, DatabaseInterface & PostgresDatabase
│   ├── image_pipeline/                 # Multi-angle AI generator, ImgBB/local hosts, SSRF fetch & SKU service
│   ├── mail/                           # MailProvider interface & ResendMailProvider (SMTP API)
│   ├── marketplace_upload/             # MarketplaceUploaderFactory + Amazon SP-API & Myntra adapters
│   └── routers/                        # FastAPI routers (auth/workspace, matching/catalog, images/media, marketplaces)
├── frontend/
│   └── public/                         # Catazo v2 HTML/CSS/JS web UI served directly by FastAPI
│       ├── index.html                  # Main SPA shell & ordered script/style loader
│       ├── login.html                  # Passwordless 2-step Email OTP sign-in page
│       ├── onboarding.html             # First-time workspace creation screen
│       ├── handoff/index.html          # Lightweight redirect shim to `/`
│       ├── sidebar.js                  # Shared sidebar navigation & role-based link visibility
│       ├── app.js                      # Core SPA state, API helper, auth, wizard, team, templates & export
│       ├── billing.js / billing.css    # Billing & Usage overview, Report Archive & enhanced Activity Log
│       ├── dashboard.js                # Unified Overview team access panel & metric helpers
│       ├── catalog-workflow.js         # Validation vs conversion workflow overrides on app.js
│       ├── product-workspace.js / .css # Product-first catalog view, listing statuses & media review wizard
│       ├── catalog-workspace-v7.js/.css# Marketplace-ready catalog uploads, versions, seller accounts & SKU media
│       ├── catalog-workspace-v8.js/.css# Overview analytics charts, demo catalog table & Media Studio v2
│       ├── theme.css                   # Global visual theme tokens and layout styling
│       ├── assets/marketplaces/        # Brand SVG logos (amazon, flipkart, myntra, nykaa)
│       └── vendor/                     # Bundled client-side xlsx.full.min.js & jszip.min.js libraries
├── tests/                              # pytest suite covering config, DB, mail, image pipeline, engine & routers
├── uploads/                            # Runtime directory for user-uploaded workbooks/templates/media (ignored)
├── outputs/                            # Runtime directory for processed Excel files, previews & reports (ignored)
└── venv/                               # Local Python virtual environment (ignored)
```

---

## 2. Root Entrypoint & Config Files

### `api.py` (95 lines)
Main FastAPI application entry point connecting all API routers and serving the Catazo v2 static frontend.
- **`async def lifespan(_)`**: FastAPI lifespan context manager. Creates `config.upload_dir` and `config.output_dir`, and initializes the PostgreSQL schema (`get_db_service().init_schema()`) on startup when both `credentials_encryption_key` and `resolved_database_url` are set.
- **`def create_app(frontend_dir=...)`**: Instantiates `FastAPI(title="Catazo API", lifespan=lifespan)`, mounts all 4 routers (`auth_router`, `matching_router`, `image_generation_router`, `marketplace_router`), registers exception handling, serves HTML entry pages, and mounts `StaticFiles` at `/`.
  - **`workspace_error_handler(_, exc)`**: Converts any uncaught `WorkspaceError` into a JSON response `{ "detail": exc.message, "error": exc.message }` using `exc.status_code`.
  - **`health_check()` (`GET /health`)**: Returns `{"status": "ok", "env": config.app_env}`.
  - **`serve_login()` (`GET /login`)** & **`serve_login_html()` (`GET /login.html`)**: Returns `frontend/public/login.html`.
  - **`serve_onboarding()` (`GET /onboarding.html`)**: Returns `frontend/public/onboarding.html`.
  - **`serve_handoff()` (`GET /handoff`)**: Returns `frontend/public/handoff/index.html`.
  - **`serve_root()` (`GET /`)**: Returns `frontend/public/index.html`.

### `config.py` (227 lines)
Centralized environment-backed configuration using `python-dotenv`.
- **`class Config`**: Frozen dataclass holding application paths & upload limits (`app_env`, `upload_dir`, `output_dir`, `max_source_upload_mb` = 25, `max_template_upload_mb` = 20, `max_ready_catalog_upload_mb` = 12, `max_media_upload_mb` = 8, `max_media_upload_count` = 8 — matching the frontend's original limits), JWT/bcrypt security (`jwt_secret`, `jwt_algorithm`, `jwt_expire_minutes`, `bcrypt_rounds`), PostgreSQL & Fernet encryption (`database_url`, `postgres_host`, `postgres_port`, `postgres_db`, `postgres_user`, `postgres_password`, `credentials_encryption_key`), AI image settings (`gemini_api_key`, `nano_banana_model`), ImgBB hosting (`imgbb_api_key`, `imgbb_timeout`), Resend SMTP (`resend_api_key`, `resend_smtp_host`, `resend_smtp_port`, `resend_smtp_user`, `resend_from_email`), generic SMTP fallback (`smtp_host`, `smtp_port`, `smtp_user`, `smtp_password`, `smtp_use_tls`, `smtp_from_email`, `smtp_from_name`), and OTP policy (`otp_expire_minutes`, `otp_max_attempts`, `otp_resend_cooldown_seconds`).
  - **`from_env(cls, env_file=..., override=...)`**: Loads `.env` if present and parses environment variables with typed `_env`, `_env_int`, and `_env_bool` helpers.
  - **`resolved_database_url` (property)**: Returns explicit `database_url` or builds a URL-encoded `postgresql+psycopg2://` DSN from `postgres_*` fields.
  - **`validate_required(self, fields=...)`**: Raises `ValueError` listing any empty required config keys.
  - **`safe_summary(self)`**: Returns non-sensitive settings with secrets masked as `"***"`.
  - **`__repr__(self)`**: Renders `Config(<safe_summary>)` so secrets never leak in logs/tracebacks.
- **`def get_config(env_file=..., override=...)`**: Returns a freshly parsed `Config` instance (used across modules so tests can monkeypatch cleanly).

### Supporting Root Files
- **`.env` / `.env.example`**: Actual local secrets (git-ignored) and the checked-in placeholder template including upload limit defaults (`MAX_*_UPLOAD_MB`, `MAX_MEDIA_UPLOAD_COUNT`), PostgreSQL, JWT, Fernet, Gemini, ImgBB, and Resend SMTP/OTP keys.
- **`requirements.txt`**: Python dependencies (`fastapi`, `uvicorn[standard]`, `python-jose[cryptography]`, `python-dotenv`, `SQLAlchemy`, `psycopg2-binary`, `bcrypt`, `cryptography`, `pandas`, `openpyxl`, `python-multipart`, `google-genai`, `pillow`).
- **`.gitignore`**: Excludes `venv/`, `__pycache__/`, `*.py[cod]`, `.pytest_cache/`, `.env`, `*.db`, and generated runtime folders under `outputs/` and `uploads/`.
- **`CHANGELOG_CATAZO_V2_INTEGRATION.md`**, **`CHANGELOG_ROLE_AND_GAP_FIXES.md`** & **`REQUIRED_FEATURES_BY_PRIORITY.md`**: Historical change logs documenting prior milestones plus the prioritized P0–P4 feature/fix checklist.

---

## 3. `workflow/` — Core Variable-Template Excel Mapping Engine

### `workflow/__init__.py` (125 lines)
Re-exports core mapping classes, schemas, transforms, suggester, and image/marketplace package types at the top level of `workflow`.

### `workflow/schemas.py` (467 lines)
Central data contracts, enums, validation helpers, and workspace domain constants.
- **`_normalize_token_text(name)`**: Splits camelCase/PascalCase and letter-digit boundaries into underscore-separated tokens for accurate header matching.
- **`detect_image_columns(columns)`**: Uses regex token matching (`_IMAGE_TOKEN_RE`) to identify target columns meant for product image URLs while avoiding false positives.
- **`is_sku_column(column_name)`**: Returns `True` if a normalized column name matches known SKU identifiers (e.g., `vendorSkuCode`, `SKU`, `seller_sku`).
- **`TransformType(str, Enum)`**: Enum of supported column mapping strategies: `DIRECT`, `UUID`, and `CONSTANT`.
- **`TemplateSchema`**: Parsed structure of a target Excel template (`template_id`, `sheet_name`, `header_row_index`, `category_headers`, `target_columns`, `template_file_path`, `image_columns`). `__post_init__` auto-populates `image_columns` when omitted.
- **`ColumnRule`**: Declarative rule mapping raw column(s) into one target column (`target_column`, `transform_type`, `source_columns`, `default_value`, `required`, `params`).
- **`MappingSpec`**: Full serializable mapping configuration for a template.
  - `get_rule(target_col)`: Looks up the rule for a given target column name.
  - `to_json()` / `from_json(data)`: Round-trip JSON serialization for PostgreSQL storage.
- **`validate_mapping_spec(spec, schema=...)`**: Enforces 1-to-1 direct mapping (exactly 1 non-empty source column per `DIRECT` rule) and verifies that if a template has image columns, at least one image column has a direct mapping.
- **Pipeline & Persistence Dataclasses**: `ExecutionContext`, `CredentialField`, `UploadResult`, `SKUImageOption`, `StagedAngleImages`, `SKUImageGenerationResult`, `UserRecord`, `TemplateRecord`, `MappingProfileRecord`, `RawFileRecord`, `ProcessedFileRecord`, `JobLogRecord`, `MarketplaceAccountRecord`, `MarketplaceUploadRecord`, `GeneratedSKUImageRecord`, `ProcessedFileLineageRecord`.
- **Workspace Role & Status Constants**: `WORKSPACE_MARKETPLACE_KEYS`, `WORKSPACE_TEAM_ROLES` (`owner`, `admin`, `marketplace_manager`, `reviewer`, `editor`, `viewer`), `WORKSPACE_MANAGER_ROLES`, `WORKSPACE_REVIEW_ROLES`, `ALLOWED_CATALOG_STATUSES`.
- **`WorkspaceError(Exception)`**: Domain error carrying `(status_code, message)` converted to HTTP JSON responses by FastAPI.

### `workflow/transforms.py` (112 lines)
Strategy-pattern implementations for transforming raw DataFrame columns.
- **`TransformStrategy(ABC)`**: Base class with default `validate(df, rule)` hook and abstract `apply(df, rule, ctx) -> pd.Series`.
- **`DirectTransform`**: Validates exactly one source column exists in `df` and returns its 1-to-1 copied series cleanly (preserving nullable dtypes/NaT safety).
- **`UUIDTransform`**: Generates a unique UUID string per row (used for SKU identifier columns).
- **`ConstantTransform`**: Fills every row with a configured constant/override value or `""`.
- **`TransformRegistry`**: Maps `TransformType` enum values to concrete strategies via `register(transform_type, strategy)` and `get(transform_type)`.
- **`create_default_registry()`**: Builds a registry pre-loaded with `DirectTransform`, `UUIDTransform`, and `ConstantTransform`.

### `workflow/templates.py` (190 lines)
Excel template parsing and workbook writing.
- **`TemplateParser`**:
  - `_clean_row_values(row_vals)`: Converts cell values to stripped strings (`None` → `""`).
  - `detect_header_row(file_path, sheet_name=..., max_scan_rows=...)`: Scans the first N rows scoring distinct non-empty cells and known header hint hits (`_KNOWN_HEADER_HINTS`) to detect the 0-based header row index.
  - `parse(file_path, header_row=..., sheet_name=...)`: Extracts target columns, optional category header row directly above headers, selected sheet name, and auto-detected `image_columns` into a `TemplateSchema`.
- **`ExcelWriter`**:
  - `write(df, output_path, schema)`: Dispatches to template-cloning writer when `schema.template_file_path` exists, otherwise writes a flat workbook.
  - `_write_cloning_template(df, output_path, schema)`: Opens the original template via `openpyxl`, clears old sample rows below the header row, writes new rows preserving header formatting/layout, and saves.
  - `_write_flat_excel(df, output_path)`: Replaces `NaN`/`NaT` with `""` and exports via `pandas.DataFrame.to_excel(..., index=False)`.

### `workflow/suggester.py` (334 lines)
Domain knowledge packs and draft mapping auto-suggester.
- **`_norm_col(name)`**: Normalizes column headers to lowercase alphanumeric tokens for alias matching.
- **`KnowledgePack(ABC)`**: Abstract contract providing `domain_name`, `get_aliases()`, `get_defaults()`, and `get_rule_hints(target_cols)`.
- **`MyntraKnowledgePack`**: Encapsulates Myntra dropship 1-to-1 column aliases, defaults, and UUID/direct rule hints.
- **`AmazonKnowledgePack`**: Encapsulates Amazon flat-file 1-to-1 column aliases, defaults, and rule hints.
- **`MappingSuggester`**:
  - `__init__(packs=...)`: Registers domain knowledge packs.
  - `suggest(raw_df, schema, name=...)`: Produces a draft `MappingSpec` using UUID generation for SKU columns, 1-to-1 exact/alias matching for remaining columns, and fallback selection of a real image-URL column when needed.
  - `_match_column(target, raw_cols, aliases)`: Finds the best 1-to-1 raw column match via exact then normalized alias comparison.
  - `_find_any_raw_image_column(raw_df, raw_cols)`: Prefers raw columns whose actual values contain HTTP/HTTPS URLs (falling back to header-name matching) to satisfy at-least-one image mapping.

### `workflow/engine.py` (150 lines)
Orchestration engine executing validated mapping specifications against raw Excel files.
- **`MappingEngine`**:
  - `__init__(registry, writer)`: Accepts a `TransformRegistry` and `ExcelWriter`.
  - `run(raw_path, output_path, schema, spec, info=...)`: Loads raw Excel, executes `_apply_mapping`, writes target Excel via `writer.write`, and returns `output_path`.
  - `preview(raw_df, schema, spec, info=..., limit=...)`: Runs `_apply_mapping` in memory on the first `limit` rows.
  - `_apply_mapping(raw_df, schema, spec, info=..., output_dir=...)`: Validates spec against schema, resolves columns, merges defaults/runtime overrides, executes registered transform strategies column-by-column, and reindexes output to `schema.target_columns`.
  - `_resolve_and_validate_columns(df, spec, schema=...)`: Strips header names, verifies required 1-to-1 direct source columns exist (throwing user-friendly missing-column `ValueError` messages), and ensures image column coverage.

---

## 4. `workflow/database/` — ORM Models & PostgreSQL Persistence

### `workflow/database/__init__.py` (59 lines)
Exports `DatabaseInterface`, `PostgresDatabase`, `Base`, and all 23 SQLAlchemy ORM model classes.

### `workflow/database/orm_models.py` (620 lines)
Defines `Base`, `PG_JSONB` (`JSON().with_variant(JSONB(), "postgresql")`), shared `_utc_now()` and `_uuid_str()` helpers, and **23 PostgreSQL ORM tables**:
- **Core Workflow & Auth (11 tables):**
  - `UserModel` (`users`): Email, optional `full_name`, nullable `password_hash` (supports passwordless Email OTP accounts), `is_active`, timestamps.
  - `AuthOtpModel` (`auth_otp_codes`): Single-use HMAC-SHA256 hashed OTP codes with `purpose`, `attempts`, `max_attempts`, `expires_at`, and `consumed_at`.
  - `TemplateModel` (`templates`): Legacy variable-template metadata & file path reference, hash/size, soft-delete flags.
  - `MappingProfileModel` (`mapping_profiles`): Versioned JSON mapping specs unique per `(user_id, template_id, name, version)`.
  - `RawFileModel` (`raw_files`): Uploaded raw Excel file metadata, detected columns, hash/size, soft-delete flags.
  - `ProcessedFileModel` (`processed_files`): Output Excel references linked to raw file, template, and mapping profile.
  - `JobLogModel` (`job_logs`): Audit records for `excel_mapping` and `ai_image_enrichment` runs with status & completion timestamp.
  - `MarketplaceCredentialModel` (`marketplace_credentials`): Fernet-encrypted seller API credentials per `(user_id, marketplace, account_label)`.
  - `MarketplaceUploadModel` (`marketplace_uploads`): Tracks external marketplace feed submissions and statuses.
  - `StagedImageBatchModel` (`staged_image_batches`): Persisted staging records for AI angle preview images awaiting user approval.
  - `GeneratedSKUImageModel` (`generated_sku_images`): Persisted approved AI angle image hosted URLs linked to SKU and processed file.
- **Catazo Multi-Workspace & Catalog Studio (12 tables):**
  - `WorkspaceModel` (`workspaces`): Multi-user workspace identity (`id` UUID, `workspace_key`, `name`, `owner_email`).
  - `WorkspaceMemberModel` (`workspace_members`): Team memberships with `role`, `marketplace_keys` (`PG_JSONB`), `status` (`active`/`pending`/`suspended`), unique `(workspace_id, email)`, plus PostgreSQL partial unique index `(workspace_id, user_id) WHERE user_id IS NOT NULL`.
  - `WorkspaceActivityModel` (`workspace_activity`): Workspace audit events (actor, action, target, details JSONB).
  - `MarketplaceTemplateModel` (`marketplace_templates`): Workspace marketplace template binaries (`LargeBinary`) + disk path + saved mapping `config` (`PG_JSONB`).
  - `CatalogRunModel` (`catalog_runs`): Catalog validation/conversion/import run records, summaries, and state JSON.
  - `CatalogVersionModel` (`catalog_versions`): Numbered workbook version binaries (`LargeBinary`) per run.
  - `ProductModel` (`products`): Normalized workspace SKU products unique per `(workspace_id, sku)`.
  - `ProductVariantModel` (`product_variants`): Size/color/price/stock/barcode variants unique per `(workspace_id, variant_sku)`.
  - `MarketplaceListingModel` (`marketplace_listings`): Per-marketplace listing state, validation errors, and `last_run_id`.
  - `MediaAssetModel` (`media_assets`): Uploaded, URL-pulled, and AI-generated images stored as binary (`LargeBinary`) with review status and optional product linkage.
  - `MarketplaceAccountModel` (`marketplace_accounts`): Workspace seller accounts with optional Fernet-encrypted credentials.
  - `ReportExportModel` (`report_exports`): Archived ZIP/workbook export reports stored in DB + disk mirror.

### `workflow/database/interface.py` (746 lines)
Defines the storage-agnostic abstract contract **`DatabaseInterface(ABC)`** (implemented by `PostgresDatabase` in production and `InMemoryDatabase` in router tests), covering:
- **Lifecycle:** `init_schema`, `health_check`.
- **Users & Auth:** `create_user`, `authenticate_user`, `get_user_by_id`, `get_user_by_email`, `create_auth_otp`, `verify_and_consume_auth_otp`, `get_or_create_email_user`.
- **Core Matching & Lineage:** `save_template`, `get_template`, `list_templates`, `delete_template`, `save_mapping_profile`, `update_mapping_profile`, `get_mapping_profile`, `list_mapping_profiles`, `save_raw_file`, `get_raw_file`, `list_raw_files`, `save_processed_file`, `update_processed_file_metadata`, `get_processed_file`, `list_processed_files`, `get_processed_file_lineage`, `log_job`, `update_job_log`, `list_job_logs`.
- **Marketplace Credentials & Uploads:** `save_marketplace_credentials`, `get_marketplace_credentials`, `get_marketplace_credential_bundle`, `list_marketplace_accounts`, `delete_marketplace_credentials`, `create_marketplace_upload`, `get_marketplace_upload`, `update_marketplace_upload`, `list_marketplace_uploads`.
- **Staged & Published SKU Images:** `create_staged_image_batch`, `get_staged_image_batch`, `update_staged_image_batch_status`, `save_generated_sku_images`, `get_generated_sku_images`, `list_generated_sku_images`.
- **Multi-Workspace, Team & Activity:** `list_user_workspaces`, `create_workspace`, `get_workspace_context`, `list_workspace_team`, `invite_workspace_member`, `update_workspace_member`, `remove_workspace_member`, `list_workspace_activity`, `record_workspace_activity`.
- **Workspace Catalog, Templates, Versions, Products & Reports:** `list_workspace_templates`, `save_workspace_template`, `get_workspace_template_file`, `update_workspace_template`, `delete_workspace_template`, `list_catalog_runs`, `create_catalog_run`, `get_catalog_run`, `update_catalog_run`, `list_catalog_versions`, `create_catalog_version`, `get_latest_catalog_version_file`, `list_workspace_products`, `import_workspace_products`, `list_report_exports`, `create_report_export`, `get_report_export`, `delete_report_export`.
- **Workspace Media Studio & Seller Accounts:** `get_media_summary`, `list_media_assets`, `lookup_media_targets`, `resolve_media_pull_target`, `create_media_asset`, `get_media_asset`, `review_media_assets`, `assign_media_assets`, `list_workspace_marketplace_accounts`, `save_workspace_marketplace_account`, `delete_workspace_marketplace_account`.

### `workflow/database/postgres.py` (3889 lines)
Concrete PostgreSQL implementation **`PostgresDatabase(DatabaseInterface)`** using SQLAlchemy, `bcrypt`, and `Fernet` symmetric encryption. Reuses `_utc_now` from `orm_models.py`.
- **Connection & Security Helpers:**
  - `__init__(...)`: Validates PostgreSQL DSN, creates SQLAlchemy engine/sessionmaker (or accepts injected mocks), initializes `Fernet` cipher and bcrypt rounds.
  - `_normalize_postgres_url(url)`: Rejects non-PostgreSQL DSNs and converts legacy `postgres://` to `postgresql+psycopg2://`.
  - `_session_scope()`: Transactional context manager (commit on success, rollback on exception, always close).
  - `_hash_password` / `_verify_password`: bcrypt salting, hashing, and checking.
  - `_encrypt_credentials` / `_decrypt_credentials`: JSON + Fernet at-rest encryption/decryption for seller credentials.
  - `_require_owned(...)`: Ensures user ownership (and non-deleted flag) for legacy tables.
- **Lifecycle:**
  - `_ensure_database_exists()`: Automatically connects to the `postgres` maintenance DB and runs `CREATE DATABASE` if the configured target DB doesn't exist yet.
  - `init_schema()`: Calls `Base.metadata.create_all`, applies additive `ALTER TABLE` upgrades (including `users.password_hash DROP NOT NULL`), drops legacy single-workspace index `workspace_members_user_id_uq`, and creates multi-workspace partial unique index `workspace_members_workspace_user_uq`.
  - `health_check()`: Runs `SELECT 1`.
- **Record Mappers & Domain Helpers:**
  - Legacy dataclasses: `_to_user_record`, `_to_template_record`, `_to_mapping_profile_record`, `_to_raw_file_record`, `_to_processed_file_record`, `_to_job_log_record`, `_to_marketplace_account_record`, `_to_marketplace_upload_record`, `_to_staged_image_batch`, `_to_generated_sku_image_record`.
  - Catazo JSON serializers: `_iso`, `_valid_uuid`, `_normalize_marketplace_keys`, `_safe_float`, `_safe_int`, `_parse_date_range`, `_marketplace_label`, `_connection_status_label`, `_to_workspace_dict`, `_to_member_dict`, `_to_activity_dict`, `_to_ws_template_dict` (includes `file_bytes`, `data_start_row`, `marketplace_label`, `active`), `_to_run_dict` (includes `source_bytes`, `indexed_product_count`), `_to_version_dict` (includes `file_bytes`), `_to_media_dict`, `_to_report_dict` (includes `file_bytes` & `catalog_name` matching `billing.js`), `_to_ws_account_dict` (includes `connection_status` mapped to `"Connected"` / `"Not connected"` / `"Connection error"` matching `catalog-workspace-v7.js`), `_ensure_utc`.
- **Workspace Access Control Helpers:**
  - `_activate_pending_invites(db, user)`: Auto-activates `"pending"` / `"invited"` memberships matching the signed-in user's email and records `teammate_joined`.
  - `_resolve_workspace_member(db, user, workspace_id)`: Validates optional `X-Workspace-Id` membership or picks the user's first active workspace.
  - `_require_role(member, allowed_roles)`: Raises `WorkspaceError(403, ...)` if role is not permitted.
  - `_require_marketplace_access(member, marketplace)`: Grants `owner`/`admin` access to all marketplaces; requires explicit `marketplace in member.marketplace_keys` for all other roles.
  - `_log_activity_tx(...)`: Appends audit entries inside the active DB transaction.
- **Role-Enforced Domain Operations:**
  - `list_workspace_team`, `invite_workspace_member` (supports `admin`, `marketplace_manager`, `reviewer`, `editor`, `viewer`; sets `"pending"`; reactivates suspended/pending rows; requires marketplaces for non-admins), `update_workspace_member`, `remove_workspace_member` (deletes unaccepted pending invites; soft-deactivates active members to `"suspended"`), `list_workspace_activity` (admin-only with `q`, date range, pagination, `plan_name`, `history_days`).
  - `save_workspace_template`, `get_workspace_template_file`, `update_workspace_template`, `delete_workspace_template`, `create_catalog_run` (stores `source_bytes` and initial v1 workbook), `list_catalog_runs` (with date-range `summary=1` KPI/timeline aggregation), `update_catalog_run`, `create_catalog_version`, `get_latest_catalog_version_file` (base64 export).
  - `list_workspace_products` (enriches `product_id`, `listing_id`, `listing_status`, `sku_list`, `sku_count`, `image_count`, `approved_image_count`, `pending_image_count`, `seller_account_label`, `template_category`), `import_workspace_products` (upserts products, variants, listings & updates `indexed_product_count`).
  - `create_report_export`, `list_report_exports`, `get_report_export`, `delete_report_export`.
  - `get_media_summary`, `list_media_assets` (supports `product_id`, `run_id`, `unassigned`, `status_filter`), `lookup_media_targets` (includes `source_image_url`), `resolve_media_pull_target` (resolves a SKU's `primary_image_url` / `attributes.image_urls[0]` when `url` is omitted, checks role/marketplace access, and returns any existing pulled/uploaded asset for reuse), `create_media_asset`, `get_media_asset`, `review_media_assets` (allows `reviewer` role within assigned marketplaces), `assign_media_assets`.
  - `list_workspace_marketplace_accounts`, `save_workspace_marketplace_account` (Fernet-encrypted credentials), `delete_workspace_marketplace_account`.
- **Email OTP Auth Persistence:**
  - `create_auth_otp`: Enforces resend cooldown (`429`), invalidates stale active OTPs for `(email, purpose)`, and inserts hashed OTP.
  - `verify_and_consume_auth_otp`: Enforces expiry, max attempts (`429`), and single-use consumption; commits failed attempt increments before raising `WorkspaceError`.
  - `get_or_create_email_user`: Returns existing active user or inserts a new passwordless `UserModel(password_hash=None)`.

---

## 5. `workflow/image_pipeline/` — Two-Stage AI Image Pipeline

### `workflow/image_pipeline/__init__.py` (23 lines)
Re-exports `ImageGenerator`, `ImageHost`, `ImgBBImageHost`, `LocalDiskImageHost`, `NanoBananaAngleGenerator`, `ImageGenerationPipeline`, and `SKUImageGenerationService`.

### `workflow/image_pipeline/generator_interface.py` (33 lines)
- **`ImageGenerator(ABC)`**: Interface requiring `generate_angle(source_image, angle, product_context=..., aspect_ratio=...)` and `generate_multiple_angles(source_image, angles, product_context=..., aspect_ratio=...)`.

### `workflow/image_pipeline/host_interface.py` (18 lines)
- **`ImageHost(ABC)`**: Interface requiring `upload_image(image, filename=...) -> str`.

### `workflow/image_pipeline/imgbb_host.py` (95 lines)
- **`ImgBBImageHost(ImageHost)`**: Uploads base64-encoded images to `https://api.imgbb.com/1/upload` using `IMGBB_API_KEY` from `Config`.
  - `_to_bytes(image)`: Converts `bytes`, `PIL.Image`, or local file path to raw PNG/file bytes.
  - `upload_image(image, filename=...)`: POSTs form-encoded payload to ImgBB and returns the hosted HTTPS URL.

### `workflow/image_pipeline/local_host.py` (39 lines)
- **`LocalDiskImageHost(ImageHost)`**: Development fallback host writing generated images into `config.output_dir / "generated_angles"` and returning saved disk paths via `upload_image(image, filename=...)`.

### `workflow/image_pipeline/nano_banana.py` (260 lines)
- **`NanoBananaAngleGenerator(ImageGenerator)`**: Google Gemini / Nano Banana implementation via `google-genai`.
  - `__init__(api_key=..., model=..., client=...)`: Resolves `MODEL_ALIASES`, loads `GEMINI_API_KEY` from `Config` (unless test `client` is injected), and initializes `genai.Client`.
  - `_load_image(source)`: Loads a reference RGB `PIL.Image` from `PIL.Image`, `bytes`, HTTP/HTTPS URL, or local file path.
  - `_build_prompt(angle, product_context=...)`: Combines identity-preservation guidance with `ANGLE_PRESETS` (`side`, `back`, `three_quarter`, `detail`, `look_shot`, `top_down`).
  - `_extract_image_from_response(response)`: Extracts inline image bytes from the Gemini response parts into a `PIL.Image`.
  - `_build_generation_config(aspect_ratio)`: Builds `types.GenerateContentConfig` (or plain dict when testing with an injected fake client without `google-genai`).
  - `generate_angle(...)`: Generates one camera angle image (optionally saving to `output_path`).
  - `generate_multiple_angles(...)`: Generates 1–4 explicitly requested angles (enforcing the cap of 4).
- **`generate_product_angles(...)`**: Standalone convenience wrapper around `NanoBananaAngleGenerator`.

### `workflow/image_pipeline/pipeline.py` (308 lines)
SSRF-safe remote image helpers and two-stage generate-then-approve pipeline.
- **`is_blocked_external_url(raw_url)`**: Blocks non-`http`/`https` schemes, `localhost`, `.local`, `.internal`, and any IP/DNS target that is not globally routable.
- **`download_public_https_image(raw_url, max_bytes=...)`**: Fetches a remote image safely (checking both initial and redirect URLs), verifies `image/*` content type and 8 MB limit, and returns `(bytes, content_type, ext)`.
- **`ImageGenerationPipeline`**:
  - `resolve_target_angles(angles, num_images=...)`: Deduplicates explicit angles and enforces 1..4 count (no fallback default angles).
  - `fetch_source_image(source_url)`: Downloads raw source image bytes and validates format.
  - `generate_angles(...)`: Stage 1 — generates requested angles in memory without hosting.
  - `publish_approved(...)`: Stage 2 — hosts only user-approved angles via the configured `ImageHost`.
  - `process_image_url(...)` / `process_image(...)`: Convenience one-step generate-and-host helpers.

### `workflow/image_pipeline/sku_service.py` (539 lines)
Operates exclusively on final processed Excel files (never raw files) to inspect SKUs, stage previews, and write approved hosted URLs back into the workbook.
- **`SKUImageGenerationService`**:
  - `_find_header_row_and_columns(ws, sku_column=..., max_scan_rows=...)`: Detects header row and column index mapping in `openpyxl`.
  - `_load_processed_dataframe(...)`: Loads single- or multi-row-header processed Excel into a DataFrame.
  - `_resolve_sku_column(df, sku_column=...)` / `_detect_image_columns(df, image_columns=...)` / `_filter_sku_rows(df, sku_col, sku_id)`.
  - `list_images_for_sku(...)`: Returns unique `SKUImageOption` items for a SKU.
  - `_select_base_image(options, base_image)`: Selects base image by index, column name, or URL.
  - `generate_for_sku(...)`: Generates requested angles (max 4), saves optional preview PNGs to `preview_dir`, caches in `_pending_batches`, and returns `StagedAngleImages`.
  - `get_staged_batch(batch_id)` / `_load_images_for_batch(batch)`: Loads PIL images from memory or reloads persisted preview PNGs (restart-safe).
  - `_resolve_template_column_for_angle(...)`: Matches angle keys to template image columns using explicit mapping or `DEFAULT_ANGLE_COLUMN_ALIASES`.
  - `apply_urls_to_processed_file(...)`: Writes hosted URLs back into matching SKU rows of the `.xlsx` preserving workbook structure.
  - `approve_and_publish(...)`: Hosts only selected angles and updates the processed workbook in place.

---

## 6. `workflow/mail/` — Mail Provider Interface & Resend SMTP

### `workflow/mail/__init__.py` (9 lines)
Exports `MailProvider` and `ResendMailProvider`.

### `workflow/mail/interface.py` (44 lines)
- **`MailProvider(ABC)`**: Defines abstract methods `is_configured()`, `send_email(to_email, subject, text_body, html_body) -> str`, `send_otp(to_email, code, expire_minutes=...) -> str`, and `send_invite(to_email, workspace_name, inviter_email, login_url) -> bool`.

### `workflow/mail/resend_provider.py` (204 lines)
- **`ResendMailProvider(MailProvider)`**: Sends OTP and workspace invitation emails via Resend's SMTP API (`smtp.resend.com`, port `587` STARTTLS or `465` SSL, username `resend`, password `RESEND_API_KEY`).
  - `_resolved_settings()`: Reads constructor overrides or fresh `get_config(env_file=None)` (falling back to `SMTP_PASSWORD` / `onboarding@resend.dev` when unset).
  - `is_configured()`: Returns `True` when an API key or SMTP password is set.
  - `send_email(...)`: Builds MIME plain-text + HTML `EmailMessage`, sends over `SMTP_SSL` (`465`) or `SMTP` + `STARTTLS` (`587`), returns `"resend_smtp"` (or `"console"` in `development` mode when unconfigured; raises `RuntimeError` in non-dev).
  - `send_otp(...)`: HTML-escapes the 6-digit code, sends via `send_email`, and logs `[Catazo DEV OTP]` to terminal when in `"console"` dev mode.
  - `send_invite(...)`: HTML-escapes workspace/inviter/link fields and sends an invitation email, returning `True` only if actually dispatched over Resend SMTP.

---

## 7. `workflow/marketplace_upload/` — Marketplace Upload Factory

### `workflow/marketplace_upload/__init__.py` (13 lines)
Exports `MarketplaceUploader`, `MarketplaceUploaderFactory`, `AmazonMarketplaceUploader`, and `MyntraMarketplaceUploader`.

### `workflow/marketplace_upload/interface.py` (53 lines)
- **`MarketplaceUploader(ABC)`**: Abstract base defining `marketplace_name` (property), `credential_schema()` (classmethod), `validate_credentials(credentials)`, `authenticate(credentials)`, `upload_file(file_path, credentials, options=...)`, and `get_upload_status(feed_id, credentials)`.

### `workflow/marketplace_upload/factory.py` (60 lines)
- **`MarketplaceUploaderFactory`**: Registry factory with `register(marketplace, uploader_cls)`, `create(marketplace, **kwargs)`, `list_marketplaces()`, and `get_credential_schema(marketplace)` (pre-registered with `amazon` and `myntra`).

### `workflow/marketplace_upload/amazon.py` (85 lines)
- **`AmazonMarketplaceUploader(MarketplaceUploader)`**: Declares Amazon SP-API credential schema (`seller_id`, `marketplace_id`, `refresh_token`, `lwa_client_id`, `lwa_client_secret`, etc.). `authenticate`, `upload_file`, and `get_upload_status` define the concrete adapter surface for SP-API feeds.

### `workflow/marketplace_upload/myntra.py` (58 lines)
- **`MyntraMarketplaceUploader(MarketplaceUploader)`**: Declares Myntra Partner credential schema (`merchant_id`, `client_secret`, `store_code`, etc.) and concrete uploader interface methods.

---

## 8. `workflow/routers/` — FastAPI Routers, Dependencies & Schemas

### `workflow/routers/__init__.py` (40 lines)
Exports all 4 routers (`auth_router`, `matching_router`, `image_generation_router`, `marketplace_router`), `MailProvider`, `ResendMailProvider`, and shared dependencies.

### `workflow/routers/dependencies.py` (231 lines)
Shared FastAPI dependencies, auth helpers, file hashing, and upload size-limit readers.
- **`get_db_service()`**: Cached `PostgresDatabase` singleton (overrideable in tests).
- **`get_optional_workspace_id(x_workspace_id)`**: Extracts optional `X-Workspace-Id` request header.
- **`raise_workspace_http_error(exc)`**: Converts `WorkspaceError` to FastAPI `HTTPException`.
- **`file_digest_and_size(path)`**: Shared helper computing `(sha256_hex, size_bytes)` for both `matching.py` and `image_generation.py`.
- **`read_file_obj_with_limit(file_obj, max_mb, label=...)`** & **`async read_upload_with_limit(upload, max_mb, label=...)`**: Chunked sync/async upload readers enforcing configured MB caps with HTTP `400` errors.
- **`get_email_sender()`**: Cached `MailProvider` singleton returning `ResendMailProvider()`.
- **`get_template_parser()`**, **`get_mapping_suggester()`**, **`get_mapping_engine()`**, **`get_image_service()`**: Lazy cached domain service singletons.
- **`create_access_token(subject, extra_claims=..., expires_minutes=...)`**: Signs JWT tokens using `config.jwt_secret` and `config.jwt_algorithm`.
- **`get_current_user(credentials=..., cookie_token=..., db=...)`**: Reads Bearer JWT header or `catazo_token` `HttpOnly` cookie, verifies signature/expiry, and returns the active `UserRecord`.

### `workflow/routers/schemas.py` (237 lines)
Pydantic request/response models for OpenAPI docs and request validation:
- **Auth & OTP:** `RegisterRequest`, `LoginRequest`, `UserResponse`, `TokenResponse`, `OtpRequestPayload`, `OtpRequestResponse`, `OtpVerifyPayload`.
- **Templates & Matching:** `TemplateResponse`, `RawFileResponse`, `MappingSaveRequest`, `MappingProfileResponse`, `ProcessedFileResponse`, `JobLogResponse`, `ProcessedFileLineageResponse`.
- **Image Pipeline:** `SKUImageOptionResponse`, `GenerateSKUImagesRequest`, `StagedSKUImagesResponse`, `ApproveSKUImagesRequest`, `ApproveSKUImagesResponse`, `GeneratedSKUImageResponse`.
- **Marketplace:** `CredentialFieldResponse`, `MarketplaceInfoResponse`, `SaveMarketplaceCredentialsRequest`, `MarketplaceAccountResponse`, `MarketplaceUploadRequest`, `MarketplaceUploadResponse`.

### `workflow/routers/auth.py` (575 lines)
Combines `auth_routes` (`/auth/*`) and `account_routes` (`/api/*`) onto `router`.
- **Internal Helpers:** `_to_user_response`, `_set_auth_cookie` (sets `HttpOnly`, `SameSite=lax` cookie), `_otp_hmac_key`, `_hash_otp_code`.
- **Auth Routes (`/auth/*`):**
  - `POST /auth/otp/request` (`request_email_otp`): Generates 6-digit OTP via `secrets.randbelow`, stores HMAC hash, dispatches via `MailProvider.send_otp()`, and clears unissued cooldown lock on transport error.
  - `POST /auth/otp/verify` (`verify_email_otp`): Validates & consumes OTP atomically, fetches/auto-creates passwordless user, issues JWT + cookie.
  - `POST /auth/register` (`register_user`) & `POST /auth/login` (`login_user`): Legacy email+password JWT endpoints retained for API compatibility.
  - `POST /auth/logout` (`logout_user`): Deletes `catazo_token` cookie.
  - `GET /auth/me` (`get_me`): Returns authenticated `UserResponse`.
- **Workspace, Team, Activity & Compatibility Routes (`/api/*`):**
  - `GET /api/account/workspaces` (`list_account_workspaces`), `POST /api/account/workspaces/create` (`create_account_workspace`), `GET /api/account/me` (`get_account_me`), `POST /api/account/bootstrap` (`bootstrap_account`).
  - `GET /api/team` (`list_team`), `POST /api/team` (`invite_team_member` — also emails invites via `MailProvider.send_invite`), `PATCH /api/team` (`update_team_member`), `DELETE /api/team` (`remove_team_member`).
  - `GET /api/activity` (`get_workspace_activity` — supports `q`, `from`, `to`, `page`, `page_size`, `limit`, `action`), `POST /api/activity` (`post_workspace_activity`).
  - `GET /api/platform/admin/me` (`get_platform_admin_me`), `GET /api/billing` (`get_workspace_billing` — real workspace report/usage overview on Freemium beta plan, including `primary_admin`, `monthly_price_paise`, `entitlements.workspaces`, and explicit beta `description` noting paid plans/quotas are not yet enabled), `GET /api/invoices` (`list_workspace_invoices`).

### `workflow/routers/matching.py` (1106 lines)
Handles both the core variable-template API and Catazo workspace catalog/report APIs, enforcing frontend-aligned upload caps (`20 MB` templates, `25 MB` raw/source & versions, `12 MB` `marketplace_ready` runs).
- **Helpers:** `_unique_path`, `_to_template_response`, `_to_raw_file_response`, `_to_mapping_response`, `_to_processed_file_response`, `_json_or_default`, `_inspect_uploaded_template` (uses `TemplateParser.parse(..., header_row=...)` for `.xlsx`/`.xlsm` and `pandas.read_csv` for `.csv`).
- **Core Mapping Routes:** `POST /templates`, `GET /templates`, `GET /templates/{template_id}`, `DELETE /templates/{template_id}`, `GET /raw-files`, `GET /raw-files/{raw_file_id}`, `POST /mappings/suggest`, `POST /mappings`, `PUT /mappings/{profile_id}`, `GET /mappings`, `GET /mappings/{profile_id}`, `POST /process`, `GET /processed-files`, `GET /processed-files/{file_id}/lineage`, `GET /processed-files/{file_id}/download`.
- **Workspace Catalog Routes (`/api/*`):**
  - `GET/POST /api/templates`, `GET/PUT/DELETE /api/templates/{template_id}`.
  - `GET/POST /api/runs` (supports `summary=1` KPI/timeline aggregation), `GET/PUT /api/runs/{run_id}`.
  - `GET/POST /api/catalog-versions` (supports `download=1` base64 workbook retrieval).
  - `GET /api/products`, `POST /api/products/import`.
  - `GET/POST /api/reports`, `GET/DELETE /api/reports/{report_id}`, `GET /api/reports/{report_id}/download`.

### `workflow/routers/image_generation.py` (582 lines)
Combines `images_router` (`/images/*`) and `studio_router` (`/api/*`) onto `router`.
- **Helper:** `_resolve_processed_file` (validates DB ownership or ensures file path stays inside `config.output_dir`).
- **Processed-File AI Angle Routes (`/images/*`):** `GET /images/sku/{sku_id}`, `POST /images/generate`, `GET /images/batches/{batch_id}/previews/{angle}`, `POST /images/approve`.
- **Workspace Media Studio & Proxy Routes (`/api/*`):** `GET /api/media` (`summary=1`, `product_id`, `run_id`, `unassigned`, `status`), `GET /api/media/lookup` (returns `source_image_url`), `POST /api/media/pull` (resolves SKU's stored URL via `resolve_media_pull_target` when `url` is omitted, reuses existing pulled/uploaded asset with `reused: true`, and enforces `config.max_media_upload_mb` via SSRF-checked fetch), `POST /api/media/upload` (enforces `max_media_upload_count` = 8 images and `max_media_upload_mb` = 8 MB each), `POST /api/media/generate` (calls `service.pipeline.generator.generate_angle`), `POST /api/media/review`, `POST /api/media/assign`, `GET /api/media/files/{asset_id}`, `GET /api/image-proxy`.

### `workflow/routers/marketplace.py` (353 lines)
Combines `mp_router` (`/marketplaces/*`) and `ws_accounts_router` (`/api/*`) onto `router`.
- **Helper:** `_to_upload_response`.
- **Automated Upload Routes (`/marketplaces/*`):** `GET /marketplaces`, `POST/GET /marketplaces/credentials`, `DELETE /marketplaces/credentials/{marketplace}`, `POST /marketplaces/upload`, `GET /marketplaces/uploads`, `GET /marketplaces/uploads/{upload_id}/status`.
- **Workspace Seller Account Routes (`/api/*`):** `GET/POST/DELETE /api/marketplace-accounts`.

---

## 9. `frontend/public/` — Catazo v2 Web Studio

The Catazo UI uses a layered vanilla JS architecture loaded sequentially by `index.html` (each layer wraps/extends global handlers such as `setView`, `renderWizard`, `runExport`, and `handleAction`).

### HTML Pages & Static Assets
- **`index.html` (60 lines)**: Main app shell with sidebar placeholder (`#app-sidebar`), topbar breadcrumbs, workspace switcher (`#workspace-switcher`), account menu (`#account-menu`), `#view` mount container, `#toast`, `#modal-root`, and ordered `<script>`/`<link>` tags.
- **`login.html` (176 lines)**: Standalone 2-step Email OTP sign-in page (`status`, `routeAfterSignIn`, `existingToken`, `sendOtp`). Posts to `/auth/otp/request` and `/auth/otp/verify`, supports resend & email change, checks `/api/account/workspaces`, and redirects to `/onboarding.html` or `/`.
- **`onboarding.html` (111 lines)**: First-time workspace setup page (`status`, `token`). Checks `GET /auth/me` and `GET /api/account/workspaces`, then creates the user's first workspace via `POST /api/account/workspaces/create`.
- **`handoff/index.html` (11 lines)**: Simple redirect shim forwarding to `/`.
- **CSS & Assets:** `theme.css` (704 lines), `product-workspace.css` (67 lines), `catalog-workspace-v7.css` (52 lines), `catalog-workspace-v8.css` (170 lines), `billing.css` (1 line minified), `assets/marketplaces/{amazon,flipkart,myntra,nykaa}.svg`, `vendor/xlsx.full.min.js` (SheetJS Excel I/O), and `vendor/jszip.min.js` (in-browser ZIP creation).

### JavaScript Modules
- **`sidebar.js` (71 lines)**: Single source of truth for sidebar markup.
  - `setAccess(access)`: Toggles Team/Activity links (`teamAdmin`) and Platform Admin links (`platformAdmin`).
  - `setActive(view)`: Highlights the active navigation button with `aria-current="page"`.
- **`app.js` (1607 lines)**: Core SPA runtime, auth, API client, wizard, team, templates, and export builder.
  - *DOM & Formatting:* `$`, `$$`, `esc`, `fmtBytes`, `fmtDate`, `marketInfo`, `marketLogo`, `toast`, `setPageHeading`, `statCard`, `teamMarketplaceLogo`.
  - *Auth & API:* `getStoredToken`, `api` (adds `Authorization` Bearer + `X-Workspace-Id`, parses `detail`/`error`, redirects `401` → `/login`), `bindSignOutButton` (`POST /auth/logout`), `setupAccountMenu`, `closeMenu`, `updateWorkspaceSwitcher`, `renderAccessDenied`.
  - *Role Helpers & Navigation:* `isTeamAdmin`, `canProcess`, `canManageTemplates`, `hasMarketAccess`, `roleName`, `marketNames`, `updateNavigationAccess`, `setView`, `refreshData`, `templatesFor`.
  - *Views & Modals:* `renderOverview`, `renderTemplates`, `renderHistory`, `renderTeam`, `openTeamModal`, `updateRoleHelp`, `renderActivity`, `deactivateTeammate`, `openTemplateModal`, `saveTemplateForm`, `editTemplate`, `deleteTemplate`, `applyPlatformAdminSearch`, `renderPlatformAdmin`.
  - *Mapping Wizard & Export:* `renderWizard`, `renderSourceStep`, `renderSourcePreview`, `renderDestinationStep`, `renderMappingStep`, `sourceColumnOptions`, `renderExportStep`, `detectHeaderRow`, `detectColumns`, `parseSourceFile`, `normalise`, `aliasMatch`, `guessSourceIndex`, `loadTemplateForMapping`, `prepareMappingStep`, `wireMappingControls`, `persistTemplateMapping`, `updateMappingCount`, `selectedTemplates`, `getUrls`, `rowSku`, `imageUrlsForRow`, `updateProgress`, `downloadBlob`, `uploadRunRecord`, `buildTargetWorkbook`, `extFromType`, `fetchImage`, `addImageAssets` (with concurrent `worker`), `buildReadme`, `runExport`, `removeSource`, `handleAction`.
- **`billing.js` (412 lines)**: Billing & Usage tabs, Report Archive downloads, and enhanced paginated Activity Log.
  - *Billing Views & Actions:* `renderBillingWorkspace`, `loadBillingWorkspace`, `renderBillingTab`, `renderBillingOverview`, `renderPlanChoices`, `field`, `renderCompanyBilling`, `renderInvoices`, `downloadInvoicePdf`, `renderReportArchive`, `downloadArchivedReport` (sends auth & `X-Workspace-Id` headers), `renderPlatformPlans`, `saveBillingProfile`, `requestPlan`, `requestAddon`, `saveAdminPlan`, `saveAdminAddon`.
  - *Activity Log v2:* `renderActivityEnhanced`, `loadActivityPage` (paginated search/date filtering via `/api/activity`).
- **`dashboard.js` (115 lines)**: Overview team access summary widget (`loadOverviewTeamAccess`, `renderUnifiedOverview`, `metric`).
- **`catalog-workflow.js` (469 lines)**: Adds structural template-validation mode vs conversion mode, overriding `setView`, `uploadRunRecord`, `api`, `runExport`, `renderWizard`, and `handleAction`.
  - *Helpers & Views:* `getCatalogStatus`, `catalogPill`, `uniqueMarkets`, `computeTemplateMatches`, `detectionPanel`, `renderCatalogHistory`, `showCatalogDetail`, `renderMarketplacesPage`, `renderReservedModule`, `validateReadyFile`.
- **`product-workspace.js` (566 lines)**: Product-first workflow managing normalized products, marketplace listings, and image review; overrides `buildTargetWorkbook`, `uploadRunRecord`, `runExport`, `setView`, and `handleAction`.
  - *Functions:* `setActiveNavigation`, `loadProducts`, `loadMedia`, `safeStatusClass`, `listingStatusLabel`, `productFilters`, `filteredProducts`, `renderManageProducts`, `wireProductFilters`, `renderMediaCard`, `renderImageReviewWizard`, `renderMediaStudio`, `openProductDetail`, `findColumn`, `importProductRows`, `refreshImageReview`, `reviewAssets`, `refreshProductList`, `generateView`, `renderWizard`, `loadApprovedMedia`.
- **`catalog-workspace-v7.js` (621 lines)**: Marketplace-ready catalog uploads, numbered workbook versions, seller account setup, and SKU media studio; overrides `renderWizard`, `setView`, and `handleAction`.
  - *Functions:* `nav`, `parseObject`, `catalogStatus`, `pill`, `catalogTemplateIds`, `refreshCatalogData`, `renderCatalogList`, `guessHeader`, `loadRows`, `inferMapping`, `rowsToProducts`, `importProductRows`, `resetUpload`, `renderCatalogUpload`, `saveCatalogUpload`, `openCatalogDetail`, `renderCatalogDetail`, `productModal`, `saveProductForm`, `bulkModal`, `saveBulk`, `loadAccounts`, `connectionGuide`, `marketplaceTabs`, `accountConnectionStatus`, `renderMarketplace`, `addAccountModal`, `saveAccount`, `searchMedia`, `chooseMediaSku`, `mediaCard`, `renderMediaStudio`, `uploadMedia`, `reviewMedia`, `generateMedia`, `startValidation`.
- **`catalog-workspace-v8.js` (880 lines)**: Latest UI layer providing Overview KPI/timeline charts, Manage Catalogs filtering (real + demo rows), Template Validation entry screen, Media Studio v2 (existing SKU pull vs inbox upload/assign), and workbook sync; overrides `renderWizard`, `runExport`, `setView`, and `handleAction`.
  - *Functions:* `v9nav`, `v9pill`, `catalogRuns`, `marketplacesInCatalogs`, `renderManageCatalogs`, `localDate`, `overviewRange`, `chartHtml`, `loadOverviewTeamAccessPanel`, `renderOverviewDashboard`, `activeTemplates`, `validationSetupHtml`, `setMediaMode`, `mediaAssetCard`, `mediaSearchResults`, `renderMediaStudio`, `renderAttachApprovedPanel`, `loadUnassignedMedia`, `loadSelectedSkuMedia`, `searchExistingSku`, `chooseExistingSku`, `searchAttachSku`, `chooseAttachSku`, `renderAssignModal`, `openAssignModal`, `pullListingImage`, `uploadMediaForm`, `generateThreeViews`, `reviewMediaAsset`, `bytesFromBase64`, `headerRowIndex`, `syncApprovedImagesToWorkbook`, `attachApprovedImages`, `promotePreparedWorkbook`.

---

## 10. `tests/` — Automated Test Suite

42 automated tests covering configuration, database DDL/security/roles/OTP/serializers, mail providers, AI image pipeline, mapping engine, and end-to-end FastAPI routers.

- **`tests/test_config.py` (129 lines)** — 5 tests:
  - `test_config_loads_values_automatically_from_env_file`, `test_resolved_database_url_builds_from_postgres_parts`, `test_config_masks_secrets_and_validates_required` (checks `resend_api_key`, `smtp_password`, `gemini_api_key` masking), `test_database_module_imports_using_config`, `test_api_module_imports_using_config` (verifies `"Catazo API"` title).
- **`tests/test_database.py` (925 lines)** — helper `_make_fake_db` + 13 tests:
  - `test_postgres_database_implements_interface_and_rejects_non_postgres`, `test_all_ten_orm_tables_compile_valid_postgresql_ddl`, `test_mapping_spec_json_roundtrip`, `test_bcrypt_password_hashing_and_fernet_credential_encryption`, `test_create_and_authenticate_user_with_mock_session`, `test_update_mapping_profile_creates_new_version_row`, `test_soft_delete_template_ownership_job_update_and_staged_batches`, `test_save_template_processed_file_credentials_batches_and_sku_images`, `test_orm_metadata_contains_all_22_tables_and_workspace_methods` (verifies all 23 ORM tables including `auth_otp_codes`), `test_postgres_auth_otp_lifecycle_cooldown_and_single_use`, `test_postgres_team_roles_soft_deactivate_reinvite_and_reviewer_scope`, `test_lookup_media_targets_returns_source_image_url`, `test_serializers_and_resolve_media_pull_target`.
- **`tests/test_image_pipeline.py` (344 lines)** — helpers (`_make_png_bytes`, `FakeImageGenerator`, `FakeImageHost`, `_FakeHTTPResponse`) + 10 tests:
  - `test_ai_generation_decoupled_from_transform_types`, `test_imgbb_host_requires_api_key`, `test_imgbb_host_uploads_pil_image`, `test_nano_banana_implements_image_generator_in_memory`, `test_pipeline_requires_explicit_angles_no_fallback_and_max_4`, `test_pipeline_two_stage_generate_then_publish_only_approved`, `test_sku_service_reads_from_processed_file_stages_and_updates_same_file`, `test_sku_service_supports_custom_variable_processed_file_mapping`, `test_marketplace_uploader_factory_and_schemas`, `test_local_disk_host_and_process_image`.
- **`tests/test_mail.py` (76 lines)** — 2 tests:
  - `test_resend_provider_implements_mail_provider_and_sends_otp_via_starttls`, `test_resend_provider_uses_ssl_on_port_465_and_handles_missing_key`.
- **`tests/test_mapping_engine.py` (259 lines)** — 7 tests:
  - `test_transform_types_are_simplified_to_direct_uuid_and_constant`, `test_detect_image_columns_avoids_false_positives`, `test_direct_mapping_rejects_multi_column_sum_or_concat`, `test_template_with_multiple_image_columns_requires_at_least_one_mapped`, `test_engine_generates_unique_uuid_skus_clones_multi_row_template_and_maps_one_to_one`, `test_engine_handles_nullable_int64_and_nat_dates_cleanly`, `test_suggester_prefers_image_column_containing_real_urls`.
- **`tests/test_routers.py` (1546 lines)** — `InMemoryDatabase` (full in-memory `DatabaseInterface` implementation including `resolve_media_pull_target`), test doubles (`_FakeGenerator`, `_FakeHost`, `_FakeResponse`, `_StubMockUploader`, `_FakeMailer(MailProvider)`), `_excel_bytes`, `router_client` fixture + 5 tests:
  - `test_full_router_flow_auth_matching_images_lineage_and_marketplace`, `test_router_error_handling_for_invalid_files_and_missing_mapping_profile`, `test_catazo_v2_workspace_and_catalog_end_to_end`, `test_media_pull_by_product_reuse_and_upload_limits`, `test_email_otp_authentication_flow_and_rate_limits`.
