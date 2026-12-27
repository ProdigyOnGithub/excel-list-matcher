import { db } from "hatchable";
import { resolveWorkspaceMember, hasFullMarketplaceAccess } from "lib/workspace.js";

export const access = "user";
export const methods = ["GET"];

export default async function (req, res) {
  const member = await resolveWorkspaceMember(req);
  if (!member) return res.status(403).json({ error: "Workspace access is required." });
  const q = String(req.query?.q || "").trim().slice(0, 100);
  const marketplaceKey = String(req.query?.marketplace_key || "").trim().toLowerCase();
  const runId = String(req.query?.run_id || "");
  if (q.length < 2) return res.status(400).json({ error: "Enter at least two characters to search for a SKU." });
  const full = hasFullMarketplaceAccess(member);
  const result = await db.query(
    "SELECT DISTINCT ON (v.id, ml.marketplace_key) p.id AS product_id, p.source_run_id, p.product_key, p.title, v.id AS variant_id, v.sku, r.catalog_name, ml.id AS listing_id, ml.marketplace_key, mt.marketplace_label, mt.category, mt.id AS template_id, COALESCE(vi.url, ai.source_url) AS source_image_url FROM product_variants v JOIN products p ON p.id = v.product_id AND p.workspace_id = v.workspace_id JOIN catalog_runs r ON r.id = p.source_run_id AND r.workspace_id = p.workspace_id JOIN marketplace_listings ml ON ml.product_id = p.id AND ml.workspace_id = p.workspace_id JOIN marketplace_templates mt ON mt.id = ml.template_id LEFT JOIN LATERAL (SELECT kv.value AS url FROM jsonb_each_text(COALESCE(v.variant_data,'{}'::jsonb)) kv WHERE lower(kv.key) ~ '(image|photo|picture|img|media)' AND kv.value ~* '^https://' ORDER BY CASE WHEN lower(kv.key) ~ '(main|primary|front)' THEN 0 ELSE 1 END, kv.key LIMIT 1) vi ON true LEFT JOIN LATERAL (SELECT a.source_url FROM media_assets a WHERE a.workspace_id = v.workspace_id AND a.variant_id = v.id AND a.source_url ~* '^https://' ORDER BY a.created_at DESC LIMIT 1) ai ON true WHERE v.workspace_id = $1::uuid AND (v.sku ILIKE $2 OR p.title ILIKE $2 OR p.product_key ILIKE $2) AND ($3::boolean OR ml.marketplace_key = ANY($4::text[])) AND ($5 = '' OR ml.marketplace_key = $5) AND ($6 = '' OR p.source_run_id::text = $6) ORDER BY v.id, ml.marketplace_key, r.created_at DESC LIMIT 80",
    [member.workspace_id, "%" + q + "%", full, Array.isArray(member.marketplace_keys) ? member.marketplace_keys : [], marketplaceKey, runId]
  );
  return res.json({ matches: result.rows });
}