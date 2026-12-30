# Catazo v2 Integration & Backend Consolidation Changelog

**Commit reference:** [`36edca2`](https://github.com/ProdigyOnGithub/excel-list-matcher/commit/36edca2cf4ee5fb93517a672bde7946492b7f130)  
**Date:** 2026-12-30  

This document details all architectural, database, API router, frontend integration, and test changes made to eliminate standalone Hatchable/workspace boilerplate, upgrade the PostgreSQL schema, and wire the Catazo v2 web application end-to-end against our FastAPI + PostgreSQL backend.

---

## 1. High-Level Architectural Summary

Previously, workspace features lived in separate transitional modules (`workflow/workspace_service.py`, `workflow/routers/workspace.py`, `workflow/database/workspace_models.py`) and the `frontend/` directory included serverless Hatchable adapters (`api/`, `lib/`, `migrations/`, `hatchable.toml`, OTP/passkey `window.hatchable.auth`).

We refactored the entire stack to achieve clean modular separation inside existing core modules:
1. **Removed** all standalone `workspace*` modules and Hatchable scaffolding.
2. **Consolidated ORM models** directly onto SQLAlchemy `Base` in `workflow/database/orm_models.py`.
3. **Extended `DatabaseInterface` and `PostgresDatabase`** (`workflow/database/interface.py`, `workflow/database/postgres.py`) with multi-workspace, team access control, template library, catalog runs/versions, product catalog, report archive, Media Studio, and encrypted marketplace seller account persistence.
4. **Distributed `/api/*` endpoints across the 4 domain routers** (`auth.py`, `matching.py`, `image_generation.py`, `marketplace.py`) instead of maintaining a separate workspace router.
5. **Replaced Hatchable auth in `frontend/public/`** (`login.html`, `onboarding.html`, `app.js`, `billing.js`) with native FastAPI JWT + `HttpOnly` cookie auth (`catazo_token`) while keeping the visual UI/CSS design untouched.

---

## 2. Files Deleted

| Deleted Path | Reason / Replacement |
| --- | --- |
| `workflow/workspace_service.py` | Business logic moved into `PostgresDatabase` (`workflow/database/postgres.py`) and `workflow/image_pipeline/pipeline.py` |
| `workflow/routers/workspace.py` | Endpoints distributed across `workflow/routers/auth.py`, `matching.py`, `image_generation.py`, and `marketplace.py` |
| `workflow/database/workspace_models.py` | 12 ORM tables consolidated into `workflow/database/orm_models.py` |
| `tests/test_workspace_api.py` | Replaced by consolidated tests in `tests/test_database.py` and `tests/test_routers.py` |
| `frontend/api/`, `frontend/lib/`, `frontend/migrations/`, `frontend/hatchable.toml`, `frontend/README.md` | Removed Hatchable serverless backend/auth scaffolding; replaced directly by FastAPI + PostgreSQL |

---

## 3. Domain Schemas & Image Security Helpers

### `workflow/schemas.py`
- **`WorkspaceError(status_code: int, message: str)`**: Domain exception carrying an HTTP status code for consistent error reporting across DB/service boundaries.
- **`WORKSPACE_MARKETPLACE_KEYS`**: `("myntra", "amazon", "flipkart", "ajio", "nykaa", "custom")`.
- **`WORKSPACE_TEAM_ROLES`**: `("owner", "admin", "editor", "viewer")`.
- **`ALLOWED_CATALOG_STATUSES`**: `("queued", "validating", "media_pending", "ready", "published", "blocked", "archived")`.

### `workflow/image_pipeline/pipeline.py`
- **`is_blocked_external_url(raw_url: str) -> bool`**: SSRF safeguard allowing only `http`/`https` schemes and blocking `localhost`, `.local`, `.internal`, and private/non-global IP addresses (including DNS resolution checks via `socket.getaddrinfo` + `ipaddress`).
- **`download_public_https_image(raw_url: str, max_bytes: int = 8 * 1024 * 1024)`**: Validates both initial and post-redirect URLs, enforces an 8 MB ceiling and `image/*` content-type validation, and returns `(bytes, content_type, extension)` for `/api/media/pull` and `/api/image-proxy`.

---

## 4. Database Schema & Persistence Updates

### `workflow/database/orm_models.py` & `workflow/database/__init__.py`
Added `PG_JSONB = JSON().with_variant(JSONB(), "postgresql")` and 12 new ORM models registered on `Base` (bringing total managed tables to **22**):

| Table Name | ORM Class | Key Fields & Constraints |
| --- | --- | --- |
| `workspaces` | `WorkspaceModel` | `id` (UUID str PK), `workspace_key` (unique indexed), `name`, `owner_email`, timestamps |
| `workspace_members` | `WorkspaceMemberModel` | `id` (UUID str PK), `workspace_id` (FK), `user_id` (nullable FK `users.id`), `email`, `full_name`, `role`, `marketplace_keys` (`PG_JSONB`), `status`, `invited_by`; `UniqueConstraint("workspace_id", "email", name="workspace_members_workspace_email_uq")` |
| `workspace_activity` | `WorkspaceActivityModel` | `id` (UUID str PK), `workspace_id` (FK), `actor_user_id`, `actor_email`, `actor_name`, `action`, `target_type`, `target_id`, `details` (`PG_JSONB`), `created_at` |
| `marketplace_templates` | `MarketplaceTemplateModel` | `id` (UUID str PK), `workspace_id` (FK), `name`, `marketplace`, `category`, `sheet_name`, `header_row`, `file_name`, `file_size`, `file_data` (`LargeBinary`), `file_path`, `config` (`PG_JSONB`) |
| `catalog_runs` | `CatalogRunModel` | `id` (UUID str PK), `workspace_id` (FK), `title`, `marketplace`, `template_id` (FK `SET NULL`), `source_file_name`, `source_row_count`, `mapped_count`, `status`, `summary` (`PG_JSONB`), `state` (`PG_JSONB`), `created_by` |
| `catalog_versions` | `CatalogVersionModel` | `id` (UUID str PK), `workspace_id` (FK), `run_id` (FK `SET NULL`), `version_number`, `marketplace`, `template_id` (FK `SET NULL`), `file_name`, `file_size`, `file_data` (`LargeBinary`), `file_path`, `summary` (`PG_JSONB`), `created_by` |
| `products` | `ProductModel` | `id` (UUID str PK), `workspace_id` (FK), `sku`, `style_group_id`, `title`, `brand`, `category`, `marketplace_primary`, `primary_image_url`, `status`, `attributes` (`PG_JSONB`); `UniqueConstraint("workspace_id", "sku", name="products_workspace_sku_uq")` |
| `product_variants` | `ProductVariantModel` | `id` (UUID str PK), `workspace_id` (FK), `product_id` (FK `CASCADE`), `variant_sku`, `size`, `color`, `mrp` (`Numeric(12,2)`), `selling_price` (`Numeric(12,2)`), `stock_qty`, `barcode`; `UniqueConstraint("workspace_id", "variant_sku")` |
| `marketplace_listings` | `MarketplaceListingModel` | `id` (UUID str PK), `workspace_id` (FK), `product_id` (FK `CASCADE`), `marketplace`, `listing_id`, `status`, `validation_errors` (`PG_JSONB`), `last_run_id` (FK `SET NULL`); `UniqueConstraint("workspace_id", "product_id", "marketplace")` |
| `media_assets` | `MediaAssetModel` | `id` (UUID str PK), `workspace_id` (FK), `product_id` (FK `CASCADE`, nullable), `sku`, `role`, `source`, `source_url`, `file_path`, `mime_type`, `bytes_size`, `status`, `image_data` (`LargeBinary`) |
| `marketplace_accounts` | `MarketplaceAccountModel` | `id` (UUID str PK), `workspace_id` (FK), `marketplace`, `account_name`, `seller_id`, `encrypted_credentials` (Fernet), `metadata` (`PG_JSONB`), `status` |
| `report_exports` | `ReportExportModel` | `id` (UUID str PK), `workspace_id` (FK), `run_id` (FK `SET NULL`), `kind`, `marketplace`, `title`, `file_name`, `mime_type`, `file_size`, `file_data` (`LargeBinary`), `file_path`, `metadata` (`PG_JSONB`), `created_by` |

### `workflow/database/interface.py` & `workflow/database/postgres.py`
- **`init_schema()` multi-workspace migration**: Executes `DROP INDEX IF EXISTS workspace_members_user_id_uq` and `CREATE UNIQUE INDEX IF NOT EXISTS workspace_members_workspace_user_uq ON workspace_members (workspace_id, user_id) WHERE user_id IS NOT NULL` on PostgreSQL so one user can belong to or create multiple workspaces.
- **Workspace & Team Operations**: `list_user_workspaces` (auto-activates pending `invited` rows matching user's email and logs `teammate_joined`), `create_workspace`, `get_workspace_context`, `list_workspace_team`, `invite_workspace_member`, `update_workspace_member`, `remove_workspace_member`, `list_workspace_activity`, `record_workspace_activity`. Enforces role hierarchy (`owner`/`admin`/`editor`/`viewer`) and marketplace-key permissions.
- **Workspace Catalog & Reports**: `list_workspace_templates`, `save_workspace_template`, `get_workspace_template_file`, `update_workspace_template`, `delete_workspace_template`, `list_catalog_runs` (with date-range `summary=1` aggregation), `create_catalog_run`, `get_catalog_run`, `update_catalog_run`, `list_catalog_versions`, `create_catalog_version`, `get_latest_catalog_version_file`, `list_workspace_products`, `import_workspace_products` (upserting products, variants, and marketplace listings), `list_report_exports`, `create_report_export`, `get_report_export`, `delete_report_export`. Binary assets are stored in PostgreSQL and mirrored under `config.upload_dir` / `config.output_dir`.
- **Workspace Media Studio & Seller Accounts**: `get_media_summary`, `list_media_assets`, `lookup_media_targets`, `create_media_asset`, `get_media_asset`, `review_media_assets`, `assign_media_assets`, `list_workspace_marketplace_accounts`, `save_workspace_marketplace_account` (Fernet-encrypted credentials), `delete_workspace_marketplace_account`.

---

## 5. API Routers & `api.py` Changes

### Shared Dependencies & Entrypoint
- **`workflow/routers/dependencies.py`**:
  - Removed `get_workspace_service`.
  - Added `get_optional_workspace_id` reading the `X-Workspace-Id` request header.
  - Added `raise_workspace_http_error(exc: WorkspaceError)` converting domain errors into FastAPI `HTTPException`.
- **`workflow/routers/__init__.py`**: Removed `workspace_router` and `get_workspace_service`; exported `get_optional_workspace_id` and `raise_workspace_http_error`.
- **`api.py`**:
  - Removed `workspace_router` registration and `get_workspace_service().init_schema()` call in lifespan.
  - Registered `@application.exception_handler(WorkspaceError)` returning JSON `{ "detail": ..., "error": ... }`.
  - Added explicit static page routes for `/login`, `/login.html`, `/onboarding.html`, `/handoff`, and `/`.

### Consolidated Router Endpoints

| Router File | Prefix / Routes Added | Purpose |
| --- | --- | --- |
| `workflow/routers/auth.py` | `GET /api/account/workspaces`, `POST /api/account/workspaces/create`, `GET /api/account/me`, `POST /api/account/bootstrap` | Multi-workspace listing, onboarding workspace creation, active workspace/member context, and hydration bootstrap |
| `workflow/routers/auth.py` | `GET/POST/PATCH/DELETE /api/team`, `GET/POST /api/activity` | Team invitations, role/marketplace permissions, member removal, and workspace audit log |
| `workflow/routers/auth.py` | `GET /api/platform/admin/me`, `GET /api/billing`, `GET /api/invoices` | Safe non-commercial Freemium compatibility endpoints backed by real workspace counts |
| `workflow/routers/matching.py` | `GET/POST /api/templates`, `GET/PUT/DELETE /api/templates/{template_id}` | Workspace template library upload (with header/sheet detection via `TemplateParser`), binary download, mapping config save, and deletion |
| `workflow/routers/matching.py` | `GET/POST /api/runs`, `GET/PUT /api/runs/{run_id}` | Catalog run lifecycle + `summary=1` KPI/marketplace/timeline analytics |
| `workflow/routers/matching.py` | `GET/POST /api/catalog-versions` | Numbered workbook versions & `download=1` base64 payload for in-browser XLSX editing |
| `workflow/routers/matching.py` | `GET /api/products`, `POST /api/products/import` | Normalized product, variant, and marketplace listing indexing & batch import |
| `workflow/routers/matching.py` | `GET/POST /api/reports`, `GET/DELETE /api/reports/{report_id}`, `GET /api/reports/{report_id}/download` | Export ZIP / workbook report archiving and download |
| `workflow/routers/image_generation.py` | `GET /api/media`, `GET /api/media/lookup`, `POST /api/media/pull`, `POST /api/media/upload`, `POST /api/media/generate`, `POST /api/media/review`, `POST /api/media/assign`, `GET /api/media/files/{asset_id}`, `GET /api/image-proxy` | Media Studio asset management, SKU lookup, SSRF-safe URL pull & proxy, AI multi-angle draft generation (`ImageGenerator.generate_angle`), approval workflow, and binary serving |
| `workflow/routers/marketplace.py` | `GET/POST/DELETE /api/marketplace-accounts` | Workspace seller account setup management (`marketplace_key`, `account_name`, `seller_identifier`, encrypted credentials) |

*(All original `/auth/*`, `/templates*`, `/raw-files*`, `/mappings*`, `/processed-files*`, `/images/*`, and `/marketplaces/*` routes remain intact.)*

---

## 6. Frontend v2 Integration (`frontend/public/`)

Visual layout, theme tokens (`theme.css`, `billing.css`, `index.html`), and component markup were preserved; only authentication and API integration wiring were updated:

- **New Catazo v2 static modules incorporated:** `frontend/public/onboarding.html`, `frontend/public/sidebar.js`, `frontend/public/billing.js`, `frontend/public/billing.css`, along with updated `index.html`, `theme.css`, `catalog-workflow.js`, and `catalog-workspace-v8.js`.
- **`frontend/public/login.html`**: Replaced Hatchable OTP + WebAuthn passkey script with standard email/password Sign In & Create Account form posting to `/auth/login` and `/auth/register`, persisting `catazo_token` in `localStorage` (alongside the server's `HttpOnly` cookie), and routing via `/api/account/workspaces` -> `/onboarding.html` (if empty) or `/`.
- **`frontend/public/onboarding.html`**: Replaced `window.hatchable.auth.getSession()` with `GET /auth/me`, wired Bearer/`same-origin` credentials cleanly, and preserved workspace creation via `POST /api/account/workspaces/create`.
- **`frontend/public/app.js`**:
  - Added `getStoredToken()` Bearer fallback + `401` auto-redirect to `/login` inside `api()`.
  - Updated error extraction to check `body?.detail || body?.error || body?.message` across `api()`, `loadTemplateForMapping()`, and `fetchImage()`.
  - Replaced `window.hatchable.auth.signOut()` in `bindSignOutButton()` with `POST /auth/logout` + clearing `catazo_token` and `catazo_workspace_id`.
  - Replaced `window.hatchable.auth.getSession()` in `init()` with `GET /auth/me`.
- **`frontend/public/billing.js`**: Updated `downloadArchivedReport(id)` so `fetch(result.url)` sends `credentials: "same-origin"`, `Authorization` (if stored), and `X-Workspace-Id`.

---

## 7. Testing & Verification

### Test Suite Updates
- **`tests/test_database.py`**: Added `test_orm_metadata_contains_all_22_tables_and_workspace_methods` validating PostgreSQL DDL metadata for all 22 ORM tables and workspace creation transactions; updated `test_all_ten_orm_tables_compile_valid_postgresql_ddl` to verify core table DDL within the expanded metadata.
- **`tests/test_routers.py`**:
  - Implemented all new `DatabaseInterface` workspace, catalog, Media Studio, report archive, and seller-account methods on `InMemoryDatabase`.
  - Added `test_catazo_v2_workspace_and_catalog_end_to_end` exercising `/login`, `/onboarding.html`, `/auth/register`, workspace onboarding, team invites, activity logs, template upload/download, catalog run creation, product import, `summary=1` analytics, `catalog-versions?download=1`, report ZIP archive/download, Media Studio upload/AI generation/review/file serving, billing overview, platform admin check, and marketplace seller account CRUD.

### Commands Verified
- `python -m compileall -q api.py config.py workflow tests` — passed cleanly.
- `node --check` on every `frontend/public/*.js` file — `"All JS files OK"` (exit code `0`).
- `PostgresDatabase().init_schema()` + `health_check()` against live PostgreSQL (`localhost:5432/excel_matcher`) — returned `LIVE_POSTGRES_OK: True`.
- `python -m pytest -v tests` — **34 passed, 0 failed** in `7.71s`.

---

## 8. Deferred Items for Future Consultation

1. **Full Commercial Billing, Payments & GST Invoicing:** Plan upgrades (`PUT/POST /api/billing`), payment gateway integration (Razorpay/Stripe), paid add-on requests, and downloadable GST invoices (`/api/invoices/{id}`).
2. **Platform Super-Admin Console:** Multi-tenant admin overview, customer entitlement controls, and plan pricing management (`/api/platform/admin/overview`, `/api/platform/admin/users/*`, `/api/platform/admin/plans`).
