import { resolveWorkspaceMember } from "lib/workspace.js";

export const access = "user";
export const methods = ["GET"];

export default async function (req, res) {
  const member = await resolveWorkspaceMember(req);
  if (!member) {
    return res.status(403).json({ error: "This email does not have access to the Email Fashion workspace. Ask the workspace owner to invite you." });
  }

  return res.json({
    workspace: { id: member.workspace_id, name: member.workspace_name },
    member: {
      id: member.id,
      email: member.email,
      name: member.full_name || req.user.name || member.email,
      role: member.role,
      marketplace_keys: Array.isArray(member.marketplace_keys) ? member.marketplace_keys : [],
      status: member.status
    }
  });
}