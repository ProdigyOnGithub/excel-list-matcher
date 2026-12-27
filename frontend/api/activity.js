import { db } from "hatchable";
import {
  resolveWorkspaceMember,
  hasFullMarketplaceAccess,
  writeWorkspaceActivity
} from "lib/workspace.js";

export const access = "user";
export const methods = ["GET", "POST"];

export default async function (req, res) {
  const member = await resolveWorkspaceMember(req);
  if (!member) return res.status(403).json({ error: "Workspace access is required." });

  if (req.method === "GET") {
    const fullFeed = member.role === "owner" || member.role === "admin";
    const result = fullFeed
      ? await db.query(
          "SELECT id, actor_email, actor_name, action, entity_type, entity_id, details, created_at FROM workspace_activity WHERE workspace_id = $1::uuid ORDER BY created_at DESC LIMIT 200",
          [member.workspace_id]
        )
      : await db.query(
          "SELECT id, actor_email, actor_name, action, entity_type, entity_id, details, created_at FROM workspace_activity WHERE workspace_id = $1::uuid AND actor_user_id = $2 ORDER BY created_at DESC LIMIT 100",
          [member.workspace_id, req.user.id]
        );
    return res.json({ activities: result.rows, scope: fullFeed ? "workspace" : "personal" });
  }

  const action = String(req.body?.action || "");
  const id = String(req.body?.entity_id || "");
  if (action !== "catalog_export_downloaded" || !id) {
    return res.status(400).json({ error: "Unsupported activity event." });
  }
  const fullAccess = hasFullMarketplaceAccess(member);
  const found = await db.query(
    "SELECT id, source_filename, marketplace_keys FROM catalog_runs WHERE id = $1::uuid AND workspace_id = $2::uuid AND ($3::boolean OR $4::jsonb @> marketplace_keys) LIMIT 1",
    [id, member.workspace_id, fullAccess, JSON.stringify(Array.isArray(member.marketplace_keys) ? member.marketplace_keys : [])]
  );
  const run = found.rows[0];
  if (!run) return res.status(404).json({ error: "Catalog run not found." });

  await writeWorkspaceActivity(member, req.user, "catalog_export_downloaded", "catalog_run", id, {
    source_filename: run.source_filename,
    marketplace_keys: run.marketplace_keys
  });
  return res.json({ ok: true });
}