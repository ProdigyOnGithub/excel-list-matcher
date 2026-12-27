import { resolveWorkspaceMember } from "lib/workspace.js";

export const access = "user";
export const methods = ["GET"];

function isBlockedHost(host) {
  const h = host.toLowerCase().replace(/^\\[|\\]$/g, "");
  if (!h.includes(".") || h === "localhost" || h.endsWith(".local") || h.endsWith(".internal") || h.endsWith(".test")) return true;
  if (/^\\d{1,3}(\\.\\d{1,3}){3}$/.test(h) || h.includes(":")) return true;
  if (h === "metadata.google.internal" || h === "169.254.169.254") return true;
  return false;
}

export default async function (req, res) {
  const member = await resolveWorkspaceMember(req);
  if (!member) return res.status(403).json({ error: "Workspace access is required." });

  const raw = String(req.query?.url || "");
  if (!raw || raw.length > 2048) return res.status(400).json({ error: "A valid image URL is required." });

  let target;
  try { target = new URL(raw); } catch (_) { return res.status(400).json({ error: "Invalid image URL." }); }
  if (target.protocol !== "https:" || target.username || target.password || (target.port && target.port !== "443") || isBlockedHost(target.hostname)) {
    return res.status(400).json({ error: "Only public HTTPS image URLs are supported." });
  }

  try {
    const response = await fetch(target.toString(), { redirect: "manual", signal: AbortSignal.timeout(18000) });
    if (response.status >= 300 && response.status < 400) return res.status(422).json({ error: "This image URL redirects. Use the final image URL from the source." });
    if (!response.ok) return res.status(422).json({ error: "The image host returned HTTP " + response.status + "." });
    const type = String(response.headers.get("content-type") || "").split(";")[0].trim().toLowerCase();
    if (!type.startsWith("image/")) return res.status(415).json({ error: "The supplied URL did not return an image." });
    const length = Number(response.headers.get("content-length") || 0);
    if (length > 8 * 1024 * 1024) return res.status(413).json({ error: "Image is larger than the 8 MB per-image limit." });
    const bytes = new Uint8Array(await response.arrayBuffer());
    if (!bytes.length || bytes.length > 8 * 1024 * 1024) return res.status(413).json({ error: "Image is empty or larger than 8 MB." });
    res.setHeader("Content-Type", type);
    res.setHeader("Content-Length", String(bytes.length));
    res.setHeader("Cache-Control", "private, max-age=300");
    res.setHeader("X-Content-Type-Options", "nosniff");
    return res.send(bytes);
  } catch (_) {
    return res.status(422).json({ error: "Could not retrieve this image. Check the URL and try again." });
  }
}