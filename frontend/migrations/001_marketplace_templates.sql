CREATE TABLE IF NOT EXISTS marketplace_templates (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  marketplace_key text NOT NULL,
  marketplace_label text NOT NULL,
  category text NOT NULL DEFAULT 'General',
  template_name text NOT NULL,
  file_name text NOT NULL,
  storage_key text NOT NULL UNIQUE,
  content_type text NOT NULL,
  file_bytes bigint NOT NULL DEFAULT 0,
  header_row integer NOT NULL DEFAULT 1,
  data_start_row integer NOT NULL DEFAULT 2,
  sheet_name text,
  config jsonb NOT NULL DEFAULT '{}'::jsonb,
  active boolean NOT NULL DEFAULT true,
  created_by text,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS marketplace_templates_lookup_idx
  ON marketplace_templates (marketplace_key, category, active, created_at DESC);