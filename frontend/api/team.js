import { db, email } from "hatchable";
import {
  resolveWorkspaceMember,
  canManageTeam,
  MARKETPLACE_KEYS,
  TEAM_ROLES,
  writeWorkspaceActivity,
  cleanMarketplaceKeys
} from "lib/workspace.js";

export const access = "user";
export const methods = ["GET", "POST", "PATCH", "DELETE"];

function cleanEmail(value) {
  return String(value || "").trim().toLowerCase().slice(0, 254);
}
function cleanName(value) {
  return String(value || "").trim().slice(0, 100);
}
function canAssignRole(actor, role) {
  if (!TEAM_ROLES.includes(role) || role === "owner") return false;
  return actor.role === "owner" || actor.role === "admin";
}
function validMarketScope(role, keys) {
  if (role === "owner" || role === "admin") return true;
  return keys.length > 0 && keys.every(key => MARKETPLACE_KEYS.includes(key));
}
function absoluteLoginUrl(req) {
  const host = String(req.headers?.["x-forwarded-host"] || req.headers?.host || "catazo.hatchable.site").split(",")[0].trim();
  return "https://" + host + "/login";
}

export default async function (req, res) {
  const actor = await resolveWorkspaceMember(req);
  if (!actor || !canManageTeam(actor)) return res.status(403).json({ error: "Only Admin / Owners can manage teammates." });

  if (req.method === "GET") {
    const result = await db.query(
      "SELECT id, email, full_name, role, marketplace_keys, status, invited_by, created_at, joined_at, updated_at FROM workspace_members WHERE workspace_id = $1::uuid ORDER BY CASE status WHEN 'active' THEN 0 WHEN 'pending' THEN 1 ELSE 2 END, lower(full_name), lower(email)",
      [actor.workspace_id]
    );
    return res.json({ members: result.rows });
  }

  if (req.method === "POST") {
    const inviteEmail = cleanEmail(req.body?.email);
    const fullName = cleanName(req.body?.full_name);
    const role = String(req.body?.role || "marketplace_manager");
    const keys = cleanMarketplaceKeys(req.body?.marketplace_keys);
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(inviteEmail)) return res.status(400).json({ error: "Enter a valid teammate email address." });
    if (!canAssignRole(actor, role)) return res.status(403).json({ error: "You cannot assign that role." });
    if (!validMarketScope(role, keys)) return res.status(400).json({ error: "Assign at least one marketplace to this role." });

    const existing = await db.query(
      "SELECT id, status FROM workspace_members WHERE workspace_id = $1::uuid AND lower(email) = lower($2) LIMIT 1",
      [actor.workspace_id, inviteEmail]
    );
    if (existing.rows[0]?.status === "active") return res.status(409).json({ error: "This email is already an active teammate." });

    let saved;
    if (existing.rows[0]) {
      saved = await db.query(
        "UPDATE workspace_members SET user_id = NULL, full_name = $3, role = $4, marketplace_keys = $5::jsonb, status = 'pending', invited_by = $6, updated_at = now() WHERE id = $1::uuid AND workspace_id = $2::uuid RETURNING id, email, full_name, role, marketplace_keys, status, created_at, joined_at",
        [existing.rows[0].id, actor.workspace_id, fullName, role, keys, req.user.email]
      );
    } else {
      saved = await db.query(
        "INSERT INTO workspace_members (workspace_id, email, full_name, role, marketplace_keys, status, invited_by) VALUES ($1::uuid,$2,$3,$4,$5::jsonb,'pending',$6) RETURNING id, email, full_name, role, marketplace_keys, status, created_at, joined_at",
        [actor.workspace_id, inviteEmail, fullName, role, keys, req.user.email]
      );
    }
    const row = saved.rows[0];
    await writeWorkspaceActivity(actor, req.user, "teammate_invited", "teammate", row.id, {
      email: inviteEmail, role, marketplace_keys: keys
    });

    const loginUrl = absoluteLoginUrl(req);
    let emailSent = false;
    try {
      await email.send({
        to: inviteEmail,
        subject: "You've been invited to Email Fashion",
        text: "You've been invited to join the Email Fashion catalog workspace. Open " + loginUrl + " and sign in using this email address.",
        html: "<p>You've been invited to join the <strong>Email Fashion</strong> catalog workspace.</p><p><a href=\"" + loginUrl + "\">Open Email Fashion</a> and sign in using this email address.</p>"
      });
      emailSent = true;
    } catch (_) {
      emailSent = false;
    }

    return res.status(201).json({
      member: row,
      email_sent: emailSent,
      invite_url: loginUrl,
      message: emailSent ? "Invitation email sent." : "Invitation created. Share the sign-in link with your teammate."
    });
  }

  const targetId = String(req.body?.id || "");
  if (!targetId) return res.status(400).json({ error: "A teammate ID is required." });
  const found = await db.query(
    "SELECT id, email, role, status FROM workspace_members WHERE id = $1::uuid AND workspace_id = $2::uuid LIMIT 1",
    [targetId, actor.workspace_id]
  );
  const target = found.rows[0];
  if (!target) return res.status(404).json({ error: "Teammate not found." });
  if (target.role === "owner") return res.status(403).json({ error: "The workspace Owner cannot be changed or deactivated." });

  if (req.method === "PATCH") {
    const role = String(req.body?.role || target.role);
    const keys = req.body?.marketplace_keys === undefined ? [] : cleanMarketplaceKeys(req.body.marketplace_keys);
    const fullName = req.body?.full_name === undefined ? null : cleanName(req.body.full_name);
    if (!canAssignRole(actor, role, target.role)) return res.status(403).json({ error: "You cannot assign that role." });
    if (!validMarketScope(role, keys)) return res.status(400).json({ error: "Assign at least one marketplace to this role." });
    const updated = await db.query(
      "UPDATE workspace_members SET role = $3, marketplace_keys = $4::jsonb, full_name = COALESCE($5, full_name), updated_at = now() WHERE id = $1::uuid AND workspace_id = $2::uuid RETURNING id, email, full_name, role, marketplace_keys, status, created_at, joined_at",
      [targetId, actor.workspace_id, role, keys, fullName]
    );
    await writeWorkspaceActivity(actor, req.user, "teammate_permissions_updated", "teammate", targetId, {
      email: target.email, role, marketplace_keys: keys
    });
    return res.json({ member: updated.rows[0] });
  }

  if (req.method === "DELETE") {
    const updated = await db.query(
      "UPDATE workspace_members SET status = 'suspended', updated_at = now() WHERE id = $1::uuid AND workspace_id = $2::uuid RETURNING id, email, full_name, role, marketplace_keys, status, created_at, joined_at",
      [targetId, actor.workspace_id]
    );
    await writeWorkspaceActivity(actor, req.user, target.status === "pending" ? "teammate_invite_cancelled" : "teammate_deactivated", "teammate", targetId, { email: target.email });
    return res.json({ member: updated.rows[0] });
  }

  return res.status(405).json({ error: "Method not allowed." });
}