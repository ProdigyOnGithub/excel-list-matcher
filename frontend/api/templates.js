import { db, storage } from "hatchable";
import crypto from "node:crypto";
import {
  resolveWorkspaceMember,
  hasFullMarketplaceAccess,
  canAccessMarketplace,
  canManageTemplates,
  writeWorkspaceActivity
} from "lib/workspace.js";

export const access = "user";
export const methods = ["GET", "POST"];

const MAX_BYTES = 12 * 1024 * 1024;
const EXTENSIONS = new Set(["xlsx", "xlsm", "csv"]);

function clean(value, fallback, max = 120) {
  return String(value || fallback).trim().slice(0, max);
}

export default async function (req, res) {
  const member = await resolveWorkspaceMember(req);
  if (!member) return res.status(403).json({ error: "Workspace access is required." });

  if (req.method === "GET") {
    const fullAccess = hasFullMarketplaceAccess(member);
    const result = await db.query(
      "SELECT id, marketplace_key, marketplace_label, category, template_name, file_name, file_bytes, header_row, data_start_row, sheet_name, config, active, created_at FROM marketplace_templates WHERE workspace_id = $1::uuid AND active = true AND ($2::boolean OR marketplace_key = ANY($3::text[])) ORDER BY marketplace_label, category, created_at DESC",
      [member.workspace_id, fullAccess, Array.isArray(member.marketplace_keys) ? member.marketplace_keys : []]
    );
    return res.json({ templates: result.rows });
  }

  if (!canManageTemplates(member)) return res.status(403).json({ error: "Your role cannot add marketplace templates." });

  const file = (req.files || []).find((item) => item.field === "file");
  if (!file) return res.status(400).json({ error: "Choose a marketplace template file first." });
  if (!file.buffer || !file.buffer.length) return res.status(400).json({ error: "The uploaded template is empty." });
  if (file.buffer.length > MAX_BYTES) return res.status(413).json({ error: "Template is larger than the 20 MB limit." });

  const original = String(file.filename || "template.xlsx");
  const ext = original.split(".").pop().toLowerCase();
  if (!EXTENSIONS.has(ext)) return res.status(415).json({ error: "Supported formats are .xlsx, .xlsm and .csv." });

  const marketplaceKey = clean(req.body?.marketplace_key, "").toLowerCase().replace(/[^a-z0-9_-]/g, "");
  const marketplaceLabel = clean(req.body?.marketplace_label, marketplaceKey || "Marketplace");
  const category = clean(req.body?.category, "General");
  const templateName = clean(req.body?.template_name, marketplaceLabel + " " + category);
  const headerRow = Math.max(1, Math.min(100, Number(req.body?.header_row) || 1));
  const dataStartRow = Math.max(headerRow + 1, Math.min(200, Number(req.body?.data_start_row) || headerRow + 1));
  const safeName = original.replace(/[^a-zA-Z0-9._-]/g, "_").slice(0, 160);
  if (!marketplaceKey) return res.status(400).json({ error: "Marketplace is required." });
  if (!canAccessMarketplace(member, marketplaceKey)) return res.status(403).json({ error: "Your account is not assigned to this marketplace." });

  const mime = ext === "csv" ? "text/csv" : (ext === "xlsm" ? "application/vnd.ms-excel.sheet.macroEnabled.12" : "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");
  const sheetName = clean(req.body?.sheet_name, "", 120) || null;
  const key = "templates/" + marketplaceKey + "/" + crypto.randomUUID() + "/" + safeName;
  await storage.put(key, file.buffer, mime);

  const inserted = await db.query(
    "INSERT INTO marketplace_templates (workspace_id, marketplace_key, marketplace_label, category, template_name, file_name, storage_key, content_type, file_bytes, header_row, data_start_row, sheet_name, created_by) VALUES ($1::uuid,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13) RETURNING id, marketplace_key, marketplace_label, category, template_name, file_name, file_bytes, header_row, data_start_row, sheet_name, active, created_at",
    [member.workspace_id, marketplaceKey, marketplaceLabel, category, templateName, safeName, key, mime, file.buffer.length, headerRow, dataStartRow, sheetName, req.user.id]
  );
  await writeWorkspaceActivity(member, req.user, "marketplace_template_added", "marketplace_template", inserted.rows[0].id, {
    marketplace_key: marketplaceKey, category, template_name: templateName
  });
  return res.status(201).json({ template: inserted.rows[0] });
}