import { db } from "hatchable";
import { resolveWorkspaceMember, hasFullMarketplaceAccess } from "lib/workspace.js";

export const access = "user";
export const methods = ["GET"];

export default async function (req, res) {
  const member = await resolveWorkspaceMember(req);
  if (!member) return res.status(403).json({ error: "Workspace access is required." });
  const fullAccess = hasFullMarketplaceAccess(member);
  const result = await db.query(
    "SELECT ml.id AS listing_id, ml.product_id, p.product_key, p.title, p.brand, p.category, p.source_run_id, ml.marketplace_key, mt.marketplace_label, mt.category AS template_category, mt.template_name, ml.listing_status, ml.seller_account_label, COUNT(DISTINCT v.id)::int AS sku_count, STRING_AGG(DISTINCT v.sku, ', ' ORDER BY v.sku) AS sku_list, COUNT(DISTINCT ma.id)::int AS image_count, COUNT(DISTINCT ma.id) FILTER (WHERE ma.review_status = 'approved')::int AS approved_image_count, COUNT(DISTINCT ma.id) FILTER (WHERE ma.review_status = 'pending_review')::int AS pending_image_count, p.created_at, ml.updated_at FROM marketplace_listings ml JOIN products p ON p.id = ml.product_id AND p.workspace_id = ml.workspace_id JOIN marketplace_templates mt ON mt.id = ml.template_id LEFT JOIN product_variants v ON v.product_id = p.id AND v.workspace_id = p.workspace_id LEFT JOIN media_assets ma ON ma.variant_id = v.id AND ma.workspace_id = ml.workspace_id WHERE ml.workspace_id = $1::uuid AND ($2::boolean OR ml.marketplace_key = ANY($3::text[])) AND ($4 = '' OR p.source_run_id::text = $4) GROUP BY ml.id, p.id, mt.id ORDER BY p.created_at DESC, p.title ASC LIMIT 1000",
    [member.workspace_id, fullAccess, Array.isArray(member.marketplace_keys) ? member.marketplace_keys : [], String(req.query?.run_id || "")]
  );
  return res.json({ products: result.rows });
}
