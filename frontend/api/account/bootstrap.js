import { db, admin } from "hatchable";

export const access = "admin";
export const methods = ["POST"];

export default async function (req, res) {
  const existing = await db.query(
    "SELECT id, name, owner_email FROM workspaces WHERE workspace_key = 'primary' LIMIT 1"
  );
  if (existing.rows[0]) return res.json({ ready: true });

  const owner = await admin.profile(req);
  if (!owner?.email) return res.status(403).json({ error: "Workspace setup is available to the workspace owner only." });

  const email = String(owner.email).trim().toLowerCase();
  const created = await db.query(
    "INSERT INTO workspaces (workspace_key, name, owner_email) VALUES ('primary', 'Email Fashion', $1) ON CONFLICT (workspace_key) DO NOTHING RETURNING id, name, owner_email",
    [email]
  );
  const workspaceResult = created.rows[0]
    ? created
    : await db.query("SELECT id, name, owner_email FROM workspaces WHERE workspace_key = 'primary' LIMIT 1");
  const workspace = workspaceResult.rows[0];
  if (!workspace) return res.status(500).json({ error: "Could not initialize the workspace." });

  await db.query(
    "INSERT INTO workspace_members (workspace_id, email, full_name, role, marketplace_keys, status) VALUES ($1::uuid,$2,$3,'owner','[]'::jsonb,'pending') ON CONFLICT (workspace_id, email) DO NOTHING",
    [workspace.id, email, owner.handle || "Workspace owner"]
  );
  await db.query(
    "UPDATE catalog_runs SET workspace_id = $1::uuid WHERE workspace_id IS NULL",
    [workspace.id]
  );
  await db.query(
    "UPDATE marketplace_templates SET workspace_id = $1::uuid WHERE workspace_id IS NULL",
    [workspace.id]
  );
  await db.query(
    "INSERT INTO workspace_activity (workspace_id, actor_email, actor_name, action, entity_type, details) VALUES ($1::uuid,$2,$3,'workspace_initialized','workspace',$4::jsonb)",
    [workspace.id, email, owner.handle || email, { workspace: workspace.name }]
  );

  return res.status(201).json({ ready: true, setup_required: true, workspace });
}