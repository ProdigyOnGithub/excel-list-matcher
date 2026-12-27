import { db, storage } from "hatchable";
import {
  resolveWorkspaceMember,
  canAccessMarketplace,
  canManageTemplates,
  writeWorkspaceActivity
} from "lib/workspace.js";

export const access = "user";
export const methods = ["GET", "PUT", "DELETE"];

function parseJson(value, fallback) {
  if (value && typeof value === "object") return value;
  if (typeof value === "string") {
    try { return JSON.parse(value); } catch (_) { return fallback; }
  }
  return fallback;
}

export default async function (req, res) {
  const member = await resolveWorkspaceMember(req);
  if (!member) return res.status(403).json({ error: "Workspace access is required." });
  const id = String(req.params.id || "");
  const found = await db.query(
    "SELECT * FROM marketplace_templates WHERE id = $1::uuid AND workspace_id = $2::uuid AND active = true LIMIT 1",
    [id, member.workspace_id]
  );
  const row = found.rows[0];
  if (!row || !canAccessMarketplace(member, row.marketplace_key)) return res.status(404).json({ error: "Template not found." });

  if (req.method === "GET") {
    const file = await storage.get(row.storage_key);
    await writeWorkspaceActivity(member, req.user, "marketplace_template_downloaded", "marketplace_template", id, {
      marketplace_key: row.marketplace_key, template_name: row.template_name
    });
    res.setHeader("Content-Type", row.content_type || "application/octet-stream");
    res.setHeader("Content-Disposition", 'attachment; filename="' + String(row.file_name).replace(/["\\r\\n]/g, "_") + '"');
    res.setHeader("Cache-Control", "private, no-store");
    return res.send(file.buffer);
  }

  if (!canManageTemplates(member)) return res.status(403).json({ error: "Your role cannot change marketplace templates." });

  if (req.method === "DELETE") {
    await db.query(
      "UPDATE marketplace_templates SET active = false WHERE id = $1::uuid AND workspace_id = $2::uuid",
      [id, member.workspace_id]
    );
    await writeWorkspaceActivity(member, req.user, "marketplace_template_removed", "marketplace_template", id, {
      marketplace_key: row.marketplace_key, template_name: row.template_name
    });
    return res.json({ deleted: true, id });
  }

  const config = parseJson(req.body?.config, {});
  const headerRow = Math.max(1, Math.min(100, Number(req.body?.header_row) || row.header_row));
  const dataStartRow = Math.max(headerRow + 1, Math.min(200, Number(req.body?.data_start_row) || row.data_start_row));
  const sheetName = req.body?.sheet_name === undefined ? row.sheet_name : String(req.body.sheet_name || "").slice(0, 120);
  const category = req.body?.category === undefined ? row.category : String(req.body.category || "General").slice(0, 120);
  const templateName = req.body?.template_name === undefined ? row.template_name : String(req.body.template_name || row.template_name).slice(0, 160);

  const updated = await db.query(
    "UPDATE marketplace_templates SET config = $2::jsonb, header_row = $3, data_start_row = $4, sheet_name = $5, category = $6, template_name = $7 WHERE id = $1::uuid AND workspace_id = $8::uuid RETURNING id, marketplace_key, marketplace_label, category, template_name, file_name, file_bytes, header_row, data_start_row, sheet_name, config, active, created_at",
    [id, config, headerRow, dataStartRow, sheetName, category, templateName, member.workspace_id]
  );
  await writeWorkspaceActivity(member, req.user, "marketplace_template_updated", "marketplace_template", id, {
    marketplace_key: row.marketplace_key, template_name: templateName
  });
  return res.json({ template: updated.rows[0] });
}