import { db } from "hatchable";
import { resolveWorkspaceMember, hasFullMarketplaceAccess, canProcessCatalogs, canAccessMarketplace, MARKETPLACE_KEYS, writeWorkspaceActivity } from "lib/workspace.js";

export const access = "user";
export const methods = ["GET", "POST", "DELETE"];

function safeAccount(row) {
  return {
    id: row.id,
    marketplace_key: row.marketplace_key,
    account_name: row.account_name,
    seller_identifier: row.seller_identifier,
    auth_method: row.auth_method,
    setup_status: row.setup_status,
    connection_status: row.connection_status,
    last_verified_at: row.last_verified_at,
    last_error: row.last_error,
    created_at: row.created_at,
    updated_at: row.updated_at
  };
}

export default async function (req, res) {
  const member = await resolveWorkspaceMember(req);
  if (!member) return res.status(403).json({ error: "Workspace access is required." });

  if (req.method === "GET") {
    const full = hasFullMarketplaceAccess(member);
    const result = await db.query(
      "SELECT id, marketplace_key, account_name, seller_identifier, auth_method, setup_status, connection_status, last_verified_at, last_error, created_at, updated_at FROM marketplace_accounts WHERE workspace_id = $1::uuid AND ($2::boolean OR marketplace_key = ANY($3::text[])) ORDER BY marketplace_key, account_name",
      [member.workspace_id, full, Array.isArray(member.marketplace_keys) ? member.marketplace_keys : []]
    );
    return res.json({ accounts: result.rows.map(safeAccount) });
  }

  if (!canProcessCatalogs(member)) return res.status(403).json({ error: "Your role cannot manage seller account setup." });

  if (req.method === "DELETE") {
    const id = String(req.body?.id || req.query?.id || "");
    if (!id) return res.status(400).json({ error: "Choose an account to remove." });
    const deleted = await db.query(
      "DELETE FROM marketplace_accounts WHERE id = $1::uuid AND workspace_id = $2::uuid AND ($3::boolean OR marketplace_key = ANY($4::text[])) RETURNING id, marketplace_key, account_name",
      [id, member.workspace_id, hasFullMarketplaceAccess(member), Array.isArray(member.marketplace_keys) ? member.marketplace_keys : []]
    );
    if (!deleted.rows[0]) return res.status(404).json({ error: "Seller account setup record not found." });
    await writeWorkspaceActivity(member, req.user, "marketplace_account_setup_removed", "marketplace_account", id, { marketplace_key: deleted.rows[0].marketplace_key });
    return res.json({ removed: true });
  }

  const marketplaceKey = String(req.body?.marketplace_key || "").trim().toLowerCase();
  const accountName = String(req.body?.account_name || "").trim().slice(0, 120);
  const sellerIdentifier = String(req.body?.seller_identifier || "").trim().slice(0, 180);
  if (!MARKETPLACE_KEYS.includes(marketplaceKey)) return res.status(400).json({ error: "Choose a supported marketplace." });
  if (!canAccessMarketplace(member, marketplaceKey)) return res.status(403).json({ error: "Your account is not assigned to this marketplace." });
  if (!accountName) return res.status(400).json({ error: "Enter a name for this seller account." });

  const authMethod = marketplaceKey === "amazon" ? "amazon_sp_api_oauth" :
    marketplaceKey === "myntra" ? "myntra_merchant_credentials" :
    marketplaceKey === "flipkart" ? "flipkart_seller_api" : "marketplace_specific_setup";

  const existing = await db.query(
    "SELECT id FROM marketplace_accounts WHERE workspace_id = $1::uuid AND marketplace_key = $2 AND lower(account_name) = lower($3) LIMIT 1",
    [member.workspace_id, marketplaceKey, accountName]
  );

  let row;
  if (existing.rows[0]) {
    const updated = await db.query(
      "UPDATE marketplace_accounts SET seller_identifier = $4, auth_method = $5, setup_status = 'setup_required', connection_status = 'Not connected', last_verified_at = NULL, last_error = NULL, updated_at = now() WHERE id = $1::uuid AND workspace_id = $2::uuid RETURNING id, marketplace_key, account_name, seller_identifier, auth_method, setup_status, connection_status, last_verified_at, last_error, created_at, updated_at",
      [existing.rows[0].id, member.workspace_id, marketplaceKey, sellerIdentifier || null, authMethod]
    );
    row = updated.rows[0];
  } else {
    const inserted = await db.query(
      "INSERT INTO marketplace_accounts (workspace_id, marketplace_key, account_name, seller_identifier, auth_method, setup_status, connection_status) VALUES ($1::uuid,$2,$3,$4,$5,'setup_required','Not connected') RETURNING id, marketplace_key, account_name, seller_identifier, auth_method, setup_status, connection_status, last_verified_at, last_error, created_at, updated_at",
      [member.workspace_id, marketplaceKey, accountName, sellerIdentifier || null, authMethod]
    );
    row = inserted.rows[0];
  }

  await writeWorkspaceActivity(member, req.user, "marketplace_account_setup_added", "marketplace_account", row.id, {
    marketplace_key: marketplaceKey,
    account_name: accountName,
    setup_status: "setup_required"
  });
  return res.status(201).json({ account: safeAccount(row), message: "Account details saved. API authorization still needs to be completed and verified." });
}