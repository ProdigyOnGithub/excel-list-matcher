# Backend Role Alignment, Email OTP Auth & Audit Gap Fixes Changelog

**Date:** 2026-12-30  

This document details all changes implemented to:
1. Replace password-based browser sign-in with **backend Email OTP authentication** (`POST /auth/otp/request`, `POST /auth/otp/verify`) and SMTP email delivery.
2. Align backend workspace roles, permissions, team invite states, activity logs, product/run/template serializers, and media filters 100% with the contracts enforced by the Catazo v2 frontend.

---

## 1. Team Roles & Frontend Permission Rules Alignment

### Role Matrix (`workflow/schemas.py`, `workflow/database/postgres.py`)
Previously, `WORKSPACE_TEAM_ROLES` only allowed `("owner", "admin", "editor", "viewer")`, while the frontend UI ([app.js](frontend/public/app.js)) creates and checks `"admin"`, `"marketplace_manager"`, and `"reviewer"`. We aligned backend validation and enforcement directly to the frontend specification:

| Role | Backend Permissions Enforced | Marketplace Access |
| --- | --- | --- |
| **`owner` / `admin`** | Full workspace control: list/invite/update/remove teammates, view Activity Log, create/edit/delete templates, create/update catalog runs & versions, import products, archive/delete reports, manage Media Studio, manage seller accounts | **All marketplaces** automatically (`WORKSPACE_MARKETPLACE_KEYS` forced for `admin`) |
| **`marketplace_manager`** *(plus legacy `editor`)* | Manage templates, create/update catalog runs & versions, import products, archive/delete reports, upload/pull/generate/assign/review media, manage seller accounts. **Blocked (`403`)** from `/api/team` and `/api/activity` | **Assigned marketplaces only** (`marketplace_keys` required; empty list rejected with `400`, unpermitted marketplace rejected with `403`) |
| **`reviewer`** *(plus legacy `viewer` read-only)* | Read-only across templates, catalog runs, versions, products, and seller accounts. **Allowed ONLY** to approve/reject Media Studio assets (`POST /api/media/review`). **Blocked (`403`)** from template edits, run writes, product imports, image upload/generation/assignment, reports, and `/api/team` / `/api/activity` | **Assigned marketplaces only** (`review_media_assets` checks `prod.marketplace_primary` for linked products against member `marketplace_keys`) |

### Changed Symbols & Tightened Access Checks
- **`workflow/schemas.py`**:
  - Updated `WORKSPACE_TEAM_ROLES = ("owner", "admin", "marketplace_manager", "reviewer", "editor", "viewer")`.
  - Added `WORKSPACE_MANAGER_ROLES = ("owner", "admin", "marketplace_manager", "editor")` and `WORKSPACE_REVIEW_ROLES = ("owner", "admin", "marketplace_manager", "reviewer", "editor")`.
- **`workflow/database/postgres.py`**:
  - Tightened `_require_marketplace_access(member, marketplace)` so non-admin roles MUST explicitly have `marketplace` in `member.marketplace_keys` (an empty `marketplace_keys` list no longer grants bypass access).
  - Updated `list_workspace_team` and `list_workspace_activity` to enforce `_require_role(..., ("owner", "admin"))`.
  - Updated `save_workspace_template`, `update_workspace_template`, `delete_workspace_template`, `create_catalog_run`, `update_catalog_run`, `create_catalog_version`, `import_workspace_products`, `create_report_export`, `delete_report_export`, `create_media_asset`, `assign_media_assets`, `save_workspace_marketplace_account`, and `delete_workspace_marketplace_account` to enforce `WORKSPACE_MANAGER_ROLES` and `_require_marketplace_access`.
  - Updated `review_media_assets` to allow `WORKSPACE_REVIEW_ROLES` (including `"reviewer"`) while checking `_require_marketplace_access(member, prod.marketplace_primary)` on linked products.

---

## 2. Team Invitation Status, Soft Deactivation & Re-Invites

- **Status Alignment (`pending` & `suspended`)**:
  - `invite_workspace_member` now sets initial member status to **`pending`** (instead of `"invited"`) when the email has not yet signed up, matching `app.js` (*Invitation pending* / *Cancel invite*).
  - `_activate_pending_invites` checks `status.in_(("pending", "invited"))` so any existing or new unactivated invites seamlessly activate upon first sign-in.
- **Soft Deactivation & Cancellation (`remove_workspace_member`)**:
  - Removing an **unaccepted** member (`status in ("pending", "invited")`) deletes the row and logs `teammate_invite_cancelled`.
  - Removing an **active** member sets `status = "suspended"` (matching *Deactivated* in `app.js`) instead of hard-deleting, and logs `teammate_deactivated`.
- **Re-Invite Support**:
  - Calling `invite_workspace_member` for an email already in `("pending", "invited", "suspended")` reactivates/updates the existing membership row (`role`, `full_name`, `marketplace_keys`, `status`) rather than raising `409 Conflict` (only `"active"` members raise `409`).
- **Frontend Action Names**:
  - Updated logged actions to `teammate_invited`, `teammate_permissions_updated`, `teammate_deactivated`, and `teammate_invite_cancelled`.

---

## 3. Activity Log Pagination & Filtering (`GET /api/activity`)

