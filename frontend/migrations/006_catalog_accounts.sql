CREATE TABLE IF NOT EXISTS catalog_versions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL,
  catalog_run_id uuid NOT NULL REFERENCES catalog_runs(id) ON DELETE CASCADE,
  version_number integer NOT NULL,
  file_name text NOT NULL,
  storage_key text NOT NULL,
  content_type text NOT NULL DEFAULT 'application/octet-stream',
  file_bytes bigint NOT NULL DEFAULT 0,
  source_rows integer NOT NULL DEFAULT 0,
  version_note text NOT NULL DEFAULT 'Catalog upload',
  created_by text,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT catalog_versions_run_version_uq UNIQUE (workspace_id, catalog_run_id, version_number)
);

CREATE INDEX IF NOT EXISTS catalog_versions_run_idx
  ON catalog_versions (workspace_id, catalog_run_id, version_number DESC);

ALTER TABLE marketplace_accounts
  ADD COLUMN IF NOT EXISTS seller_identifier text,
  ADD COLUMN IF NOT EXISTS auth_method text NOT NULL DEFAULT 'setup_required',
  ADD COLUMN IF NOT EXISTS setup_status text NOT NULL DEFAULT 'setup_required',
  ADD COLUMN IF NOT EXISTS metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
  ADD COLUMN IF NOT EXISTS last_verified_at timestamptz,
  ADD COLUMN IF NOT EXISTS last_error text;

CREATE INDEX IF NOT EXISTS marketplace_accounts_workspace_market_idx
  ON marketplace_accounts (workspace_id, marketplace_key, updated_at DESC);