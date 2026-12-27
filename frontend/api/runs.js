import { db, storage } from "hatchable";
import crypto from "node:crypto";
import {
  resolveWorkspaceMember,
  hasFullMarketplaceAccess,
  canAccessMarketplace,
  canProcessCatalogs,
  cleanMarketplaceKeys,
  writeWorkspaceActivity
} from "lib/workspace.js";

export const access = "user";
export const methods = ["GET", "POST"];

const MAX_BYTES = 12 * 1024 * 1024;
const EXTENSIONS = new Set(["xlsx", "xlsm", "xls", "csv"]);

function readJson(value, fallback) {
  if (value && typeof value === "object") return value;
  if (typeof value === "string") {
    try { return JSON.parse(value); } catch (_) { return fallback; }
  }
  return fallback;
}

export default async function (req, res) {
  const member = await resolveWorkspaceMember(req);
  if (!member) return res.status(403).json({ error: "Workspace access is required." });

  if (req.method === "GET") {
    const fullAccess = hasFullMarketplaceAccess(member);
    if (String(req.query?.summary || "") === "1") {
      const from = String(req.query?.date_from || "2000-01-01");
      const to = String(req.query?.date_to || new Date().toISOString().slice(0,10));
      if (!/^\d{4}-\d{2}-\d{2}$/.test(from) || !/^\d{4}-\d{2}-\d{2}$/.test(to) || from > to) {
        return res.status(400).json({ error: "Choose a valid overview date range." });
      }
      const spanDays = Math.max(1, Math.ceil((Date.parse(to + "T00:00:00Z") - Date.parse(from + "T00:00:00Z")) / 86400000) + 1);
      const bucket = spanDays <= 45 ? "day" : spanDays <= 180 ? "week" : "month";
      const params = [member.workspace_id, from, to, fullAccess, JSON.stringify(Array.isArray(member.marketplace_keys) ? member.marketplace_keys : []), bucket];
      const base = `WITH product_counts AS (
        SELECT p.source_run_id, COUNT(*)::int AS product_count
        FROM products p WHERE p.workspace_id = $1::uuid GROUP BY p.source_run_id
      ), filtered_runs AS (
        SELECT cr.id, cr.created_at, cr.catalog_name, cr.marketplace_keys, COALESCE(pc.product_count,0)::int AS product_count
        FROM catalog_runs cr
        LEFT JOIN product_counts pc ON pc.source_run_id = cr.id
        WHERE cr.workspace_id = $1::uuid
          AND cr.created_at >= ($2::date::timestamp AT TIME ZONE 'Asia/Kolkata')
          AND cr.created_at < (($3::date + INTERVAL '1 day')::timestamp AT TIME ZONE 'Asia/Kolkata')
          AND ($4::boolean OR $5::jsonb @> cr.marketplace_keys)
          AND (cr.input_type = 'marketplace_ready' OR COALESCE(pc.product_count,0) > 0)
      ) `;
      const [totals, marketplaces, timeline] = await Promise.all([
        db.query(base + `SELECT COUNT(*)::int AS total_catalogs, COALESCE(SUM(product_count),0)::int AS total_products FROM filtered_runs`, params.slice(0,5)),
        db.query(base + `SELECT mk.marketplace_key, COUNT(DISTINCT fr.id)::int AS catalog_count, COALESCE(SUM(fr.product_count),0)::int AS product_count
          FROM filtered_runs fr
          CROSS JOIN LATERAL jsonb_array_elements_text(COALESCE(fr.marketplace_keys,'[]'::jsonb)) AS mk(marketplace_key)
          WHERE ($4::boolean OR mk.marketplace_key = ANY(SELECT jsonb_array_elements_text($5::jsonb)))
          GROUP BY mk.marketplace_key ORDER BY catalog_count DESC, product_count DESC`, params.slice(0,5)),
        db.query(base + `SELECT date_trunc($6::text, fr.created_at AT TIME ZONE 'Asia/Kolkata')::date::text AS period, mk.marketplace_key,
            COUNT(DISTINCT fr.id)::int AS catalog_count, COALESCE(SUM(fr.product_count),0)::int AS product_count
          FROM filtered_runs fr
          CROSS JOIN LATERAL jsonb_array_elements_text(COALESCE(fr.marketplace_keys,'[]'::jsonb)) AS mk(marketplace_key)
          WHERE ($4::boolean OR mk.marketplace_key = ANY(SELECT jsonb_array_elements_text($5::jsonb)))
          GROUP BY 1,2 ORDER BY 1,2`, params)
      ]);
      return res.json({
        summary: totals.rows[0] || { total_catalogs: 0, total_products: 0 },
        marketplaces: marketplaces.rows,
        timeline: timeline.rows,
        bucket,
        date_from: from,
        date_to: to
      });
    }
    const result = await db.query(
      "SELECT cr.id, cr.catalog_name, cr.input_type, cr.catalog_status, cr.destination_status, cr.source_filename, cr.source_bytes, cr.source_sheet, cr.source_headers, cr.marketplace_keys, cr.source_rows, cr.status, cr.ready_count, cr.review_count, cr.error_count, cr.output_manifest, cr.created_at, cr.updated_at, COALESCE((SELECT COUNT(*) FROM products p WHERE p.workspace_id = cr.workspace_id AND p.source_run_id = cr.id),0)::int AS indexed_product_count FROM catalog_runs cr WHERE cr.workspace_id = $1::uuid AND ($2::boolean OR $3::jsonb @> cr.marketplace_keys) ORDER BY cr.created_at DESC LIMIT 100",
      [member.workspace_id, fullAccess, JSON.stringify(Array.isArray(member.marketplace_keys) ? member.marketplace_keys : [])]
    );
    return res.json({ runs: result.rows });
  }

  if (!canProcessCatalogs(member)) return res.status(403).json({ error: "Your role is read-only for catalog processing." });

  const file = (req.files || []).find((item) => item.field === "source_file");
  if (!file) return res.status(400).json({ error: "Choose a source catalog file." });
  if (!file.buffer || !file.buffer.length) return res.status(400).json({ error: "The source file is empty." });
  if (file.buffer.length > MAX_BYTES) return res.status(413).json({ error: "Source file is larger than the 25 MB limit." });

  const original = String(file.filename || "catalog.xlsx");
  const ext = original.split(".").pop().toLowerCase();
  if (!EXTENSIONS.has(ext)) return res.status(415).json({ error: "Supported source formats: .xlsx, .xlsm, .xls and .csv." });

  const headers = readJson(req.body?.source_headers, []);
  const submittedMarkets = readJson(req.body?.marketplace_keys, []);
  const marketplaces = cleanMarketplaceKeys(submittedMarkets);
  if (!Array.isArray(submittedMarkets) || !marketplaces.length || marketplaces.length !== submittedMarkets.length) {
    return res.status(400).json({ error: "Choose at least one valid marketplace." });
  }
  if (marketplaces.some(key => !canAccessMarketplace(member, key))) {
    return res.status(403).json({ error: "Your account is not assigned to every selected marketplace." });
  }

  const templateIdsRaw = readJson(req.body?.template_ids, []);
  const templateIds = Array.isArray(templateIdsRaw) ? [...new Set(templateIdsRaw.map(x => String(x || "").trim()).filter(Boolean))] : [];
  if (!templateIds.length) return res.status(400).json({ error: "Choose a configured marketplace category template for each destination." });
  const templatesResult = await db.query(
    "SELECT id, marketplace_key FROM marketplace_templates WHERE workspace_id = $1::uuid AND active = true AND id = ANY($2::uuid[]) AND ($3::boolean OR marketplace_key = ANY($4::text[]))",
    [member.workspace_id, templateIds, hasFullMarketplaceAccess(member), Array.isArray(member.marketplace_keys) ? member.marketplace_keys : []]
  );
  if (templatesResult.rows.length !== templateIds.length) {
    return res.status(400).json({ error: "One or more selected marketplace templates are no longer available. Refresh the page and choose them again." });
  }
  const configuredMarkets = [...new Set(templatesResult.rows.map(row => row.marketplace_key))];
  if (marketplaces.some(key => !configuredMarkets.includes(key))) {
    return res.status(400).json({ error: "Every selected marketplace must have a configured category template." });
  }

  const catalogName = String(req.body?.catalog_name || "").trim().slice(0, 120);
  if (!catalogName) return res.status(400).json({ error: "Enter a name for this catalog." });
  const inputType = String(req.body?.input_type || "raw_catalog");
  if (!["raw_catalog", "marketplace_ready"].includes(inputType)) {
    return res.status(400).json({ error: "Choose a valid catalog file type." });
  }

  const safeName = original.replace(/[^a-zA-Z0-9._-]/g, "_").slice(0, 160);
  const mime = ext === "csv" ? "text/csv" : (ext === "xls" ? "application/vnd.ms-excel" : "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");
  const key = "sources/" + crypto.randomUUID() + "/" + safeName;
  await storage.put(key, file.buffer, mime);

  const rowCount = Math.max(0, Math.min(1000000, Number(req.body?.source_rows) || 0));
  const sourceSheet = String(req.body?.source_sheet || "").slice(0, 120);
  const destinationStatus = Object.fromEntries(marketplaces.map(market => [market, { status: "Processing" }]));

  const inserted = await db.query(
    "INSERT INTO catalog_runs (workspace_id, catalog_name, input_type, catalog_status, destination_status, source_filename, source_storage_key, source_bytes, source_sheet, source_headers, marketplace_keys, source_rows, created_by) VALUES ($1::uuid,$2,$3,'Processing',$4::jsonb,$5,$6,$7,$8,$9::jsonb,$10::jsonb,$11,$12) RETURNING id, catalog_name, input_type, catalog_status, destination_status, source_filename, source_bytes, source_sheet, source_headers, marketplace_keys, source_rows, status, created_at",
    [member.workspace_id, catalogName, inputType, JSON.stringify(destinationStatus), safeName, key, file.buffer.length, sourceSheet, JSON.stringify(headers), JSON.stringify(marketplaces), rowCount, req.user.id]
  );
  if (inputType === "marketplace_ready") {
    await db.query(
      "INSERT INTO catalog_versions (workspace_id, catalog_run_id, version_number, file_name, storage_key, content_type, file_bytes, source_rows, version_note, created_by) VALUES ($1::uuid,$2::uuid,1,$3,$4,$5,$6,$7,'Initial marketplace-ready catalog upload',$8)",
      [member.workspace_id, inserted.rows[0].id, safeName, key, mime, file.buffer.length, rowCount, req.user.id]
    );
  }
  await writeWorkspaceActivity(member, req.user, "catalog_uploaded", "catalog_run", inserted.rows[0].id, {
    catalog_name: catalogName, source_filename: safeName, source_rows: rowCount, marketplace_keys: marketplaces, input_type: inputType
  });
  return res.status(201).json({ run: inserted.rows[0] });
}