Fixed compatibility between [billing.js](frontend/public/billing.js) (`renderActivityEnhanced`), [app.js](frontend/public/app.js), and the backend:
- **`workflow/database/interface.py` & `workflow/database/postgres.py` (`list_workspace_activity`)**:
  - Added parameters: `q` (matches action, actor email, or actor name), `date_from` (`from`), `date_to` (`to`), `page` (`>= 1`), and `page_size` (`1..100`).
  - Changed return format to:
    ```json
    {
      "activities": [...],
      "activity": [...],
      "events": [...],
      "total": 42,
      "page": 1,
      "pages": 2,
      "plan_name": "Freemium",
      "history_days": 30
    }
    ```
- **`workflow/routers/auth.py` (`GET /api/activity`)**:
  - Added FastAPI `Query` bindings for `q`, `from` (aliased to `date_from`), `to` (aliased to `date_to`), `page`, and `page_size`.

---

## 4. Template, Run, Version, Product & Media Serializer Alignment

### Missing Frontend Fields Added (`workflow/database/postgres.py`)
- **`_to_ws_template_dict`**: Added `marketplace_label`, `data_start_row`, `file_bytes`, and `active: True`.
- **`_to_run_dict` & `create_catalog_run` & `import_workspace_products`**:
  - Added `source_bytes` (saved from `len(source_file_bytes)` on creation) and `indexed_product_count` (persisted on `run_row.summary` during `import_workspace_products`, ensuring imported catalogs render accurate counts in `Manage Catalogs`).
- **`_to_version_dict`**: Added `file_bytes`.
- **`list_workspace_products`**:
  - Enriched each returned product dict with `product_id`, `listing_id`, `listing_status`, `template_category`, `marketplace_label`, `seller_account_label` (looked up from `marketplace_accounts`), `sku_list`, `sku_count`, `image_count`, `approved_image_count`, and `pending_image_count` (queried from `media_assets`).

### `/api/media?run_id=...` Support
- Updated `list_media_assets` (`workflow/database/interface.py`, `workflow/database/postgres.py`) and `GET /api/media` (`workflow/routers/image_generation.py`) to accept optional `run_id` and scope assets to products linked via `marketplace_listings.last_run_id == run_id`.

---

## 5. Backend Email OTP Authentication & SMTP Configuration

*(Implemented with passcode and reset-passcode scrapped per request.)*

- **`config.py` & `.env`**: Added `smtp_host`, `smtp_port`, `smtp_user`, `smtp_password`, `smtp_use_tls`, `smtp_from_email`, `smtp_from_name`, `otp_expire_minutes`, `otp_max_attempts`, and `otp_resend_cooldown_seconds`.
- **`workflow/database/orm_models.py` & `postgres.py`**:
  - Added `AuthOtpModel` (`auth_otp_codes` table) for HMAC-SHA256 hashed, single-use OTPs (`attempts`, `max_attempts`, `expires_at`, `consumed_at`).
  - Updated `UserModel.password_hash` to `nullable=True` (`ALTER TABLE users ALTER COLUMN password_hash DROP NOT NULL` in `init_schema()`).
  - Added `create_auth_otp`, `verify_and_consume_auth_otp` (persisting failed attempt counts even when returning `400`/`429`), and `get_or_create_email_user`.
- **`workflow/routers/dependencies.py` & `workflow/routers/auth.py`**:
  - Added `SmtpEmailSender` (`get_email_sender`) supporting `STARTTLS` and SSL (`465`) SMTP plus development terminal logging when `SMTP_HOST` is blank and `APP_ENV=development`.
  - Added `POST /auth/otp/request` (with automatic unissued-OTP cooldown cleanup if SMTP delivery fails) and `POST /auth/otp/verify` (issuing `catazo_token` `HttpOnly` cookie + JWT).
  - Wired `POST /api/team` invites to `SmtpEmailSender.send_invite()`, returning `email_sent` and `invite_url`.
- **`frontend/public/login.html`**: Updated to two-step email OTP verification (`/auth/otp/request` -> `/auth/otp/verify` with resend and email change controls).

---

## 6. Test Coverage & Verification

- **`tests/test_database.py`**:
  - Added `test_postgres_auth_otp_lifecycle_cooldown_and_single_use` and `test_postgres_team_roles_soft_deactivate_reinvite_and_reviewer_scope` verifying all frontend role rules, marketplace scope isolation (`403`), `"pending"`/`"suspended"` status transitions, soft-deactivation, and re-inviting.
- **`tests/test_routers.py`**:
  - Updated `InMemoryDatabase` to match updated `DatabaseInterface` signatures (`marketplace_manager`, `"pending"`/`"suspended"`, enhanced `/api/activity`, `run_id` media filtering, OTP methods).
  - Updated `test_catazo_v2_workspace_and_catalog_end_to_end` and added `test_email_otp_authentication_flow_and_rate_limits`.
- **Verification Results**:
  - `python -m compileall -q api.py config.py workflow tests` — passed (exit `0`).
  - `python -m pytest -v tests` — **37 passed, 0 failed** in `9.19s`.
  - Live PostgreSQL `PostgresDatabase().init_schema()` + `health_check()` — verified.
