import { db, storage } from "hatchable";
import crypto from "node:crypto";
import { resolveWorkspaceMember, hasFullMarketplaceAccess, canProcessCatalogs, canAccessMarketplace, writeWorkspaceActivity } from "lib/workspace.js";

export const access = "user";
export const methods = ["POST"];

const MAX_BYTES = 8 * 1024 * 1024;
const MIME_EXT = { "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp" };

export default async function (req, res) {
  const member = await resolveWorkspaceMember(req);
  if (!member) return res.status(403).json({ error: "Workspace access is required." });
  if (!canProcessCatalogs(member)) return res.status(403).json({ error: "Your role cannot upload product media." });

  const productId = String(req.body?.product_id || "");
  const variantId = String(req.body?.variant_id || "");
  const marketplaceKey = String(req.body?.marketplace_key || "").trim().toLowerCase();
  const suppliedAssetName = String(req.body?.asset_name || "").trim().slice(0,160);
  if (!!productId !== !!variantId) return res.status(400).json({ error: "Both product and SKU are required when linking an upload." });
  if (!productId && !marketplaceKey) return res.status(400).json({ error: "Choose a marketplace for this image upload." });
  if (!productId && !suppliedAssetName) return res.status(400).json({ error: "Enter a name for this image upload." });
  if (marketplaceKey && !canAccessMarketplace(member, marketplaceKey)) return res.status(403).json({ error: "Your account is not assigned to this marketplace." });

  let target = null;
  if (productId) {
    const found = await db.query(
      "SELECT p.id AS product_id, p.source_run_id, p.title, p.product_key, v.id AS variant_id, v.sku, ml.marketplace_key FROM products p JOIN product_variants v ON v.product_id = p.id AND v.workspace_id = p.workspace_id JOIN marketplace_listings ml ON ml.product_id = p.id AND ml.workspace_id = p.workspace_id WHERE p.id = $1::uuid AND v.id = $2::uuid AND p.workspace_id = $3::uuid AND ($4::boolean OR ml.marketplace_key = ANY($5::text[])) AND ($6 = '' OR ml.marketplace_key = $6) LIMIT 1",
      [productId, variantId, member.workspace_id, hasFullMarketplaceAccess(member), Array.isArray(member.marketplace_keys) ? member.marketplace_keys : [], marketplaceKey]
    );
    target = found.rows[0];
    if (!target) return res.status(404).json({ error: "The selected SKU is unavailable in this workspace or marketplace." });
  }

  const files = (req.files || []).filter(item => item.field === "files" || item.field === "file");
  if (!files.length) return res.status(400).json({ error: "Choose one or more product images." });
  if (files.length > 8) return res.status(400).json({ error: "Upload up to 8 source images at a time." });

  const assets = [];
  for (const file of files) {
    const mime = String(file.contentType || "").toLowerCase();
    if (!MIME_EXT[mime]) return res.status(415).json({ error: "Use JPG, PNG or WebP source images." });
    if (!file.buffer?.length || file.buffer.length > MAX_BYTES) return res.status(413).json({ error: "Each image must be smaller than 8 MB." });
    const key = "media-originals/" + member.workspace_id + "/" + (productId || "unassigned") + "/" + crypto.randomUUID() + "." + MIME_EXT[mime];
    await storage.put(key, file.buffer, mime);
    const fileBase = String(file.filename || "Product image").replace(/\.[^.]+$/, "").slice(0,160);
    const assetName = suppliedAssetName ? (files.length > 1 ? suppliedAssetName + " · " + (assets.length + 1) : suppliedAssetName) : fileBase;
    const viewKey = "main";
    const inserted = await db.query(
      "INSERT INTO media_assets (workspace_id, product_id, variant_id, source_run_id, source_url, storage_key, view_key, asset_type, review_status, mime_type, marketplace_key, asset_name, created_by) VALUES ($1::uuid,$2::uuid,$3::uuid,$4::uuid,'',$5,$6,'original','pending_review',$7,$8,$9,$10) RETURNING id, product_id, variant_id, source_run_id, source_url, storage_key, view_key, asset_type, review_status, mime_type, marketplace_key, asset_name, created_at",
      [member.workspace_id, target?.product_id || null, target?.variant_id || null, target?.source_run_id || null, key, viewKey, mime, target?.marketplace_key || marketplaceKey || null, assetName, req.user?.id || null]
    );
    const asset = inserted.rows[0];
    asset.product_key = target?.product_key || null;
    asset.title = target?.title || null;
    asset.sku = target?.sku || null;
    asset.asset_url = await storage.urlPermanent(key);
    assets.push(asset);
  }

  await writeWorkspaceActivity(member, req.user, "product_source_images_uploaded", productId ? "product_variant" : "media_asset", variantId || null, {
    sku: target?.sku || null, marketplace_key: target?.marketplace_key || marketplaceKey || null, uploaded_count: assets.length, unassigned: !productId
  });
  return res.status(201).json({ assets, unassigned: !productId });
}