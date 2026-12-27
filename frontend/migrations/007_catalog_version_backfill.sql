INSERT INTO catalog_versions (
  workspace_id,
  catalog_run_id,
  version_number,
  file_name,
  storage_key,
  content_type,
  file_bytes,
  source_rows,
  version_note,
  created_by,
  created_at
)
SELECT
  cr.workspace_id,
  cr.id,
  1,
  COALESCE(cr.source_filename, 'original-catalog.xlsx'),
  cr.source_storage_key,
  CASE
    WHEN lower(COALESCE(cr.source_filename, '')) LIKE '%.csv' THEN 'text/csv'
    WHEN lower(COALESCE(cr.source_filename, '')) LIKE '%.xlsm' THEN 'application/vnd.ms-excel.sheet.macroEnabled.12'
    WHEN lower(COALESCE(cr.source_filename, '')) LIKE '%.xls' THEN 'application/vnd.ms-excel'
    ELSE 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
  END,
  COALESCE(cr.source_bytes, 0),
  COALESCE(cr.source_rows, 0),
  'Original workbook retained from earlier catalog upload',
  cr.created_by,
  COALESCE(cr.created_at, now())
FROM catalog_runs cr
WHERE cr.source_storage_key IS NOT NULL
ON CONFLICT (workspace_id, catalog_run_id, version_number) DO NOTHING;
