-- Allow Media Studio uploads that are not assigned to a catalog SKU yet.
ALTER TABLE media_assets ALTER COLUMN product_id DROP NOT NULL;
ALTER TABLE media_assets ALTER COLUMN variant_id DROP NOT NULL;
ALTER TABLE media_assets ALTER COLUMN source_run_id DROP NOT NULL;
ALTER TABLE media_assets ADD COLUMN IF NOT EXISTS marketplace_key text;
ALTER TABLE media_assets ADD COLUMN IF NOT EXISTS asset_name text;
ALTER TABLE media_assets ADD COLUMN IF NOT EXISTS created_by text;
CREATE INDEX IF NOT EXISTS media_assets_unassigned_idx
  ON media_assets (workspace_id, review_status, created_at DESC)
  WHERE product_id IS NULL;
CREATE INDEX IF NOT EXISTS media_assets_variant_idx
  ON media_assets (workspace_id, variant_id, created_at DESC);