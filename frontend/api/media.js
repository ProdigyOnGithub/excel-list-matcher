import { db, storage } from "hatchable";
import { resolveWorkspaceMember, hasFullMarketplaceAccess } from "lib/workspace.js";

export const access = "user";
export const methods = ["GET"];

export default async function (req, res) {
  const member = await resolveWorkspaceMember(req);
  if (!member) return res.status(403).json({ error: "Workspace access is required." });
  const full = hasFullMarketplaceAccess(member);
  const markets = Array.isArray(member.marketplace_keys) ? member.marketplace_keys : [];
  const visible = "( $2::boolean OR (a.product_id IS NULL AND a.marketplace_key IS NULL) OR a.marketplace_key = ANY($3::text[]) OR EXISTS (SELECT 1 FROM marketplace_listings ml WHERE ml.workspace_id = a.workspace_id AND ml.product_id = a.product_id AND ml.marketplace_key = ANY($3::text[])) )";
  if (String(req.query?.summary || "") === "1") {
    const from = String(req.query?.date_from || "2000-01-01");
    const to = String(req.query?.date_to || new Date().toISOString().slice(0,10));
    if (!/^\d{4}-\d{2}-\d{2}$/.test(from) || !/^\d{4}-\d{2}-\d{2}$/.test(to) || from > to) {
      return res.status(400).json({ error: "Choose a valid overview date range." });
    }
    const spanDays = Math.max(1, Math.ceil((Date.parse(to + "T00:00:00Z") - Date.parse(from + "T00:00:00Z")) / 86400000) + 1);
    const bucket = spanDays <= 45 ? "day" : spanDays <= 180 ? "week" : "month";
    const params = [member.workspace_id, full, markets, from, to, bucket];
    const base = `WITH filtered AS (
      SELECT a.created_at,
        COALESCE(a.marketplace_key, (
          SELECT MIN(ml.marketplace_key) FROM marketplace_listings ml
          WHERE ml.workspace_id=a.workspace_id AND ml.product_id=a.product_id
        ), 'unassigned') AS marketplace_key
      FROM media_assets a
      WHERE a.workspace_id=$1::uuid AND a.asset_type='ai_generated'
        AND a.created_at >= ($4::date::timestamp AT TIME ZONE 'Asia/Kolkata') AND a.created_at < (($5::date + INTERVAL '1 day')::timestamp AT TIME ZONE 'Asia/Kolkata')
        AND ${visible}
    ) `;
    const [totals, marketplaces, timeline] = await Promise.all([
      db.query(base + `SELECT COUNT(*)::int AS generated FROM filtered`, params.slice(0,5)),
      db.query(base + `SELECT marketplace_key, COUNT(*)::int AS generated
        FROM filtered GROUP BY marketplace_key ORDER BY generated DESC`, params.slice(0,5)),
      db.query(base + `SELECT date_trunc($6::text,created_at AT TIME ZONE 'Asia/Kolkata')::date::text AS period, marketplace_key, COUNT(*)::int AS generated
        FROM filtered GROUP BY 1,2 ORDER BY 1,2`, params)
    ]);
    return res.json({
      stats: totals.rows[0] || { generated: 0 },
      marketplaces: marketplaces.rows,
      timeline: timeline.rows,
      bucket,
      date_from: from,
      date_to: to
    });
  }

  const runId = String(req.query?.run_id || "");
  const productId = String(req.query?.product_id || "");
  const unassigned = String(req.query?.unassigned || "") === "1";
  const result = await db.query(
    "SELECT a.id, a.product_id, a.variant_id, a.source_run_id, a.parent_asset_id, a.source_url, a.storage_key, a.view_key, a.asset_type, a.review_status, a.generation_prompt, a.mime_type, a.review_note, a.approved_at, a.asset_name, a.marketplace_key, a.created_at, p.product_key, p.title, v.sku, r.catalog_name FROM media_assets a LEFT JOIN products p ON p.id = a.product_id AND p.workspace_id = a.workspace_id LEFT JOIN product_variants v ON v.id = a.variant_id AND v.workspace_id = a.workspace_id LEFT JOIN catalog_runs r ON r.id = a.source_run_id AND r.workspace_id = a.workspace_id WHERE a.workspace_id = $1::uuid AND ($4 = '' OR a.source_run_id::text = $4) AND ($5 = '' OR a.product_id::text = $5) AND (NOT $6::boolean OR a.product_id IS NULL) AND " + visible + " ORDER BY a.created_at DESC LIMIT 1500",
    [member.workspace_id, full, markets, runId, productId, unassigned]
  );
  const assets = await Promise.all(result.rows.map(async row => {
    let url = row.source_url;
    if (row.storage_key) {
      try { url = await storage.urlPermanent(row.storage_key); }
      catch (_) { try { url = await storage.url(row.storage_key); } catch (_) {} }
    }
    return { ...row, asset_url: url || "" };
  }));
  return res.json({ assets });
}