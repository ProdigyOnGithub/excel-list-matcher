ALTER TABLE catalog_runs
  ADD COLUMN IF NOT EXISTS catalog_name text,
  ADD COLUMN IF NOT EXISTS input_type text NOT NULL DEFAULT 'raw_catalog',
  ADD COLUMN IF NOT EXISTS catalog_status text NOT NULL DEFAULT 'Processing',
  ADD COLUMN IF NOT EXISTS destination_status jsonb NOT NULL DEFAULT '{}'::jsonb;

UPDATE catalog_runs
SET catalog_name = COALESCE(NULLIF(catalog_name, ''), source_filename),
    catalog_status = CASE
      WHEN status = 'completed' THEN 'Ready to Publish'
      WHEN status = 'failed' THEN 'Needs Attention'
      ELSE 'Processing'
    END
WHERE catalog_name IS NULL OR catalog_name = ''
   OR catalog_status = 'Processing';
