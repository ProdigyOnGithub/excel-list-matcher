import { db } from "hatchable";
import { resolveWorkspaceMember, hasFullMarketplaceAccess, canReviewMedia, writeWorkspaceActivity } from "lib/workspace.js";

export const access = "user";
export const methods = ["POST"];

export default async function (req, res) {
  const member = await resolveWorkspaceMember(req);
  if (!member) return res.status(403).json({ error: "Workspace access is required." });
  if (!canReviewMedia(member)) return res.status(403).json({ error: "Your role cannot approve product images." });

  const ids = Array.isArray(req.body?.asset_ids) ? [...new Set(req.body.asset_ids.map(x => String(x || "").trim()).filter(Boolean))] : [];
  const status = String(req.body?.review_status || "");
  const note = String(req.body?.review_note || "").trim().slice(0,500);
  const names = req.body?.asset_names && typeof req.body.asset_names === "object" ? req.body.asset_names : {};
  if (!ids.length || ids.length > 2000) return res.status(400).json({ error: "Select between 1 and 2000 images to review." });
  if (!["approved","rejected"].includes(status)) return res.status(400).json({ error: "Choose approved or rejected." });

  const full = hasFullMarketplaceAccess(member);
  const accessible = await db.query(
    "SELECT id,product_id,marketplace_key FROM media_assets a WHERE a.workspace_id=$1::uuid AND a.id=ANY($2::uuid[]) AND ($3::boolean OR (a.product_id IS NULL AND a.marketplace_key IS NULL) OR a.marketplace_key=ANY($4::text[]) OR EXISTS (SELECT 1 FROM marketplace_listings ml WHERE ml.workspace_id=a.workspace_id AND ml.product_id=a.product_id AND ml.marketplace_key=ANY($4::text[])))",
    [member.workspace_id, ids, full, Array.isArray(member.marketplace_keys) ? member.marketplace_keys : []]
  );
  if (accessible.rows.length !== ids.length) return res.status(404).json({ error: "One or more selected images are not accessible in this workspace." });

  const updated = await db.query(
    "UPDATE media_assets a SET review_status=$3, review_note=NULLIF($4,''), approved_by=CASE WHEN $3='approved' THEN $5 ELSE NULL END, approved_at=CASE WHEN $3='approved' THEN now() ELSE NULL END, asset_name=COALESCE(NULLIF($6::jsonb->>a.id::text,''),a.asset_name), updated_at=now() WHERE a.workspace_id=$1::uuid AND a.id=ANY($2::uuid[]) RETURNING a.id,a.product_id,a.variant_id,a.source_run_id,a.marketplace_key,a.asset_name,a.review_status,a.view_key",
    [member.workspace_id, ids, status, note, req.user?.id || null, JSON.stringify(names)]
  );
  const productIds = [...new Set(updated.rows.map(row => row.product_id).filter(Boolean))];
  if (productIds.length) {
    await db.query(
      "UPDATE marketplace_listings ml SET listing_status=CASE WHEN EXISTS (SELECT 1 FROM product_variants v JOIN media_assets a ON a.variant_id=v.id WHERE v.product_id=ml.product_id AND a.review_status='pending_review') THEN 'Image Review' WHEN COALESCE(jsonb_array_length(CASE WHEN jsonb_typeof(mt.config->'media_requirements')='array' THEN mt.config->'media_requirements' ELSE '[]'::jsonb END),0)=0 THEN 'Needs Attention' WHEN EXISTS (SELECT 1 FROM jsonb_array_elements(mt.config->'media_requirements') req WHERE COALESCE((req->>'required')::boolean,true) AND NULLIF(BTRIM(req->>'column'),'') IS NULL) THEN 'Needs Attention' WHEN EXISTS (SELECT 1 FROM product_variants v CROSS JOIN LATERAL jsonb_array_elements(mt.config->'media_requirements') req WHERE v.product_id=ml.product_id AND COALESCE((req->>'required')::boolean,true) AND NOT EXISTS (SELECT 1 FROM media_assets a WHERE a.variant_id=v.id AND a.view_key=COALESCE(req->>'key','main') AND a.review_status='approved')) THEN 'Needs Images' ELSE 'Ready to Submit' END, updated_at=now() FROM marketplace_templates mt WHERE mt.id=ml.template_id AND ml.workspace_id=$1::uuid AND ml.product_id=ANY($2::uuid[])",
      [member.workspace_id, productIds]
    );
  }

  await writeWorkspaceActivity(member, req.user, status === "approved" ? "product_images_approved" : "product_images_rejected", "media_asset", null, { count: updated.rows.length, review_note: note, assigned: updated.rows.every(row => !!row.product_id) });
  return res.json({ updated: updated.rows.length, assets: updated.rows });
}