import { db, storage } from "hatchable";
import { resolveWorkspaceMember, hasFullMarketplaceAccess, canProcessCatalogs, canAccessMarketplace, writeWorkspaceActivity } from "lib/workspace.js";

export const access = "user";
export const methods = ["POST"];

export default async function (req, res) {
  const member = await resolveWorkspaceMember(req);
  if (!member) return res.status(403).json({ error: "Workspace access is required." });
  if (!canProcessCatalogs(member)) return res.status(403).json({ error: "Your role cannot attach media to listings." });
  const ids = Array.isArray(req.body?.asset_ids) ? [...new Set(req.body.asset_ids.map(x => String(x || "").trim()).filter(Boolean))] : [];
  const productId = String(req.body?.product_id || "");
  const variantId = String(req.body?.variant_id || "");
  const marketplaceKey = String(req.body?.marketplace_key || "").trim().toLowerCase();
  if (!ids.length || ids.length > 100 || !productId || !variantId || !marketplaceKey) return res.status(400).json({ error: "Choose approved images and a marketplace SKU." });
  if (!canAccessMarketplace(member, marketplaceKey)) return res.status(403).json({ error: "Your account is not assigned to this marketplace." });

  const target = await db.query(
    "SELECT p.id AS product_id,p.source_run_id,p.product_key,p.title,v.id AS variant_id,v.sku,ml.marketplace_key FROM products p JOIN product_variants v ON v.product_id=p.id AND v.workspace_id=p.workspace_id JOIN marketplace_listings ml ON ml.product_id=p.id AND ml.workspace_id=p.workspace_id WHERE p.id=$1::uuid AND v.id=$2::uuid AND p.workspace_id=$3::uuid AND ml.marketplace_key=$4 LIMIT 1",
    [productId, variantId, member.workspace_id, marketplaceKey]
  );
  if (!target.rows[0]) return res.status(404).json({ error: "The selected SKU is not available in this marketplace." });
  const eligible = await db.query(
    "SELECT id FROM media_assets WHERE workspace_id=$1::uuid AND id=ANY($2::uuid[]) AND product_id IS NULL AND review_status='approved' AND (marketplace_key IS NULL OR marketplace_key=$3)",
    [member.workspace_id, ids, marketplaceKey]
  );
  if (eligible.rows.length !== ids.length) return res.status(409).json({ error: "Only approved, unassigned images for this marketplace can be attached. Refresh the image list and try again." });
  const updated = await db.query(
    "UPDATE media_assets SET product_id=$3::uuid,variant_id=$4::uuid,source_run_id=$5::uuid,marketplace_key=$6,updated_at=now() WHERE workspace_id=$1::uuid AND id=ANY($2::uuid[]) AND product_id IS NULL AND review_status='approved' RETURNING id,product_id,variant_id,source_run_id,marketplace_key,asset_name,view_key,review_status,storage_key,source_url",
    [member.workspace_id, ids, productId, variantId, target.rows[0].source_run_id, marketplaceKey]
  );
  const assets = await Promise.all(updated.rows.map(async row => ({ ...row, sku: target.rows[0].sku, title: target.rows[0].title, product_key: target.rows[0].product_key, asset_url: row.storage_key ? await storage.urlPermanent(row.storage_key) : row.source_url })));
  await db.query(
    "UPDATE marketplace_listings ml SET listing_status=CASE WHEN EXISTS (SELECT 1 FROM product_variants v JOIN media_assets a ON a.variant_id=v.id WHERE v.product_id=ml.product_id AND a.review_status='pending_review') THEN 'Image Review' WHEN COALESCE(jsonb_array_length(CASE WHEN jsonb_typeof(mt.config->'media_requirements')='array' THEN mt.config->'media_requirements' ELSE '[]'::jsonb END),0)=0 THEN 'Needs Attention' WHEN EXISTS (SELECT 1 FROM jsonb_array_elements(mt.config->'media_requirements') req WHERE COALESCE((req->>'required')::boolean,true) AND NULLIF(BTRIM(req->>'column'),'') IS NULL) THEN 'Needs Attention' WHEN EXISTS (SELECT 1 FROM product_variants v CROSS JOIN LATERAL jsonb_array_elements(mt.config->'media_requirements') req WHERE v.product_id=ml.product_id AND COALESCE((req->>'required')::boolean,true) AND NOT EXISTS (SELECT 1 FROM media_assets a WHERE a.variant_id=v.id AND a.view_key=COALESCE(req->>'key','main') AND a.review_status='approved')) THEN 'Needs Images' ELSE 'Ready to Submit' END, updated_at=now() FROM marketplace_templates mt WHERE mt.id=ml.template_id AND ml.workspace_id=$1::uuid AND ml.product_id=$2::uuid",
    [member.workspace_id, productId]
  );
  await writeWorkspaceActivity(member, req.user, "approved_images_attached", "product_variant", variantId, { sku: target.rows[0].sku, marketplace_key: marketplaceKey, count: assets.length });
  return res.json({ attached: assets.length, assets, target: target.rows[0] });
}