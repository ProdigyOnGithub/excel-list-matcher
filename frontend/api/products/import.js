import { db } from "hatchable";
import { resolveWorkspaceMember, hasFullMarketplaceAccess, canProcessCatalogs, canAccessMarketplace, writeWorkspaceActivity } from "lib/workspace.js";

export const access = "user";
export const methods = ["POST"];

function parseArray(value) {
  if (Array.isArray(value)) return value;
  if (typeof value === "string") { try { const parsed = JSON.parse(value); return Array.isArray(parsed) ? parsed : []; } catch (_) {} }
  return [];
}

function normaliseRows(input) {
  return input.map((row, index) => ({
    product_key: String(row?.product_key || row?.sku || "product-" + (index + 1)).trim().slice(0,160),
    sku: String(row?.sku || row?.product_key || "sku-" + (index + 1)).trim().slice(0,160),
    title: String(row?.title || "").trim().slice(0,500),
    brand: String(row?.brand || "").trim().slice(0,180),
    category: String(row?.category || "").trim().slice(0,180),
    description: String(row?.description || "").trim().slice(0,3000),
    source_row_index: Math.max(0, Number(row?.source_row_index) || index),
    source_data: row?.source_data && typeof row.source_data === "object" && !Array.isArray(row.source_data) ? row.source_data : {},
    variant_data: row?.variant_data && typeof row.variant_data === "object" && !Array.isArray(row.variant_data) ? row.variant_data : {},
    image_urls: Array.isArray(row?.image_urls) ? row.image_urls.filter(url => typeof url === "string" && /^https:\/\//i.test(url)).slice(0,8) : []
  }));
}

export default async function (req, res) {
  const member = await resolveWorkspaceMember(req);
  if (!member) return res.status(403).json({ error: "Workspace access is required." });
  if (!canProcessCatalogs(member)) return res.status(403).json({ error: "Your role cannot import products." });

  const runId = String(req.body?.run_id || "");
  const rows = normaliseRows(parseArray(req.body?.rows));
  const templateIds = [...new Set(parseArray(req.body?.template_ids).map(x => String(x || "").trim()).filter(Boolean))];
  if (!runId || !rows.length || rows.length > 200) return res.status(400).json({ error: "Import between 1 and 200 product rows per request." });
  if (!templateIds.length) return res.status(400).json({ error: "Select at least one configured marketplace template." });

  const run = await db.query("SELECT id FROM catalog_runs WHERE id = $1::uuid AND workspace_id = $2::uuid LIMIT 1", [runId, member.workspace_id]);
  if (!run.rows[0]) return res.status(404).json({ error: "Catalog batch not found." });

  const templates = await db.query(
    "SELECT id, marketplace_key FROM marketplace_templates WHERE workspace_id = $1::uuid AND active = true AND id = ANY($2::uuid[])",
    [member.workspace_id, templateIds]
  );
  if (templates.rows.length !== templateIds.length) return res.status(400).json({ error: "One or more selected templates are unavailable." });
  if (templates.rows.some(t => !canAccessMarketplace(member, t.marketplace_key))) return res.status(403).json({ error: "Your account is not assigned to every selected marketplace." });

  const payload = JSON.stringify(rows);
  const products = await db.query(
    "INSERT INTO products (workspace_id, source_run_id, product_key, title, brand, category, description, source_data, created_by) SELECT $1::uuid, $2::uuid, x.product_key, COALESCE(NULLIF(x.title,''), x.product_key), NULLIF(x.brand,''), NULLIF(x.category,''), NULLIF(x.description,''), COALESCE(x.source_data,'{}'::jsonb), $4 FROM (SELECT DISTINCT ON (product_key) product_key, title, brand, category, description, source_data FROM jsonb_to_recordset($3::jsonb) AS x(product_key text, sku text, title text, brand text, category text, description text, source_row_index integer, source_data jsonb, variant_data jsonb, image_urls jsonb) ORDER BY product_key, source_row_index) x ON CONFLICT (workspace_id, source_run_id, product_key) DO UPDATE SET title = EXCLUDED.title, brand = EXCLUDED.brand, category = EXCLUDED.category, description = EXCLUDED.description, source_data = products.source_data || EXCLUDED.source_data, updated_at = now() RETURNING id",
    [member.workspace_id, runId, payload, req.user?.id || null]
  );

  const variantResult = await db.query(
    "INSERT INTO product_variants (workspace_id, product_id, sku, source_row_index, variant_data) SELECT $1::uuid, p.id, x.sku, x.source_row_index, COALESCE(x.variant_data,'{}'::jsonb) FROM jsonb_to_recordset($3::jsonb) AS x(product_key text, sku text, source_row_index integer, variant_data jsonb) JOIN products p ON p.workspace_id = $1::uuid AND p.source_run_id = $2::uuid AND p.product_key = x.product_key ON CONFLICT (workspace_id, product_id, sku) DO UPDATE SET source_row_index = EXCLUDED.source_row_index, variant_data = product_variants.variant_data || EXCLUDED.variant_data, updated_at = now() RETURNING id",
    [member.workspace_id, runId, payload]
  );

  await db.query(
    "INSERT INTO marketplace_listings (workspace_id, product_id, marketplace_key, template_id) SELECT $1::uuid, p.id, t.marketplace_key, t.id FROM products p CROSS JOIN marketplace_templates t WHERE p.workspace_id = $1::uuid AND p.source_run_id = $2::uuid AND t.workspace_id = $1::uuid AND t.active = true AND t.id = ANY($3::uuid[]) ON CONFLICT (workspace_id, product_id, template_id) DO NOTHING",
    [member.workspace_id, runId, templateIds]
  );

  await db.query(
    "INSERT INTO media_assets (workspace_id, product_id, variant_id, source_run_id, source_url, view_key, asset_type, review_status) SELECT $1::uuid, p.id, v.id, $2::uuid, u.url, CASE WHEN u.ord = 1 THEN 'main' ELSE 'alternate_' || (u.ord - 1)::text END, 'original', 'pending_review' FROM jsonb_to_recordset($3::jsonb) AS x(product_key text, sku text, image_urls jsonb) JOIN products p ON p.workspace_id = $1::uuid AND p.source_run_id = $2::uuid AND p.product_key = x.product_key JOIN product_variants v ON v.workspace_id = $1::uuid AND v.product_id = p.id AND v.sku = x.sku CROSS JOIN LATERAL jsonb_array_elements_text(CASE WHEN jsonb_typeof(x.image_urls) = 'array' THEN x.image_urls ELSE '[]'::jsonb END) WITH ORDINALITY AS u(url, ord) WHERE NOT EXISTS (SELECT 1 FROM media_assets existing WHERE existing.workspace_id = $1::uuid AND existing.variant_id = v.id AND existing.view_key = CASE WHEN u.ord = 1 THEN 'main' ELSE 'alternate_' || (u.ord - 1)::text END AND existing.source_url = u.url) ON CONFLICT DO NOTHING",
    [member.workspace_id, runId, payload]
  );

  await db.query(
    "UPDATE marketplace_listings ml SET listing_status = CASE\nWHEN EXISTS (SELECT 1 FROM product_variants v JOIN media_assets a ON a.variant_id = v.id WHERE v.product_id = ml.product_id AND a.review_status = 'pending_review') THEN 'Image Review'\nWHEN (CASE WHEN jsonb_typeof(mt.config->'media_requirements') = 'array' THEN jsonb_array_length(mt.config->'media_requirements') = 0 ELSE true END)\n OR EXISTS (SELECT 1 FROM jsonb_array_elements(CASE WHEN jsonb_typeof(mt.config->'media_requirements') = 'array' THEN mt.config->'media_requirements' ELSE '[]'::jsonb END) req WHERE COALESCE((req.value->>'required')::boolean, true) AND NULLIF(BTRIM(req.value->>'column'),'') IS NULL) THEN 'Needs Attention'\nWHEN EXISTS (SELECT 1 FROM product_variants v CROSS JOIN LATERAL jsonb_array_elements(CASE WHEN jsonb_typeof(mt.config->'media_requirements') = 'array' AND jsonb_array_length(mt.config->'media_requirements') > 0 THEN mt.config->'media_requirements' ELSE '[{\"key\":\"main\",\"required\":true}]'::jsonb END) req WHERE v.product_id = ml.product_id AND COALESCE((req.value->>'required')::boolean, true) AND NOT EXISTS (SELECT 1 FROM media_assets a WHERE a.variant_id = v.id AND a.view_key = COALESCE(req.value->>'key','main') AND a.review_status = 'approved') AND EXISTS (SELECT 1 FROM media_assets rejected WHERE rejected.variant_id = v.id AND rejected.view_key = COALESCE(req.value->>'key','main') AND rejected.review_status = 'rejected') AND NOT EXISTS (SELECT 1 FROM media_assets pending WHERE pending.variant_id = v.id AND pending.view_key = COALESCE(req.value->>'key','main') AND pending.review_status = 'pending_review')) THEN 'Needs Attention'\nWHEN EXISTS (SELECT 1 FROM product_variants v CROSS JOIN LATERAL jsonb_array_elements(CASE WHEN jsonb_typeof(mt.config->'media_requirements') = 'array' AND jsonb_array_length(mt.config->'media_requirements') > 0 THEN mt.config->'media_requirements' ELSE '[{\"key\":\"main\",\"required\":true}]'::jsonb END) req WHERE v.product_id = ml.product_id AND COALESCE((req.value->>'required')::boolean, true) AND NOT EXISTS (SELECT 1 FROM media_assets a WHERE a.variant_id = v.id AND a.view_key = COALESCE(req.value->>'key','main') AND a.review_status = 'approved')) THEN 'Needs Images'\nELSE 'Ready to Submit' END, updated_at = now() FROM marketplace_templates mt WHERE mt.id = ml.template_id AND ml.workspace_id = $1::uuid AND ml.product_id IN (SELECT id FROM products WHERE workspace_id = $1::uuid AND source_run_id = $2::uuid)",
    [member.workspace_id, runId]
  );

  await writeWorkspaceActivity(member, req.user, "products_imported", "catalog_run", runId, {
    imported_rows: rows.length, created_or_updated_products: products.rows.length, variants: variantResult.rows.length, templates: templateIds.length
  });

  return res.status(201).json({ imported_rows: rows.length, products_created_or_updated: products.rows.length, variants_created_or_updated: variantResult.rows.length });
}
