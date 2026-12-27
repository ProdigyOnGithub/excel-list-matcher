import { db } from "hatchable";

export const MARKETPLACE_KEYS = ["myntra", "amazon", "flipkart", "nykaa", "ajio", "meesho"];
export const TEAM_ROLES = ["owner", "admin", "marketplace_manager", "reviewer"];

export async function resolveWorkspaceMember(req) {
  const user = req.user;
  if (!user?.id || !user?.email) return null;

  const active = await db.query(
    "SELECT m.id, m.workspace_id, m.user_id, m.email, m.full_name, m.role, m.marketplace_keys, m.status, w.name AS workspace_name, w.owner_email FROM workspace_members m JOIN workspaces w ON w.id = m.workspace_id WHERE m.user_id = $1 AND m.status = 'active' LIMIT 1",
    [user.id]
  );
  if (active.rows[0]) return active.rows[0];

  const pending = await db.query(
    "SELECT m.id, m.workspace_id, m.email, m.full_name, m.role, m.marketplace_keys, w.name AS workspace_name, w.owner_email FROM workspace_members m JOIN workspaces w ON w.id = m.workspace_id WHERE lower(m.email) = lower($1) AND m.status = 'pending' AND m.user_id IS NULL LIMIT 1",
    [user.email]
  );
  if (!pending.rows[0]) return null;

  const invited = pending.rows[0];
  const joined = await db.query(
    "UPDATE workspace_members SET user_id = $1, status = 'active', joined_at = COALESCE(joined_at, now()), updated_at = now() WHERE id = $2::uuid AND status = 'pending' AND user_id IS NULL RETURNING id, workspace_id, user_id, email, full_name, role, marketplace_keys, status",
    [user.id, invited.id]
  );
  if (!joined.rows[0]) return null;

  await db.query(
    "INSERT INTO workspace_activity (workspace_id, actor_user_id, actor_email, actor_name, action, entity_type, entity_id, details) VALUES ($1::uuid,$2,$3,$4,'teammate_joined','teammate',$5,$6::jsonb)",
    [invited.workspace_id, user.id, user.email, user.name || invited.full_name || user.email, invited.id, { role: invited.role }]
  );

  return { ...joined.rows[0], workspace_name: invited.workspace_name, owner_email: invited.owner_email };
}

export function hasFullMarketplaceAccess(member) {
  return !!member && (member.role === "owner" || member.role === "admin");
}

export function canAccessMarketplace(member, marketplaceKey) {
  if (!member || !MARKETPLACE_KEYS.includes(String(marketplaceKey || "").toLowerCase())) return false;
  if (hasFullMarketplaceAccess(member)) return true;
  const keys = Array.isArray(member.marketplace_keys) ? member.marketplace_keys : [];
  return keys.includes(String(marketplaceKey).toLowerCase());
}

export function canProcessCatalogs(member) {
  return !!member && ["owner", "admin", "marketplace_manager"].includes(member.role);
}

export function canManageTemplates(member) {
  return canProcessCatalogs(member);
}

export function canReviewMedia(member) {
  return !!member && ["owner", "admin", "marketplace_manager", "reviewer"].includes(member.role);
}

export function canManageTeam(member) {
  return !!member && ["owner", "admin"].includes(member.role);
}

export async function writeWorkspaceActivity(member, user, action, entityType = "workspace", entityId = null, details = {}) {
  if (!member?.workspace_id || !user?.id) return;
  await db.query(
    "INSERT INTO workspace_activity (workspace_id, actor_user_id, actor_email, actor_name, action, entity_type, entity_id, details) VALUES ($1::uuid,$2,$3,$4,$5,$6,$7,$8::jsonb)",
    [member.workspace_id, user.id, user.email || "", user.name || user.email || "", action, entityType, entityId ? String(entityId) : null, details || {}]
  );
}

export function cleanMarketplaceKeys(value) {
  let keys = value;
  if (typeof keys === "string") {
    try { keys = JSON.parse(keys); } catch (_) { keys = []; }
  }
  if (!Array.isArray(keys)) return [];
  return [...new Set(keys.map(x => String(x || "").trim().toLowerCase()).filter(x => MARKETPLACE_KEYS.includes(x)))];
}