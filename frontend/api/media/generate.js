import { ai, db, storage } from "hatchable";
import crypto from "node:crypto";
import { Buffer } from "node:buffer";
import { resolveWorkspaceMember, hasFullMarketplaceAccess, canProcessCatalogs, writeWorkspaceActivity } from "lib/workspace.js";

export const access = "user";
export const methods = ["POST"];

const VIEWS = new Set(["side", "back", "detail", "lifestyle", "closeup", "alternate_1", "alternate_2", "front"]);
function blockedHost(host) {
  const value = String(host || "").toLowerCase().replace(/^\[|\]$/g, "");
  return !value.includes(".") || value === "localhost" || value.endsWith(".local") || value.endsWith(".internal") ||
    value.includes(":") || /^\d{1,3}(\.\d{1,3}){3}$/.test(value) || value === "metadata.google.internal";
}

export default async function (req, res) {
  const member = await resolveWorkspaceMember(req);
  if (!member) return res.status(403).json({ error: "Workspace access is required." });
  if (!canProcessCatalogs(member)) return res.status(403).json({ error: "Your role cannot generate product images." });

  const assetId = String(req.body?.asset_id || "");
  const viewKey = String(req.body?.view_key || "");
  if (!assetId || !VIEWS.has(viewKey)) return res.status(400).json({ error: "Choose a source image and a supported view." });
  const full = hasFullMarketplaceAccess(member);
  const found = await db.query(
    "SELECT a.id, a.source_url, a.storage_key, a.product_id, a.variant_id, a.source_run_id, a.marketplace_key, a.asset_name, p.title, p.product_key, v.sku FROM media_assets a LEFT JOIN products p ON p.id = a.product_id AND p.workspace_id = a.workspace_id LEFT JOIN product_variants v ON v.id = a.variant_id AND v.workspace_id = a.workspace_id WHERE a.id = $1::uuid AND a.workspace_id = $2::uuid AND ($3::boolean OR a.marketplace_key = ANY($4::text[]) OR EXISTS (SELECT 1 FROM marketplace_listings ml WHERE ml.workspace_id = a.workspace_id AND ml.product_id = a.product_id AND ml.marketplace_key = ANY($4::text[]))) LIMIT 1",
    [assetId, member.workspace_id, full, Array.isArray(member.marketplace_keys) ? member.marketplace_keys : []]
  );
  const source = found.rows[0];
  if (!source) return res.status(404).json({ error: "Source image not found." });

  let sourceBytes, mimeType;
  try {
    if (source.storage_key) {
      const stored = await storage.get(source.storage_key);
      sourceBytes = stored?.buffer || stored?.data || stored;
      mimeType = stored?.contentType || stored?.content_type || "image/png";
    } else {
      const target = new URL(source.source_url);
      if (target.protocol !== "https:" || target.username || target.password || (target.port && target.port !== "443") || blockedHost(target.hostname)) return res.status(400).json({ error: "Only public HTTPS source images can be used." });
      const response = await fetch(target.toString(), { redirect: "manual", signal: AbortSignal.timeout(18000) });
      if (!response.ok || (response.status >= 300 && response.status < 400)) return res.status(422).json({ error: "The original image could not be fetched. Check its URL and try again." });
      mimeType = String(response.headers.get("content-type") || "").split(";")[0].trim().toLowerCase();
      if (!["image/jpeg","image/png","image/webp"].includes(mimeType)) return res.status(415).json({ error: "The source URL did not return a supported image." });
      const bytes = new Uint8Array(await response.arrayBuffer());
      if (!bytes.length || bytes.length > 8 * 1024 * 1024) return res.status(413).json({ error: "Source image must be smaller than 8 MB." });
      sourceBytes = bytes;
    }
  } catch (error) {
    return res.status(422).json({ error: "Could not load the source image. " + String(error?.message || "").slice(0,180) });
  }

  const subject = source.title || source.asset_name || source.sku || "the product shown in the supplied reference image";
  const prompt = String(req.body?.prompt || "").trim().slice(0,1200) ||
    "Create a suggested " + viewKey.replace(/_/g," ") + " product image for " + subject + ". Preserve the observable design, material, colour, shape, stitching, labels and proportions from the reference. Do not add logos, features or details not supported by the reference. If this view cannot be reliably inferred from the supplied photograph, make the uncertainty visually conservative rather than inventing product facts. Clean professional e-commerce photography, neutral white background, no text, no watermark. This is a draft for human review, not an authoritative product photograph.";
  const base64 = Buffer.from(sourceBytes).toString("base64");
  let result;
  try {
    result = await ai.fetch({
      provider: "google",
      path: "/v1beta/models/gemini-2.5-flash-image:generateContent",
      body: { contents: [{ parts: [{ text: prompt }, { inlineData: { mimeType: mimeType || "image/jpeg", data: base64 } }] }], generationConfig: { responseModalities: ["IMAGE"], imageConfig: { aspectRatio: "1:1" } } },
      purpose: "generate-image",
      timeoutMs: 50000
    });
  } catch (error) {
    return res.status(502).json({ error: "Could not reach Google AI image generation. " + String(error?.message || "").slice(0,160) });
  }
  if (!result.ok) {
    if (result.status === 412) return res.status(424).json({ error: "Google AI image generation is not configured yet. Add a Google AI key in the Catazo project Setup page to enable it." });
    return res.status(502).json({ error: "Image generation failed. Check the Google AI provider setup and try again.", provider_status: result.status });
  }

  const payload = await result.json();
  const imagePart = payload?.candidates?.[0]?.content?.parts?.find(part => part.inlineData?.data);
  if (!imagePart?.inlineData?.data) return res.status(502).json({ error: "The image model did not return an image. Try a different source or prompt." });

  const outMime = String(imagePart.inlineData.mimeType || "image/png");
  const extension = outMime.includes("jpeg") ? "jpg" : outMime.includes("webp") ? "webp" : "png";
  const bytes = Buffer.from(imagePart.inlineData.data, "base64");
  const key = "media-generated/" + member.workspace_id + "/" + (source.product_id || "unassigned") + "/" + crypto.randomUUID() + "." + extension;
  await storage.put(key, bytes, outMime);
  const inserted = await db.query(
    "INSERT INTO media_assets (workspace_id, product_id, variant_id, source_run_id, parent_asset_id, source_url, storage_key, view_key, asset_type, review_status, generation_prompt, mime_type, marketplace_key, asset_name, created_by) VALUES ($1::uuid,$2::uuid,$3::uuid,$4::uuid,$5::uuid,$6,$7,$8,'ai_generated','pending_review',$9,$10,$11,$12,$13) RETURNING id, product_id, variant_id, source_run_id, parent_asset_id, source_url, storage_key, view_key, asset_type, review_status, generation_prompt, mime_type, marketplace_key, asset_name, created_at",
    [member.workspace_id, source.product_id, source.variant_id, source.source_run_id, source.id, source.source_url || "", key, viewKey, prompt, outMime, source.marketplace_key || null, viewKey.replace(/_/g," ") + " image", req.user?.id || null]
  );
  const asset = inserted.rows[0];
  asset.product_key = source.product_key;
  asset.title = source.title;
  asset.sku = source.sku;
  asset.asset_url = await storage.urlPermanent(key);
  if (source.product_id) await db.query("UPDATE marketplace_listings SET listing_status = 'Image Review', updated_at = now() WHERE workspace_id = $1::uuid AND product_id = $2::uuid", [member.workspace_id, source.product_id]);
  await writeWorkspaceActivity(member, req.user, "product_image_generated", "media_asset", asset.id, { view_key: viewKey, asset_type: "ai_generated", unassigned: !source.product_id });
  return res.status(201).json({ asset, note: "Generated image is pending human review and cannot be used until approved." });
}