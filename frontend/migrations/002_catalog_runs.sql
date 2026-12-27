CREATE TABLE IF NOT EXISTS catalog_runs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  source_filename text NOT NULL,
  source_storage_key text NOT NULL,
  source_bytes bigint NOT NULL DEFAULT 0,
  source_sheet text,
  source_headers jsonb NOT NULL DEFAULT '[]'::jsonb,
  marketplace_keys jsonb NOT NULL DEFAULT '[]'::jsonb,
  source_rows integer NOT NULL DEFAULT 0,
  status text NOT NULL DEFAULT 'uploaded',
  ready_count integer NOT NULL DEFAULT 0,
  review_count integer NOT NULL DEFAULT 0,
  error_count integer NOT NULL DEFAULT 0,
  output_manifest jsonb NOT NULL DEFAULT '[]'::jsonb,
  created_by text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS catalog_runs_created_idx
  ON catalog_runs (created_at DESC);