import { db, storage } from "hatchable";
import crypto from "node:crypto";
import { Buffer } from "node:buffer";
import { resolveWorkspaceMember, hasFullMarketplaceAccess, canProcessCatalogs, writeWorkspaceActivity } from "lib/workspace.js";

export const access = "user";
export const methods = ["GET", "POST"];

const MAX_BYTES = 12 * 1024 * 1024;
const ALLOWED = new Set(["xlsx", "xlsm", "xls", "csv"]);

export default async function (req, res) {
  const member = await resolveWorkspaceMember(req);
  if (!member) return res.status(403).json({ error: "Workspace access is required." });

  if (req.method === "GET") {
    const runId = String(req.query?.run_id || "");
    if (!runId) return res.status(400).json({ error: "Catalog ID is required." });
    const runResult = await db.query(
      "SELECT id,source_storage_key,source_filename,source_bytes,source_rows,marketplace_keys FROM catalog_runs WHERE id=$1::uuid AND workspace_id=$2::uuid AND ($3::boolean OR marketplace_keys <@ $4::jsonb) LIMIT 1",
      [runId, member.workspace_id, hasFullMarketplaceAccess(member), JSON.stringify(Array.isArray(member.marketplace_keys) ? member.marketplace_keys : [])]
    );
    const run = runResult.rows[0];
    if (!run) return res.status(404).json({ error: "Catalog not found." });
    const versionsResult = await db.query(
      "SELECT id,version_number,file_name,file_bytes,source_rows,version_note,created_by,created_at,storage_key,content_type FROM catalog_versions WHERE workspace_id=$1::uuid AND catalog_run_id=$2::uuid ORDER BY version_number DESC",
      [member.workspace_id, runId]
    );
    if (String(req.query?.download || "") === "1") {
      const latest = versionsResult.rows[0];
      const key = latest?.storage_key || run.source_storage_key;
      if (!key) return res.status(404).json({ error: "No stored workbook is available for this catalog." });
      const stored = await storage.get(key);
      const bytes = stored?.buffer || stored?.data || stored;
      const fileName = latest?.file_name || run.source_filename || "catalog.xlsx";
      const contentType = latest?.content_type || "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
      return res.json({ file_name: fileName, content_type: contentType, file_bytes: latest?.file_bytes || run.source_bytes, base64: Buffer.from(bytes).toString("base64") });
    }
    return res.json({ versions: versionsResult.rows.map(({storage_key,content_type,...row}) => row) });
  }

  if (!canProcessCatalogs(member)) return res.status(403).json({ error: "Your role cannot update catalogs." });
  const runId = String(req.body?.run_id || "");
  const file = (req.files || []).find(item => item.field === "file");
  if (!runId || !file?.buffer?.length) return res.status(400).json({ error: "Choose a catalog and an updated workbook." });
  if (file.buffer.length > MAX_BYTES) return res.status(413).json({ error: "Updated workbook is larger than 12 MB." });
  const fileName = String(file.filename || "catalog-update.xlsx");
  const ext = fileName.split(".").pop().toLowerCase();
  if (!ALLOWED.has(ext)) return res.status(415).json({ error: "Supported formats: XLSX, XLSM, XLS or CSV." });

  const run = await db.query("SELECT id,marketplace_keys FROM catalog_runs WHERE id=$1::uuid AND workspace_id=$2::uuid LIMIT 1", [runId, member.workspace_id]);
  if (!run.rows[0]) return res.status(404).json({ error: "Catalog not found." });
  const keys = Array.isArray(run.rows[0].marketplace_keys) ? run.rows[0].marketplace_keys : [];
  if (!hasFullMarketplaceAccess(member) && keys.some(key => !(member.marketplace_keys || []).includes(key))) return res.status(403).json({ error: "Your account is not assigned to every marketplace in this catalog." });

  const previous = await db.query("SELECT COALESCE(MAX(version_number),0)::int AS current_version FROM catalog_versions WHERE workspace_id=$1::uuid AND catalog_run_id=$2::uuid", [member.workspace_id, runId]);
  const versionNumber = Number(previous.rows[0]?.current_version || 0) + 1;
  const safeName = fileName.replace(/[^a-zA-Z0-9._-]/g, "_").slice(0, 160);
  const mime = file.contentType || (ext === "csv" ? "text/csv" : "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");
  const key = "catalog-versions/" + member.workspace_id + "/" + runId + "/" + versionNumber + "-" + crypto.randomUUID() + "-" + safeName;
  await storage.put(key, file.buffer, mime);
  const inserted = await db.query(
    "INSERT INTO catalog_versions (workspace_id,catalog_run_id,version_number,file_name,storage_key,content_type,file_bytes,source_rows,version_note,created_by) VALUES ($1::uuid,$2::uuid,$3,$4,$5,$6,$7,$8,$9,$10) RETURNING id,version_number,file_name,file_bytes,source_rows,version_note,created_at",
    [member.workspace_id,runId,versionNumber,safeName,key,mime,file.buffer.length,Math.max(0,Number(req.body?.source_rows)||0),String(req.body?.version_note||"Catalog product update").slice(0,240),req.user?.id||null]
  );
  await writeWorkspaceActivity(member,req.user,"catalog_version_uploaded","catalog_run",runId,{version_number:versionNumber,file_name:safeName});
  return res.status(201).json({version:inserted.rows[0]});
}