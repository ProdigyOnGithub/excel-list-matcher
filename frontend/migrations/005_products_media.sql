CREATE TABLE IF NOT EXISTS products (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL,
  source_run_id uuid NOT NULL REFERENCES catalog_runs(id) ON DELETE CASCADE,
  product_key text NOT NULL,
  title text NOT NULL DEFAULT '',
  brand text,
  category text,
  description text,
  source_data jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_by text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT products_workspace_run_key_uq UNIQUE (workspace_id, source_run_id, product_key)
);

CREATE TABLE IF NOT EXISTS product_variants (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL,
  product_id uuid NOT NULL REFERENCES products(id) ON DELETE CASCADE,
  sku text NOT NULL,
  source_row_index integer NOT NULL DEFAULT 0,
  variant_data jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT product_variants_workspace_product_sku_uq UNIQUE (workspace_id, product_id, sku)
);

CREATE TABLE IF NOT EXISTS marketplace_listings (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL,
  product_id uuid NOT NULL REFERENCES products(id) ON DELETE CASCADE,
  marketplace_key text NOT NULL,
  template_id uuid NOT NULL REFERENCES marketplace_templates(id),
  listing_status text NOT NULL DEFAULT 'In Catazo',
  seller_account_label text NOT NULL DEFAULT 'Not connected',
  marketplace_listing_id text,
  submission_id text,
  last_submitted_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT marketplace_listings_product_template_uq UNIQUE (workspace_id, product_id, template_id)
);

CREATE TABLE IF NOT EXISTS media_assets (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL,
  product_id uuid NOT NULL REFERENCES products(id) ON DELETE CASCADE,
  variant_id uuid NOT NULL REFERENCES product_variants(id) ON DELETE CASCADE,
  source_run_id uuid NOT NULL REFERENCES catalog_runs(id) ON DELETE CASCADE,
  parent_asset_id uuid REFERENCES media_assets(id),
  source_url text NOT NULL,
  storage_key text,
  view_key text NOT NULL DEFAULT 'main',
  asset_type text NOT NULL DEFAULT 'original',
  review_status text NOT NULL DEFAULT 'pending_review',
  generation_prompt text,
  mime_type text,
  review_note text,
  approved_by text,
  approved_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS marketplace_accounts (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id uuid NOT NULL,
  marketplace_key text NOT NULL,
  account_name text NOT NULL DEFAULT '',
  connection_status text NOT NULL DEFAULT 'Not connected',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS products_workspace_created_idx ON products (workspace_id, created_at DESC);
CREATE INDEX IF NOT EXISTS product_variants_product_idx ON product_variants (workspace_id, product_id);
CREATE INDEX IF NOT EXISTS marketplace_listings_workspace_status_idx ON marketplace_listings (workspace_id, marketplace_key, listing_status, updated_at DESC);
CREATE INDEX IF NOT EXISTS marketplace_listings_product_idx ON marketplace_listings (workspace_id, product_id);
CREATE INDEX IF NOT EXISTS media_assets_workspace_review_idx ON media_assets (workspace_id, review_status, created_at DESC);
CREATE INDEX IF NOT EXISTS media_assets_product_variant_idx ON media_assets (workspace_id, product_id, variant_id, view_key);
