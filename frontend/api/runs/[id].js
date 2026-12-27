import { db } from "hatchable";
import {
  resolveWorkspaceMember,
  hasFullMarketplaceAccess,
  canProcessCatalogs,
  writeWorkspaceActivity
} from "lib/workspace.js";

export const access = "user";
export const methods = ["GET", "PUT"];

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
  const fullAccess = hasFullMarketplaceAccess(member);
  const found = await db.query(
    "SELECT id, catalog_name, input_type, catalog_status, destination_status, source_filename, source_bytes, source_sheet, source_headers, marketplace_keys, source_rows, status, ready_count, review_count, error_count, output_manifest, created_at, updated_at FROM catalog_runs WHERE id = $1::uuid AND workspace_id = $2::uuid AND ($3::boolean OR $4::jsonb @> marketplace_keys) LIMIT 1",
    [id, member.workspace_id, fullAccess, JSON.stringify(Array.isArray(member.marketplace_keys) ? member.marketplace_keys : [])]
  );
  const row = found.rows[0];
  if (!row) return res.status(404).json({ error: "Run not found." });

  if (req.method === "GET") return res.json({ run: row });
  if (!canProcessCatalogs(member)) return res.status(403).json({ error: "Your role cannot update catalog runs." });

  const status = String(req.body?.status || "processed").slice(0, 32);
  const ready = Math.max(0, Number(req.body?.ready_count) || 0);
  const review = Math.max(0, Number(req.body?.review_count) || 0);
  const errors = Math.max(0, Number(req.body?.error_count) || 0);
  const manifest = parseJson(req.body?.output_manifest, []);
  const allowedCatalogStatuses = ["Draft", "Processing", "Needs Attention", "Ready to Publish", "In Catazo", "Publishing", "Submitted", "Published", "Partially Published"];
  const catalogStatus = req.body?.catalog_status === undefined ? row.catalog_status : String(req.body.catalog_status);
  if (!allowedCatalogStatuses.includes(catalogStatus)) return res.status(400).json({ error: "Invalid catalog status." });
  const destinationStatus = req.body?.destination_status === undefined
    ? row.destination_status
    : parseJson(req.body.destination_status, {});
  if (!destinationStatus || typeof destinationStatus !== "object" || Array.isArray(destinationStatus)) {
    return res.status(400).json({ error: "Destination status must be an object keyed by marketplace." });
  }
  const updated = await db.query(
    "UPDATE catalog_runs SET status = $2, ready_count = $3, review_count = $4, error_count = $5, output_manifest = $6::jsonb, catalog_status = $7, destination_status = $8::jsonb, updated_at = now() WHERE id = $1::uuid AND workspace_id = $9::uuid RETURNING id, catalog_name, input_type, catalog_status, destination_status, status, ready_count, review_count, error_count, output_manifest, updated_at",
    [id, status, ready, review, errors, JSON.stringify(manifest), catalogStatus, JSON.stringify(destinationStatus), member.workspace_id]
  );
  if (!updated.rows[0]) return res.status(404).json({ error: "Run not found." });
  await writeWorkspaceActivity(member, req.user, status === "completed" ? "catalog_export_completed" : "catalog_run_updated", "catalog_run", id, {
    catalog_name: row.catalog_name, source_filename: row.source_filename, status, catalog_status: catalogStatus, ready_count: ready, error_count: errors
  });
  return res.json({ run: updated.rows[0] });
}