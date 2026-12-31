# Excel-Matcher (Catazo) — Prioritized Features Required for Full Functioning

This document lists every missing feature, broken contract, stubbed integration, security gap, UX/branding cleanup, live test item, and production requirement for Catazo — ordered strictly from **P0 (Critical Blockers & Beta Cleanup)** to **P4 (Production Scale & Operations)**. It combines our direct source audit (commit `89b6f45`) with the Catazo beta-readiness & workstream audit points.

> [!NOTE]
> Live values inside `.env` are intentionally excluded from this document. Configuration items reference variable names from [.env.example](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/.env.example) and [config.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/config.py).

> [!IMPORTANT]
> **Scope decision — Offline invoicing dropped:** Temporary/offline invoicing and manual payment workarounds are **explicitly dropped**. Billing remains brochure-led / Freemium-only during controlled beta until automated billing and payment collection are built directly (see **P3**).

---

## Codebase Verification Notes (Audit vs. Current Repo)

Several points from the beta-readiness audit were verified directly against the current repository, with minor differences worth noting before handing tasks to a developer:

- **Confirmed still present:**
  - `"Email Fashion"` workspace string in team invite modal ([app.js](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/app.js#L472))
  - `"MERCHLAYER CATALOG EXPORT"` & `"Catazo prototype"` copy in export README ([app.js](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/app.js#L1073-L1089))
  - Upload limit inconsistency across UI & backend: `25 MB` ([app.js](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/app.js#L626), [#L768](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/app.js#L768), [catalog-workflow.js](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/catalog-workflow.js#L179)), `12 MB` ([catalog-workspace-v7.js](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/catalog-workspace-v7.js#L165)), and `20 MB` on `/api/templates` ([matching.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/routers/matching.py#L648)) with no explicit cap on `/api/runs`, `/api/catalog-versions`, or `/api/reports`
  - **Manage Products** missing from the shared sidebar ([sidebar.js](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/sidebar.js#L13-L29))
  - **Meesho** listed in frontend `MARKETS` ([app.js](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/app.js#L8)) but missing from backend `WORKSPACE_MARKETPLACE_KEYS` ([schemas.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/schemas.py#L439))
- **Current repo differences to keep in mind:**
  - **Authentication:** Current FastAPI backend is **passwordless Email OTP only** (no WebAuthn/passkey endpoints implemented yet; passcode/reset-passcode was previously dropped). If passkeys are desired later, treat them as a **P2** enhancement.
  - **Seller account status string:** Backend currently persists `"pending_authorization"` (not `"setup_required"`), and the UI expects `connection_status` (see **P0 #5**).
  - **Gemini model default:** [config.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/config.py#L48) defaults to `gemini-nano-banana-2.1`, while `gemini-2.5-flash-image` is available under alias `"nano-banana"` ([nano_banana.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/image_pipeline/nano_banana.py#L34)). Confirm which model produces the best results on real product photos.

---

## Priority Overview

| Priority | Tier | Items | Goal |
| :--- | :--- | :---: | :--- |
| **P0** | Critical Blockers, Beta UX & Cleanup | 9 | Fix broken runtime flows, align branding/upload limits/navigation, clarify passwordless recovery, and enable public image URLs |
| **P1** | Security, Access Control & Live Beta Testing | 7 | Close RBAC/SSRF/redirect/cookie/upload gaps, review row-access policies, and run full real-inbox end-to-end customer tests |
| **P2** | Core Product Engine & Marketplace Integrations | 7 | Complete AI image QA, add real marketplace OAuth/API connectors (one channel at a time), and unify backend APIs |
| **P3** | Automated Billing & Platform Admin (Paid Launch) | 3 | Build DB-backed automated billing, quotas/plans, Platform Admin controls, and payment/GST invoicing (no offline billing workaround) |
| **P4** | Infrastructure, Reliability & DevOps | 5 | Add Alembic migrations, object storage, background workers, observability, Docker/CI/CD, and automated E2E tests |

---

## P0 — Critical Blockers, Beta UX & Cleanup (Do First)

These directly break core workflows, cause silent UI/backend mismatches, or create confusing/inconsistent customer-facing behavior before beta.

- [ ] **1. Enable Live Email OTP Delivery (Resend SMTP)**
  - **Why:** In non-development environments, `ResendMailProvider.send_email()` raises `RuntimeError` when `RESEND_API_KEY` is blank ([resend_provider.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/mail/resend_provider.py#L105-L115)). OTP codes only print to the terminal when `APP_ENV=development`.
  - **Required work:**
    - Configure `RESEND_API_KEY` and a verified sender domain in `RESEND_FROM_EMAIL` (Resend's sandbox `onboarding@resend.dev` only delivers to your own Resend account email).
    - Verify both OTP sign-in (`POST /auth/otp/request`) and teammate invite emails (`POST /api/team` → `mailer.send_invite()`).

- [ ] **2. Fix Eager AI Generator Initialization, Connect Google AI Billing & Verify Image Model**
  - **Why:** `get_image_service()` ([dependencies.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/routers/dependencies.py#L85-L98)) instantiates `NanoBananaAngleGenerator()` immediately on dependency resolution. If `GEMINI_API_KEY` is unset, even read-only inspection (`GET /images/sku/{sku_id}` in [image_generation.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/routers/image_generation.py#L64-L98)) fails with HTTP `500`. In addition, Gemini image generation requires a billed API plan.
  - **Required work:**
    - Lazily construct `NanoBananaAngleGenerator` only when an AI generation endpoint (`/images/generate` or `/api/media/generate`) is called, returning HTTP `503` when unconfigured.
    - Connect billed `GEMINI_API_KEY`, benchmark `gemini-nano-banana-2.1` vs `gemini-2.5-flash-image` (`nano-banana` alias) on real product photographs, tune prompts, and confirm error handling and quality.
    - Verify approved images land in the exact target marketplace template columns on export.

- [ ] **3. Fix `POST /api/media/pull` Request & Response Contract Mismatch**
  - **Why:** Media Studio calls `POST /api/media/pull` with `{ product_id, variant_id, marketplace_key }` and no `url` ([catalog-workspace-v8.js](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/catalog-workspace-v8.js#L457-L465)), and checks `result.reused`. The backend rejects requests without `url` with HTTP `400 "Image URL is required."` ([image_generation.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/routers/image_generation.py#L371-L401)).
  - **Required work:**
    - Look up the SKU's `primary_image_url` (or `attributes.image_urls[0]`) from `products` when `url` is omitted.
    - Reuse existing pulled assets for `(product_id, source_url)` and return `reused: true`.

- [ ] **4. Add `asset_name` and `marketplace_key` Support to Media Studio**
  - **Why:** Image Inbox upload sends `asset_name` and `marketplace_key` ([catalog-workspace-v8.js](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/catalog-workspace-v8.js#L467-L484)), inline review sends `asset_names: { [id]: name }` ([catalog-workspace-v8.js](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/catalog-workspace-v8.js#L502-L507)), and attachment checks `asset.marketplace_key` ([catalog-workspace-v8.js](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/catalog-workspace-v8.js#L449)). `MediaAssetModel` ([orm_models.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/database/orm_models.py#L519-L547)) and `image_generation.py` lack and ignore these fields.
  - **Required work:**
    - Add `asset_name` and `marketplace_key` columns to `media_assets` and expose them in `_to_media_dict()`.
    - Persist them in `POST /api/media/upload`, update names in `POST /api/media/review`, and enforce marketplace scoping on unassigned inbox assets.

- [ ] **5. Fix Frontend/Backend Serializer Field Mismatches**
  - **Why:** Several screens read differently named fields than the backend returns:
    - **Seller Accounts:** UI reads `account.connection_status` ([catalog-workspace-v7.js](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/catalog-workspace-v7.js#L328-L332)), while `_to_ws_account_dict()` returns `status` ([postgres.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/database/postgres.py#L1651-L1666)). Connected accounts always display `"Not connected"`.
    - **Report Archive:** UI reads `r.file_bytes` and `r.catalog_name` ([billing.js](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/billing.js#L173)), while `_to_report_dict()` returns `file_size` and `title` ([postgres.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/database/postgres.py#L1629-L1649)).
    - **Billing Overview / Plans:** UI reads `plan.monthly_price_paise`, `plan.description`, and `data.primary_admin` ([billing.js](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/billing.js#L90-L109)), while `get_workspace_billing()` returns `price_paise` and omits `description` and `primary_admin` ([auth.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/routers/auth.py#L485-L528)).
  - **Required work:** Align serializer payloads and UI readers, and add regression assertions in `tests/test_routers.py`.

- [ ] **6. Public CDN / External Image Hosting for Approved Media Studio Assets**
  - **Why:** `syncApprovedImagesToWorkbook()` writes relative, authenticated `/api/media/files/{id}` URLs into exported Excel workbooks ([catalog-workspace-v8.js](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/catalog-workspace-v8.js#L583-L588)), which marketplaces cannot fetch. `LocalDiskImageHost` also returns local disk paths when `IMGBB_API_KEY` is blank ([dependencies.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/routers/dependencies.py#L88-L92)).
  - **Required work:**
    - Configure a real public `ImageHost` (ImgBB for quick testing via `IMGBB_API_KEY`, or permanent public CDN/object storage such as Cloudflare R2, S3 + CloudFront, or GCS for production).
    - Persist `public_url` on `media_assets` upon approval and write `public_url` into exported workbooks.
    - Ensure private preview `<img>` requests work cleanly with both cookie and Bearer-token sessions.

- [ ] **7. Clean Up Old Branding, Prototype Copy & Honest Billing Messaging**
  - **Why:** Legacy prototype strings remain in customer-facing flows:
    - Team invite modal still references `"Email Fashion workspace"` ([app.js](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/app.js#L472)).
    - Export README still prints `"MERCHLAYER CATALOG EXPORT"` and calls Catazo a `"Catazo prototype"` ([app.js](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/app.js#L1073-L1089)).
    - Upload error string calls Catazo `"This prototype"` ([app.js](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/app.js#L768)).
    - Paid plans (`Starter`, `Growth`, `Business`) have unset prices and unset numeric quotas (conversion credits, AI image credits, marketplace limits, team seats, storage).
  - **Required work:**
    - Replace `"Email Fashion"` with the dynamic active workspace name (`state.workspace?.name`).
    - Rebrand export README to **Catazo** and remove all `"prototype"` / `"MERCHLAYER"` references.
    - Keep paid plans clearly labeled as **beta / not yet purchasable** (no misleading live-billing copy) until automated billing in **P3** launches, and define sensible beta soft-limits if needed.

- [ ] **8. Align File Upload Size Limits Across Frontend & Backend**
  - **Why:** Upload limits and messages disagree everywhere: `25 MB` ([app.js](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/app.js#L626), [#L768](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/app.js#L768), [catalog-workflow.js](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/catalog-workflow.js#L179)), `12 MB` ([catalog-workspace-v7.js](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/catalog-workspace-v7.js#L165)), and `20 MB` on `/api/templates` ([matching.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/routers/matching.py#L648)). Other upload endpoints have no explicit cap.
  - **Required work:** Pick a single canonical upload limit (e.g., `25 MB` or `12 MB` exposed via `Config` / API), enforce it identically on **all** backend spreadsheet endpoints (`/templates`, `/api/templates`, `/api/runs`, `/api/catalog-versions`, `/api/reports`, `/mappings/suggest`, `/process`), and update every UI hint and error message to match.

- [ ] **9. Promote Manage Products in Navigation & Improve Passwordless Sign-In Copy**
  - **Why:**
    - **Manage Products** exists in code (`product-workspace.js`) but is missing from the sidebar ([sidebar.js](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/sidebar.js#L13-L29)), which only lists `Manage Catalogs`. Customers can currently reach it mainly via Overview.
    - Catazo uses passwordless Email OTP (no conventional password to reset), so a **Forgot Password** page would be redundant — instead, customers need clear recovery guidance on [login.html](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/login.html).
  - **Required work:**
    - Add **Manage Products** as a first-class top-level item in `sidebar.js` (and ensure active-state highlighting & role access work correctly).
    - Improve `/login` UX copy: explain clearly that sign-in/recovery works via verified email + 6-digit OTP (no password needed), keep the resend-code control visible (ideally showing a countdown timer matching `OTP_RESEND_COOLDOWN_SECONDS`), and add a support/recovery link for customers who lose access to their email inbox.

---

## P1 — Security, Access Control & Live Beta Testing (Before Inviting Beta Users)

- [ ] **10. Enforce Marketplace-Scoped Authorization & Review Row-Access Policy**
  - **Why:** Mutation endpoints call `_require_marketplace_access(member, mp)`, but workspace read methods return **all** marketplaces in the workspace regardless of `member.marketplace_keys`:
    - `list_workspace_templates()` ([postgres.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/database/postgres.py#L2189))
    - `list_catalog_runs()` & `get_catalog_run()` ([postgres.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/database/postgres.py#L2390), [#L2505](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/database/postgres.py#L2505))
    - `list_workspace_products()` ([postgres.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/database/postgres.py#L2669))
    - `list_workspace_marketplace_accounts()` ([postgres.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/database/postgres.py#L3527))
  - **Also flagged in beta audit:** Review the **`workspace_members` row-access policy** (both DB-level RLS if deployed behind Postgres RLS/managed hosts and application-level membership isolation so non-admin users cannot enumerate or alter other workspaces' member rows).
  - **Required work:** Filter all reads by `member.marketplace_keys` for non-`owner`/`admin` roles, return `403` on out-of-scope single-record lookups, and audit `workspace_members` access rules across every query path.

- [ ] **11. Tighten Post-Login & Onboarding Redirect Validation**
  - **Why:** [login.html](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/login.html#L65) and [onboarding.html](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/onboarding.html#L56) only check `!next.startsWith("/") || next.startsWith("//")`. That can still be bypassed with backslash tricks (e.g., `/\evil.com`), control characters, or redirect loops.
  - **Required work:** Parse `next` with `new URL(next, location.origin)`, enforce `parsed.origin === location.origin` and reject backslashes/control chars/auth-loop paths (`/login`, `/onboarding.html`), falling back to `"/"`.

- [ ] **12. Close SSRF Gaps in Image Pipeline URL Fetching**
  - **Why:** `ImageGenerationPipeline.fetch_source_image()` ([pipeline.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/image_pipeline/pipeline.py#L142-L165)) and `NanoBananaAngleGenerator._load_image()` ([nano_banana.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/image_pipeline/nano_banana.py#L101-L108)) call `urllib.request.urlopen()` directly without SSRF checks. `is_blocked_external_url()` also returns `False` on `socket.gaierror` ([pipeline.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/image_pipeline/pipeline.py#L41-L42)) and does not guard against DNS rebinding.
  - **Required work:** Route all remote URL downloads through `download_public_https_image()`, fail closed on DNS errors, and enforce consistent redirect and 8 MB caps.

- [ ] **13. Harden Cookies, Download Headers & File Upload Validation**
  - **Why:**
    - `_set_auth_cookie()` ([auth.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/routers/auth.py#L48-L56)) omits `secure=True` in production HTTPS environments.
    - `download_ws_template()` ([matching.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/routers/matching.py#L722)) and `download_ws_report()` ([matching.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/routers/matching.py#L1066)) do not sanitize filenames inside `Content-Disposition`.
    - File uploads need allowlisted extensions + MIME/magic-byte validation (`.xlsx`, `.xlsm`, `.xls`, `.csv`, `.zip`, JPG/PNG/WebP).
  - **Required work:** Set `secure=(config.app_env.lower() == "production")`, sanitize `Content-Disposition` filenames (RFC 5987 / strip quotes, CR/LF, path chars), and apply centralized validation helpers.

- [ ] **14. Replace OTP Cleanup Workaround & Add API Rate Limiting**
  - **Why:** `_clear_unissued_otp()` ([auth.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/routers/auth.py#L95-L103)) calls `verify_and_consume_auth_otp(..., verify_fn=lambda a, b: a == code)` when mail delivery fails. There is also no per-IP or global rate limiting on `/auth/otp/request`, `/auth/otp/verify`, `/auth/login`, or AI generation routes.
  - **Required work:** Add a dedicated `invalidate_auth_otp()` DB method, add IP + email rate limiting (sliding window), and schedule cleanup of expired/consumed `auth_otp_codes` rows.

- [ ] **15. Lock Down Legacy Password Auth, Middleware & Readiness Probe**
  - **Why:**
    - `/auth/register` and `/auth/login` remain publicly exposed ([auth.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/routers/auth.py#L176-L224)) even though the UI is passwordless Email OTP only.
    - [api.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/api.py) has no configurable CORS middleware or HTTP security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, CSP).
    - `GET /health` ([api.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/api.py#L46-L48)) does not probe PostgreSQL connectivity.
    - `POST /api/team` defaults `role` to legacy `"editor"` ([auth.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/routers/auth.py#L324)) while `PostgresDatabase.invite_workspace_member()` defaults to `"marketplace_manager"` ([postgres.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/database/postgres.py#L1883)).
  - **Required work:** Gate/disable password endpoints via `ENABLE_PASSWORD_AUTH=false`, add CORS + security headers, add DB-aware `/ready` (or `/health`), and align default invite role to `"marketplace_manager"`.

- [ ] **16. Execute Full Authenticated Live Beta-Readiness Test Pass**
  - **Why:** Prior checks inspected public entry pages, source code, and mocked/API access tests — a full customer session using a **real test inbox and live data** has not yet been completed.
  - **Beta test checklist:**
    - [ ] Complete Email OTP signup/sign-in with a real test inbox (and verify resend + cooldown + invalid/expired code handling).
    - [ ] Verify first workspace creation and default Freemium state on onboarding.
    - [ ] Test teammate invitations (real email delivery), joining a workspace, role restrictions (`owner`, `admin`, `marketplace_manager`, `reviewer`, `viewer`), marketplace scoping, and deactivation/re-invite.
    - [ ] Test importing a real raw workbook, mapping, validating, and downloading the generated marketplace output.
    - [ ] Test image upload, URL pull, AI angle generation (quality check on real product photos), approval, rejection, and inclusion in the exported workbook.
    - [ ] Test Report Downloads, Activity Log filtering/pagination, and Billing & Usage screens under an authenticated customer session.
    - [ ] Confirm anonymous requests and signed-in users without workspace membership remain properly blocked across all routes.

---

## P2 — Core Product Engine & Marketplace Integrations

- [ ] **17. Implement Live Amazon SP-API Seller Connection (Recommended First Connector)**
  - **Why:** `AmazonMarketplaceUploader` raises `NotImplementedError` ([amazon.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/marketplace_upload/amazon.py#L66-L85)), and `/api/marketplace-accounts` is only a setup record.
  - **Required work:**
    - Public seller **OAuth 2.0 via Login with Amazon (LWA)**: authorization URL, callback handler, authorization-code exchange, encrypted refresh token storage, and automatic token refresh.
    - SP-API Feeds flow: create feed document → upload workbook → submit feed → poll status & fetch processing error report.
    - Check **permitted seller operations** separately (connecting an account ≠ permission to publish every category/product).

- [ ] **18. Implement Live Flipkart Seller API Connection**
  - **Why:** Flipkart has no backend uploader yet despite appearing in the UI.
  - **Required work:** Implement Flipkart's third-party **OAuth authorization-code flow**, token storage/refresh, connection verification, and supported catalog/listing API calls once developer credentials and app approvals are provisioned.

- [ ] **19. Implement Live Myntra Partner / PPMP / Omni Integration**
  - **Why:** `MyntraMarketplaceUploader` raises `NotImplementedError` ([myntra.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/marketplace_upload/myntra.py#L39-L58)).
  - **Required work:** Confirm exact partner integration access (Myntra MIP / PPMP / Omni API vs DIY portal catalog updates), implement token exchange/refresh with `merchant_id` / `client_secret` / `store_code`, submit catalog feeds, and poll validation status.

- [ ] **20. Confirm API Access & Build Connectors for AJIO, Nykaa & Meesho**
  - **Why:** Self-service public API access for AJIO, Nykaa, and Meesho is less standardized — do **not** build one generic "Connect" button or promise self-service onboarding before confirming partner credentials and permitted API operations. Also, `meesho` is in `app.js:8` but missing from `WORKSPACE_MARKETPLACE_KEYS` ([schemas.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/schemas.py#L439)).
  - **Required work:**
    - Add `meesho` to `WORKSPACE_MARKETPLACE_KEYS` (or hide unsupported channels behind feature flags until specs arrive).
    - Add `FlipkartKnowledgePack`, `NykaaKnowledgePack`, `AjioKnowledgePack`, and `MeeshoKnowledgePack` to `MappingSuggester` ([suggester.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/suggester.py)).
    - Build channel-specific authorization, token handling, and API adapters **one marketplace at a time** (starting with the channel used most by beta customers).

- [ ] **21. Connect Workspace Seller Accounts & Catalog Versions to Upload Engine**
  - **Why:** `/api/marketplace-accounts` is not wired to `MarketplaceUploaderFactory` ([factory.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/marketplace_upload/factory.py)).
  - **Required work:**
    - Add `POST /api/marketplace-accounts/{id}/verify` (live token/API check updating `connection_status`, `last_verified_at`, and clear error messages).
    - Add `POST /api/runs/{run_id}/publish` linking a workspace `catalog_version` + verified seller account to the uploader factory, recording feed IDs, statuses, and activity logs.
    - Check & display **permitted operations** per connected marketplace before enabling publish buttons.

- [ ] **22. Unify Legacy User-Scoped & Workspace-Scoped Backends (+ Optional Passkeys)**
  - **Why:** Two parallel API/table ecosystems coexist (`/templates`, `/mappings`, `/process`, `/images/*`, `/marketplaces/*` user-scoped vs `/api/*` workspace-scoped), and the frontend runs Excel conversion in JS (`xlsx.full.min.js`) rather than calling server-side `MappingEngine`.
  - **Required work:**
    - Consolidate mapping, template, AI staging, and lineage operations under workspace-scoped APIs so teams share everything consistently.
    - Move heavy Excel conversion execution server-side onto `MappingEngine` while keeping snappy client previews.
    - *Optional enhancement:* If you want browser **passkey (WebAuthn)** sign-in in addition to Email OTP (as mentioned in the external audit), implement WebAuthn registration/assertion tables & endpoints here; otherwise keep copy strictly Email OTP.

- [ ] **23. Complete Missing CRUD, Pagination, CSV Support & Demo Cleanup**
  - **Required work:**
    - Add `DELETE /api/runs/{run_id}`, `PATCH /api/products/{id}`, `DELETE /api/products/{id}`, and `DELETE /api/media/{asset_id}`.
    - Pre-fill `description`/`attributes` when editing products in `productModal()` ([catalog-workspace-v7.js](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/catalog-workspace-v7.js#L254-L261)).
    - Add server-side pagination (`page`, `page_size`, `total`) to `GET /api/products` (currently hardcoded `.limit(500)` at [postgres.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/database/postgres.py#L2708)).
    - Add native `.csv` parsing/writing to `TemplateParser`, `MappingEngine`, and `ExcelWriter` ([templates.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/templates.py)).
    - Surface actual parse errors in `_inspect_uploaded_template()` ([matching.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/routers/matching.py#L648)) instead of silently returning `[]`.
    - Replace `len(db.list_report_exports(limit=200))` in `get_workspace_billing()` ([auth.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/routers/auth.py#L481)) with a SQL `COUNT(*)` / `SUM(file_size)` aggregate.
    - Remove hardcoded `DEMO_CATALOGS` ([catalog-workspace-v8.js](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/frontend/public/catalog-workspace-v8.js#L63-L66)) for production (or gate behind an explicit empty-state sample button).

---

## P3 — Automated Billing & Platform Admin (Paid SaaS Launch — No Offline Billing)

Per our scope decision, **no offline/manual invoicing workflow will be built**. Build automated billing directly when preparing for paid public launch; until then, keep billing in beta/Freemium mode with clear UI labeling.

- [ ] **24. Database-Backed Plans, Subscriptions, Usage Metering & Entitlements**
  - **Required tables:** `plans`, `subscriptions`, `billing_profiles`, `addons`, `usage_ledger`, `invoices`.
  - **Required work:**
    - Finalize pricing and numeric allowances for **Freemium, Starter, Growth, and Business** (`conversion_credits`, `ai_image_credits`, `marketplaces`, `team_seats`, `storage_gb`, `report_retention_months`, `activity_history_days`).
    - Replace static Freemium stub in `get_workspace_billing()` ([auth.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/routers/auth.py#L453-L534)) and empty `[]` in `list_workspace_invoices()` ([auth.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/routers/auth.py#L537)).
    - Implement `PUT /api/billing` (Owner-only GST/company billing profile) and `GET /api/invoices` + `GET /api/invoices/{id}` (PDF download).
    - Record real monthly `conversion_credit` and `ai_image_generation` usage and enforce quotas/entitlements on mutating routes (with sensible beta limits configured first).

- [ ] **25. Automated Payment Gateway & GST Invoicing**
  - **Required work:**
    - Integrate Razorpay or Stripe directly (checkout/subscription creation, signed webhook handling, idempotent state sync).
    - Implement calendar-month proration, immediate upgrades, next-cycle downgrades, GST tax calculation (CGST/SGST vs IGST using state codes), snapshotted invoice data, and automated invoice PDF generation.

- [ ] **26. Platform Admin Backend & Authorization**
  - **Why:** `GET /api/platform/admin/me` hardcodes `{"is_platform_admin": False}` ([auth.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/routers/auth.py#L448-L450)), and routes called by `app.js` / `billing.js` do not exist yet.
  - **Required work:**
    - Add explicit platform-admin authorization (`platform_admins` table or env allowlist) with audit logging.
    - Implement `GET /api/platform/admin/overview`, `PUT /api/platform/admin/users/{id}` (pause/resume accounts), and `GET`/`PUT /api/platform/admin/plans`.

---

## P4 — Production Infrastructure, Reliability & DevOps

- [ ] **27. Versioned Database Migrations (Alembic)**
  - Replace `Base.metadata.create_all()` + hardcoded `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` statements inside `PostgresDatabase.init_schema()` ([postgres.py](file:///C:/Users/Arihant/OneDrive/Desktop/Excel-Matcher/workflow/database/postgres.py#L387-L436)) with versioned Alembic migrations and disable runtime DDL mutation in production.

- [ ] **28. Migrate Binary Blobs to Object Storage (S3 / R2 / GCS)**
  - Replace duplicated PostgreSQL `LargeBinary` + local disk storage (`marketplace_templates`, `catalog_versions`, `media_assets`, `report_exports`) with a `BlobStorage` interface (local disk in dev, S3/R2/GCS in prod), storing only object keys and metadata in PostgreSQL.

- [ ] **29. Background Job Queue & Scheduled Maintenance Workers**
  - Introduce Redis + Celery/RQ/ARQ for long-running AI image batches, large Excel conversions, marketplace feed status polling, expired `auth_otp_codes` cleanup, expired `staged_image_batches` preview deletion, and `report_exports` retention purging.

- [ ] **30. Observability, Backups & Containerized CI/CD**
  - Add structured JSON logging with request correlation IDs, Sentry/OpenTelemetry error tracking, `Dockerfile` + `docker-compose.yml`, GitHub Actions CI (`compileall`, `pytest`, `node --check`), automated PostgreSQL backups/restore drills, and cloud secret management.

- [ ] **31. Automated Frontend / End-to-End Test Suite**
  - Add Playwright E2E tests covering OTP sign-in → onboarding → team invite/role scoping → template upload → validation/mapping → Media Studio pull/upload/AI generate/approve/sync → ZIP export → report archive download.

---

## Workstream Ownership Split

| Workstream | Engineering / Backend Focus | Developer / External Access & Domain Input |
| :--- | :--- | :--- |
| **AI Image Generation** | Lazy init, backend pipeline, prompt tuning, public hosting, review workflow, workbook slot mapping, error handling | Configure billed Google AI (`GEMINI_API_KEY`) account, evaluate generated image quality against real product photos |
| **Seller-Account Connections** | Connection UI, OAuth/callback flows, encrypted token storage & refresh, connection verification, permitted-operation checks, marketplace-specific API handlers | Register developer/partner apps, obtain API credentials & approvals, provide test seller accounts & confirm API permissions per marketplace |

---

## Recommended 3-Stage Execution Roadmap

1. **Stage 1 — Customer Readiness (Controlled Beta):** Items **1–16**
   - Fix P0 blockers & serializer mismatches, clean up branding/upload limits/sidebar navigation, clarify passwordless recovery copy, harden access control/SSRF/redirects/cookies/uploads, review `workspace_members` row-access rules, configure beta limits, and complete the real-inbox live customer test pass.
2. **Stage 2 — Complete the Core Product Engine:** Items **22–23**, and AI image QA (**2**)
   - Finish thorough real-photo AI image testing with public CDN URLs, unify workspace APIs, and complete missing CRUD/pagination/CSV support.
3. **Stage 3 — Marketplace Connections & Paid Launch:** Items **17–21**, **24–26**, then **27–31**
   - Build seller-account authorization **one marketplace at a time** (starting with the channel used most by beta customers — typically Amazon or Flipkart), launch automated billing + GST invoicing (skipping offline billing entirely), and harden production infrastructure.
