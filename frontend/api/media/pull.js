import { db, storage } from "hatchable";
import crypto from "node:crypto";
import { resolveWorkspaceMember, hasFullMarketplaceAccess, canProcessCatalogs, canAccessMarketplace, writeWorkspaceActivity } from "lib/workspace.js";

export const access = "user";
export const methods = ["POST"];

function blockedHost(host) {
  const value = String(host || "").toLowerCase().replace(/^\[|\]$/g, "");
  return !value.includes(".") || value === "localhost" || value.endsWith(".local") || value.endsWith(".internal") ||
    value.includes(":") || /^\d{1,3}(\.\d{1,3}){3}$/.test(value) || value === "metadata.google.internal";
}

export default async function (req, res) {
  const member = await resolveWorkspaceMember(req);
  if (!member) return res.status(403).json({ error: "Workspace access is required." });
  if (!canProcessCatalogs(member)) return res.status(403).json({ error: "Your role cannot import listing images." });
  const productId = String(req.body?.product_id || "");
  const variantId = String(req.body?.variant_id || "");
  const marketplaceKey = String(req.body?.marketplace_key || "").trim().toLowerCase();
  if (!productId || !variantId || !marketplaceKey) return res.status(400).json({ error: "Choose a marketplace listing and SKU first." });
  if (!canAccessMarketplace(member, marketplaceKey)) return res.status(403).json({ error: "Your account is not assigned to this marketplace." });

  const found = await db.query(
    "SELECT p.id AS product_id,p.source_run_id,p.title,p.product_key,v.id AS variant_id,v.sku,COALESCE(vi.url,ai.source_url) AS source_image_url FROM products p JOIN product_variants v ON v.product_id=p.id AND v.workspace_id=p.workspace_id JOIN marketplace_listings ml ON ml.product_id=p.id AND ml.workspace_id=p.workspace_id LEFT JOIN LATERAL (SELECT kv.value AS url FROM jsonb_each_text(COALESCE(v.variant_data,'{}'::jsonb)) kv WHERE lower(kv.key) ~ '(image|photo|picture|img|media)' AND kv.value ~* '^https://' ORDER BY CASE WHEN lower(kv.key) ~ '(main|primary|front)' THEN 0 ELSE 1 END,kv.key LIMIT 1) vi ON true LEFT JOIN LATERAL (SELECT a.source_url FROM media_assets a WHERE a.workspace_id=v.workspace_id AND a.variant_id=v.id AND a.source_url ~* '^https://' ORDER BY a.created_at DESC LIMIT 1) ai ON true WHERE p.id=$1::uuid AND v.id=$2::uuid AND p.workspace_id=$3::uuid AND ml.marketplace_key=$4 LIMIT 1",
    [productId, variantId, member.workspace_id, marketplaceKey]
  );
  const target = found.rows[0];
  if (!target) return res.status(404).json({ error: "The SKU is not available in the selected marketplace listing." });
  const sourceUrl = String(target.source_image_url || "").trim();
  if (!sourceUrl) return res.status(422).json({ error: "No source image URL is stored against this SKU. Use Upload images instead." });

  const existing = await db.query(
    "SELECT id, storage_key, source_url, view_key, asset_type, review_status, asset_name FROM media_assets WHERE workspace_id=$1::uuid AND variant_id=$2::uuid AND source_url=$3 AND asset_type='original' ORDER BY created_at DESC LIMIT 1",
    [member.workspace_id, variantId, sourceUrl]
  );
  if (existing.rows[0]?.storage_key) {
    const row = existing.rows[0];
    let url = row.source_url;
    try { url = await storage.urlPermanent(row.storage_key); } catch (_) { url = await storage.url(row.storage_key); }
    return res.json({ asset: { ...row, product_id: productId, variant_id: variantId, source_run_id: target.source_run_id, sku: target.sku, title: target.title, asset_url: url }, reused: true });
  }

  let parsed;
  try { parsed = new URL(sourceUrl); } catch (_) { return res.status(422).json({ error: "The stored image URL is invalid." }); }
  if (parsed.protocol !== "https:" || parsed.username || parsed.password || (parsed.port && parsed.port !== "443") || blockedHost(parsed.hostname)) {
    return res.status(400).json({ error: "The stored image URL must be a public HTTPS address." });
  }
  let response;
  try { response = await fetch(parsed.toString(), { redirect: "manual", signal: AbortSignal.timeout(18000) }); }
  catch (error) { return res.status(422).json({ error: "Could not fetch the stored product image. " + String(error?.message || "").slice(0,140) }); }
  if (!response.ok || (response.status >= 300 && response.status < 400)) return res.status(422).json({ error: "The listing image URL could not be fetched. Upload the image manually instead." });
  const mime = String(response.headers.get("content-type") || "").split(";")[0].trim().toLowerCase();
  const extMap = { "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp" };
  if (!extMap[mime]) return res.status(415).json({ error: "The stored URL did not return a JPG, PNG or WebP image." });
  const bytes = new Uint8Array(await response.arrayBuffer());
  if (!bytes.length || bytes.length > 8 * 1024 * 1024) return res.status(413).json({ error: "The listing image must be smaller than 8 MB." });

  const key = "media-originals/" + member.workspace_id + "/" + productId + "/" + crypto.randomUUID() + "." + extMap[mime];
  await storage.put(key, bytes, mime);
  if (existing.rows[0]) {
    const saved = await db.query(
      "UPDATE media_assets SET storage_key=$2,mime_type=$3,marketplace_key=$4,asset_name=COALESCE(asset_name,$5),updated_at=now() WHERE id=$1::uuid AND workspace_id=$6::uuid RETURNING id,product_id,variant_id,source_run_id,source_url,storage_key,view_key,asset_type,review_status,mime_type,marketplace_key,asset_name,created_at",
      [existing.rows[0].id, key, mime, marketplaceKey, target.sku + " · original", member.workspace_id]
    );
    const row = saved.rows[0];
    const asset = { ...row, product_key: target.product_key, title: target.title, sku: target.sku, asset_url: await storage.urlPermanent(key) };
    await writeWorkspaceActivity(member, req.user, "listing_image_pulled", "media_asset", asset.id, { sku: target.sku, marketplace_key: marketplaceKey, source_host: parsed.hostname });
    return res.json({ asset, reused: true });
  }

  const inserted = await db.query(
    "INSERT INTO media_assets (workspace_id,product_id,variant_id,source_run_id,source_url,storage_key,view_key,asset_type,review_status,mime_type,marketplace_key,asset_name,created_by) VALUES ($1::uuid,$2::uuid,$3::uuid,$4::uuid,$5,$6,'main','original','pending_review',$7,$8,$9,$10) RETURNING id,product_id,variant_id,source_run_id,source_url,storage_key,view_key,asset_type,review_status,mime_type,marketplace_key,asset_name,created_at",
    [member.workspace_id, target.product_id, target.variant_id, target.source_run_id, sourceUrl, key, mime, marketplaceKey, target.sku + " · original", req.user?.id || null]
  );
  const asset = { ...inserted.rows[0], product_key: target.product_key, title: target.title, sku: target.sku, asset_url: await storage.urlPermanent(key) };
  await writeWorkspaceActivity(member, req.user, "listing_image_pulled", "media_asset", asset.id, { sku: target.sku, marketplace_key: marketplaceKey, source_host: parsed.hostname });
  return res.status(201).json({ asset, reused: false });
}