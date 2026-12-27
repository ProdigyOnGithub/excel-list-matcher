/* Catazo v7 — catalog-first operations layer. */
(function () {
  const baseSetView = setView;
  const baseHandleAction = handleAction;
  const baseRenderTemplates = renderTemplates;

  Object.assign(state, {
    currentCatalogId: null, currentCatalogRun: null, currentCatalogProducts: [],
    currentCatalogVersions: [], readyFile: null, readyHeaders: [], readyRows: [],
    readySheet: "", readyMarket: "", readyTemplate: "", readyMap: {},
    marketplaceAccounts: [], marketplaceTab: "templates", mediaSearch: "",
    mediaMatches: [], mediaSku: null, mediaAssets: []
  });

  function nav(view, label) {
    state.view = view;
    $$(".nav-item").forEach(function (el) { el.classList.toggle("active", el.dataset.view === view); });
    const crumb = $("#crumb-current");
    if (crumb) crumb.textContent = label || view;
  }
  function parseObject(value, fallback) {
    if (value && typeof value === "object") return value;
    try { return JSON.parse(value); } catch (_) { return fallback; }
  }
  function catalogStatus(run) {
    return run.catalog_status || (run.status === "completed" ? "Ready for review" : run.status === "failed" ? "Needs attention" : "Processing");
  }
  function pill(value) {
    const v = String(value || "Draft"), s = v.toLowerCase();
    const cls = s.includes("catazo") || s.includes("ready") || s.includes("approved") || s.includes("live") ? "pill-ready" :
      s.includes("attention") || s.includes("failed") || s.includes("rejected") ? "pill-error" :
      s.includes("process") || s.includes("review") || s.includes("required") || s.includes("expired") ? "pill-review" : "pill-draft";
    return '<span class="pill ' + cls + '">' + esc(v) + '</span>';
  }
  function catalogTemplateIds(run) {
    const d = parseObject(run.destination_status, {});
    const ids = Object.keys(d).map(function (key) { return d[key] && d[key].template_id; }).filter(Boolean);
    if (ids.length) return [...new Set(ids)];
    const keys = Array.isArray(run.marketplace_keys) ? run.marketplace_keys : [];
    return keys.map(function (key) {
      const info = d[key] || {};
      const match = state.templates.find(function (t) {
        return t.marketplace_key === key &&
          (!info.category || t.category === info.category) &&
          (!info.template_name || t.template_name === info.template_name);
      });
      return match ? match.id : null;
    }).filter(Boolean);
  }
  async function refreshCatalogData() {
    await refreshData();
    return state.runs || [];
  }

  function renderCatalogList() {
    const runs = state.runs || [];
    const catalogs = runs.filter(function (r) { return r.input_type === "marketplace_ready" || Number(r.indexed_product_count || 0) > 0; });
    const validations = runs.filter(function (r) { return r.input_type !== "marketplace_ready"; });
    const rows = catalogs.map(function (r) {
      const keys = Array.isArray(r.marketplace_keys) ? r.marketplace_keys : [];
      return '<tr><td><b class="table-primary">' + esc(r.catalog_name || r.source_filename) + '</b><small class="table-muted">' + esc(r.source_filename || "") + '</small></td>' +
        '<td>' + keys.map(function (k) { return esc(marketInfo(k).label); }).join(", ") + '</td><td>' + Number(r.source_rows || 0).toLocaleString("en-IN") + '</td>' +
        '<td>' + pill(catalogStatus(r)) + '</td><td>' + fmtDate(r.updated_at || r.created_at) + '</td>' +
        '<td><button class="small-link" data-action="v7-open-catalog" data-id="' + esc(r.id) + '">Open catalog →</button></td></tr>';
    }).join("");
    $("#view").innerHTML = setPageHeading("CATALOG OPERATIONS", "Manage Catalogs", "Import marketplace-ready workbooks, then add or update products within each catalog.", canProcess() ? '<button class="btn btn-primary" data-action="v7-new-catalog">＋ Add Catalog</button>' : "") +
      '<div class="catalog-v7-summary"><div><b>' + catalogs.length + '</b><small>Catalog batches</small></div><div><b>' + catalogs.reduce(function (n,r) { return n + Number(r.source_rows || 0); },0).toLocaleString("en-IN") + '</b><small>Imported rows</small></div><div><b>' + validations.length + '</b><small>Validation runs</small></div></div>' +
      '<section class="panel panel-pad">' +
      (rows ? '<div class="table-wrap"><table class="data-table"><thead><tr><th>Catalog</th><th>Marketplace</th><th>Products / rows</th><th>Status</th><th>Last updated</th><th></th></tr></thead><tbody>' + rows + '</tbody></table></div>' :
      '<div class="empty-state"><div class="empty-icon">▧</div><h3>No catalogs added yet</h3><p>Upload the marketplace-ready listing workbook you would prepare for the seller portal. It will be added to Catazo only, not submitted externally.</p>' +
      (canProcess() ? '<button class="btn btn-primary" data-action="v7-new-catalog">＋ Add your first catalog</button>' : '') + '</div>') + '</section>' +
      '<section class="panel panel-pad" style="margin-top:18px"><div class="section-head"><div><h2 class="section-title">Template Validation</h2><p class="section-caption">Transform raw source files into official marketplace formats in a separate workflow.</p></div><button class="btn btn-secondary" data-action="v7-validation">Open Template Validation →</button></div></section>' +
      '<p class="catalog-v7-footnote">“Added to Catazo” means stored and indexed in this workspace. It does not mean a marketplace has received or published the listing.</p>';
  }

  function guessHeader(headers, regex) {
    return headers.find(function (h) { return regex.test(String(h || "")); }) || "";
  }
  function loadRows(file, template) {
    return file.arrayBuffer().then(function (buffer) {
      const wb = XLSX.read(buffer, { type: "array", cellDates: true });
      const preferred = template && template.sheet_name;
      const sheetName = preferred && wb.Sheets[preferred] ? preferred : wb.SheetNames[0];
      const sheet = wb.Sheets[sheetName];
      const rows = XLSX.utils.sheet_to_json(sheet, { header: 1, defval: "", raw: false });
      const headerRow = Math.max(0, Number(template && template.header_row || 1) - 1);
      const startRow = Math.max(headerRow + 1, Number(template && template.data_start_row || headerRow + 2) - 1);
      return {
        wb: wb, sheet: sheetName,
        headers: (rows[headerRow] || []).map(function (v) { return String(v || "").trim(); }),
        rows: rows.slice(startRow).filter(function (row) { return row.some(function (v) { return String(v || "").trim(); }); })
      };
    });
  }
  function inferMapping(headers) {
    return {
      sku: guessHeader(headers, /(^|\b)(seller\s*)?sku(\b|$)|style\s*id|variant\s*id/i),
      product_key: guessHeader(headers, /product\s*(id|code)|style\s*code|parent\s*sku/i),
      title: guessHeader(headers, /product\s*name|title|style\s*name|item\s*name/i),
      brand: guessHeader(headers, /brand/i),
      category: guessHeader(headers, /category|department|product\s*type/i)
    };
  }
  function rowsToProducts(headers, rows, map) {
    return rows.map(function (row, index) {
      const record = {};
      headers.forEach(function (header, i) { if (header) record[header] = row[i] == null ? "" : String(row[i]).trim(); });
      const sku = String(record[map.sku] || "").trim();
      if (!sku) return null;
      const productKey = String((map.product_key && record[map.product_key]) || sku).trim();
      const images = [];
      Object.keys(record).forEach(function (key) {
        if (/image|photo|picture|img|media/i.test(key) && record[key]) {
          String(record[key]).split(/[\n,;|]+/).forEach(function (value) {
            const url = value.trim();
            if (/^https:\/\//i.test(url) && !images.includes(url)) images.push(url);
          });
        }
      });
      return {
        product_key: productKey.slice(0,160), sku: sku.slice(0,160),
        title: String((map.title && record[map.title]) || productKey).slice(0,500),
        brand: map.brand ? String(record[map.brand] || "") : "",
        category: map.category ? String(record[map.category] || "") : "",
        description: String(record.Description || record.description || "").slice(0,3000),
        source_row_index: index + 1, source_data: record, variant_data: record, image_urls: images.slice(0,8)
      };
    }).filter(Boolean);
  }
  async function importProductRows(runId, rows, templateIds) {
    let total = 0;
    for (let i = 0; i < rows.length; i += 180) {
      const result = await api("/products/import", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ run_id: runId, rows: rows.slice(i, i + 180), template_ids: templateIds })
      });
      total += Number(result.imported_rows || 0);
    }
    return total;
  }

  function resetUpload() {
    state.readyFile = null; state.readyHeaders = []; state.readyRows = []; state.readySheet = "";
    state.readyMarket = ""; state.readyTemplate = ""; state.readyMap = {}; state.catalogName = "";
  }
  function renderCatalogUpload() {
    const markets = MARKETS.filter(function (m) { return hasMarketAccess(m.key) && templatesFor(m.key).length; });
    if (!state.readyMarket && markets.length) state.readyMarket = markets[0].key;
    const options = templatesFor(state.readyMarket);
    if (!options.some(function (t) { return t.id === state.readyTemplate; })) state.readyTemplate = options[0] ? options[0].id : "";
    const template = state.templates.find(function (t) { return t.id === state.readyTemplate; });
    const readyMap = state.readyMap || {};
    const marketOptions = markets.map(function (m) { return '<option value="' + esc(m.key) + '" ' + (m.key === state.readyMarket ? "selected" : "") + '>' + esc(m.label) + '</option>'; }).join("");
    const templateOptions = options.map(function (t) { return '<option value="' + esc(t.id) + '" ' + (t.id === state.readyTemplate ? "selected" : "") + '>' + esc(t.category) + ' · ' + esc(t.template_name) + '</option>'; }).join("");
    const mapping = state.readyHeaders.length ? [
      ["sku","SKU / seller SKU",true],["product_key","Parent product ID",false],["title","Product name",false],["brand","Brand",false],["category","Category",false]
    ].map(function (field) {
      return '<label class="field"><span>' + field[1] + (field[2] ? ' <em class="required-star">*</em>' : '') + '</span><select data-v7-map="' + field[0] + '"><option value="">— Not mapped —</option>' +
        state.readyHeaders.map(function (h) { return '<option value="' + esc(h) + '" ' + (readyMap[field[0]] === h ? "selected" : "") + '>' + esc(h) + '</option>'; }).join("") + '</select></label>';
    }).join("") : "";
    $("#view").innerHTML = setPageHeading("MANAGE CATALOGS", "Add a marketplace-ready catalog", "Upload the listing workbook that you would normally prepare for the marketplace seller account.") +
      '<div class="catalog-upload-grid"><section class="panel panel-pad">' +
      '<div class="field"><label>Catalog name</label><input id="v7-catalog-name" maxlength="120" value="' + esc(state.catalogName || "") + '" placeholder="e.g. Winter collection — December 2026"></div>' +
      '<div class="form-row"><div class="field"><label>Marketplace</label><select id="v7-market">' + marketOptions + '</select></div><div class="field"><label>Category template</label><select id="v7-template">' + templateOptions + '</select></div></div>' +
      '<label class="dropzone ' + (state.readyFile ? "has-file" : "") + '" for="v7-file"><input id="v7-file" type="file" accept=".xlsx,.xls,.xlsm,.csv"><span class="upload-symbol">⇧</span><strong>' + (state.readyFile ? esc(state.readyFile.name) : "Drop your marketplace-ready workbook here") + '</strong><p>XLSX, XLSM or CSV · up to 12 MB</p><span class="btn btn-secondary">Choose workbook</span></label>' +
      (state.readyFile ? '<div class="file-summary"><div class="file-symbol">▤</div><div class="file-details"><b>' + esc(state.readyFile.name) + '</b><small>' + fmtBytes(state.readyFile.size) + ' · ' + state.readyRows.length + ' rows · ' + state.readyHeaders.length + ' columns · ' + esc(state.readySheet) + '</small></div><button class="file-remove" data-action="v7-clear-file">×</button></div>' : '') +
      (mapping ? '<div class="catalog-v7-mapping"><div class="section-head"><div><h3 class="section-title">Confirm product columns</h3><p class="section-caption">All other marketplace columns will be retained as product attributes.</p></div></div>' + mapping + '</div>' : '') +
      '<div class="wizard-footer"><button class="btn btn-secondary" data-action="open-catalogs">Cancel</button><button class="btn btn-primary" data-action="v7-save-catalog" ' + (!state.readyFile || !state.readyRows.length || !readyMap.sku || !state.readyTemplate ? "disabled" : "") + '>Add to Catazo →</button></div>' +
      '</section><aside class="panel panel-pad"><div class="eyebrow">WHAT HAPPENS NEXT</div><div class="workflow-step"><span>01</span><div><b>Store the source file</b><small>Preserve the original workbook and maintain version history.</small></div></div><div class="workflow-step"><span>02</span><div><b>Index products and SKUs</b><small>Make listing records searchable in this workspace.</small></div></div><div class="workflow-step"><span>03</span><div><b>Continue catalog operations</b><small>Add products, update data and manage SKU media.</small></div></div><div class="alert alert-info">Importing into Catazo does not submit listings to a marketplace.</div></aside></div>';
  }

  async function saveCatalogUpload() {
    const button = $('[data-action="v7-save-catalog"]');
    if (button) { button.disabled = true; button.textContent = "Adding catalog…"; }
    try {
      if (!state.readyFile || !state.readyRows.length) throw new Error("Choose a marketplace-ready workbook.");
      if (!state.readyMap.sku) throw new Error("Map the SKU column.");
      const template = state.templates.find(function (t) { return t.id === state.readyTemplate; });
      if (!template) throw new Error("Choose a configured marketplace category template.");
      const products = rowsToProducts(state.readyHeaders, state.readyRows, state.readyMap);
      if (!products.length) throw new Error("No rows with a valid SKU were found.");
      const form = new FormData();
      form.append("source_file", state.readyFile);
      form.append("source_headers", JSON.stringify(state.readyHeaders));
      form.append("marketplace_keys", JSON.stringify([template.marketplace_key]));
      form.append("template_ids", JSON.stringify([template.id]));
      form.append("source_rows", String(products.length));
      form.append("source_sheet", state.readySheet);
      form.append("catalog_name", String(state.catalogName || state.readyFile.name.replace(/\.[^.]+$/, "")).slice(0,120));
      form.append("input_type", "marketplace_ready");
      const result = await api("/runs", { method: "POST", body: form });
      const run = result.run;
      await importProductRows(run.id, products, [template.id]);
      const destination = {};
      destination[template.marketplace_key] = { status: "Added to Catazo", category: template.category, template_name: template.template_name, template_id: template.id, products: products.length };
      await api("/runs/" + run.id, {
        method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: "completed", catalog_status: "In Catazo", destination_status: destination, ready_count: products.length, review_count: 0, error_count: 0,
          output_manifest: [{ type: "marketplace_ready_import", file_name: state.readyFile.name, products: products.length, status: "Added to Catazo" }] })
      });
      toast(products.length + " product rows added to Catazo.");
      await refreshCatalogData();
      state.readyFile = null; state.readyHeaders = []; state.readyRows = []; state.readyMap = {}; state.catalogName = "";
      await openCatalogDetail(run.id);
    } catch (error) {
      toast(error.message || "Catalog import failed.", true);
      if (button) { button.disabled = false; button.textContent = "Add to Catazo →"; }
    }
  }

  async function openCatalogDetail(id) {
    nav("history", "Manage Catalogs");
    $("#view").innerHTML = '<div class="loading-state"><span class="spinner"></span> Loading catalog…</div>';
    try {
      const values = await Promise.all([
        api("/runs/" + id), api("/products?run_id=" + encodeURIComponent(id)),
        api("/catalog-versions?run_id=" + encodeURIComponent(id))
      ]);
      state.currentCatalogId = id;
      state.currentCatalogRun = values[0].run;
      state.currentCatalogProducts = values[1].products || [];
      state.currentCatalogVersions = values[2].versions || [];
      renderCatalogDetail();
    } catch (error) { $("#view").innerHTML = '<div class="alert alert-error">' + esc(error.message) + '</div>'; }
  }

  function renderCatalogDetail() {
    const run = state.currentCatalogRun;
    if (!run) return renderCatalogList();
    const keys = Array.isArray(run.marketplace_keys) ? run.marketplace_keys : [];
    const rows = state.currentCatalogProducts.map(function (p) {
      return '<tr><td><b>' + esc(p.title || p.product_key) + '</b><small class="table-muted">' + esc(p.product_key) + '</small></td><td>' + esc(p.sku_list || "—") + '</td>' +
        '<td>' + esc(marketInfo(p.marketplace_key).label) + '</td><td>' + Number(p.image_count || 0) + ' <small class="table-muted">(' + Number(p.approved_image_count || 0) + ' approved)</small></td>' +
        '<td><button class="small-link" data-action="v7-edit-product" data-key="' + esc(p.product_key) + '" data-sku="' + esc((p.sku_list || "").split(",")[0]) + '" data-title="' + esc(p.title) + '" data-brand="' + esc(p.brand || "") + '" data-category="' + esc(p.category || "") + '">Edit →</button></td></tr>';
    }).join("");
    const versions = state.currentCatalogVersions.map(function (v) {
      return '<div class="catalog-version-row"><div><b>Version ' + v.version_number + '</b><small>' + esc(v.file_name) + ' · ' + fmtBytes(Number(v.file_bytes || 0)) + '</small></div><span>' + fmtDate(v.created_at) + '</span></div>';
    }).join("");
    $("#view").innerHTML =
      '<div class="catalog-detail-v7-head"><div><button class="small-link" data-action="open-catalogs">← Manage Catalogs</button><div class="eyebrow" style="margin-top:12px">CATALOG DETAIL</div><h1 class="page-title">' + esc(run.catalog_name || run.source_filename) + '</h1><p class="page-subtitle">' + esc(run.source_filename) + ' · Added ' + fmtDate(run.created_at) + '</p></div>' +
      (canProcess() ? '<div class="toolbar"><button class="btn btn-secondary" data-action="v7-add-product">＋ Add Product</button><button class="btn btn-primary" data-action="v7-bulk-update">Add / Update Products</button></div>' : '') + '</div>' +
      '<div class="catalog-v7-summary"><div><b>' + state.currentCatalogProducts.length + '</b><small>Product / marketplace rows</small></div><div><b>' + Number(run.source_rows || 0) + '</b><small>Original workbook rows</small></div><div><b>' + state.currentCatalogVersions.length + '</b><small>Workbook versions</small></div></div>' +
      '<div class="catalog-detail-grid"><section class="panel panel-pad"><div class="section-head"><div><h2 class="section-title">Products and SKUs</h2><p class="section-caption">Add a single product or upload a workbook to update and append rows to this catalog.</p></div></div>' +
      (rows ? '<div class="table-wrap"><table class="data-table"><thead><tr><th>Product</th><th>SKU(s)</th><th>Marketplace</th><th>Images</th><th></th></tr></thead><tbody>' + rows + '</tbody></table></div>' : '<div class="empty-state"><h3>No product records indexed</h3><p>Add the products manually or upload an updated workbook.</p></div>') +
      '</section><aside class="panel panel-pad"><h2 class="section-title">Marketplace scope</h2>' + keys.map(function (k) { return '<div class="catalog-destination-row">' + marketLogo(k) + '<b>' + esc(marketInfo(k).label) + '</b>' + pill("Added to Catazo") + '</div>'; }).join("") +
      '<div class="catalog-versions"><h3 class="section-title">Workbook versions</h3>' + (versions || '<p class="section-caption">No versions recorded.</p>') + '</div></aside></div>' +
      '<p class="catalog-v7-footnote">The initial workbook remains untouched. Each subsequent bulk upload is saved as a new version.</p>';
  }

  function productModal(row) {
    row = row || {};
    const editing = !!row.product_key;
    $("#modal-root").innerHTML = '<div class="modal-backdrop" data-action="close-modal"><div class="modal" role="dialog" aria-modal="true">' +
      '<div class="modal-head"><div><div class="eyebrow">' + (editing ? "UPDATE PRODUCT" : "ADD PRODUCT") + '</div><h2>' + (editing ? "Update product details" : "Add a product to this catalog") + '</h2></div><button class="modal-close" data-action="close-modal">×</button></div>' +
      '<form id="v7-product-form"><input type="hidden" name="product_key" value="' + esc(row.product_key || "") + '">' +
      '<div class="form-row"><div class="field"><label>SKU</label><input name="sku" value="' + esc(row.sku || "") + '" ' + (editing ? "readonly" : "required") + ' placeholder="Seller SKU"></div><div class="field"><label>Product name</label><input name="title" value="' + esc(row.title || "") + '"></div></div>' +
      '<div class="form-row"><div class="field"><label>Brand</label><input name="brand" value="' + esc(row.brand || "") + '"></div><div class="field"><label>Category</label><input name="category" value="' + esc(row.category || "") + '"></div></div>' +
      '<div class="field"><label>Description</label><textarea name="description" rows="3"></textarea></div>' +
      '<div class="field"><label>Additional attributes (JSON)</label><textarea name="attributes" rows="3" placeholder=\'{"color":"Black","size":"M"}\'></textarea></div>' +
      '<div class="modal-footer"><button type="button" class="btn btn-secondary" data-action="close-modal">Cancel</button><button class="btn btn-primary" type="submit">' + (editing ? "Save changes" : "Add product") + '</button></div></form></div></div>';
  }
  async function saveProductForm(form) {
    const data = new FormData(form);
    const sku = String(data.get("sku") || "").trim();
    if (!sku) throw new Error("SKU is required.");
    let attrs = {};
    const raw = String(data.get("attributes") || "").trim();
    if (raw) { try { attrs = JSON.parse(raw); } catch (_) { throw new Error("Attributes must be valid JSON."); } }
    if (!attrs || Array.isArray(attrs) || typeof attrs !== "object") throw new Error("Attributes must be a JSON object.");
    const row = {
      product_key: String(data.get("product_key") || sku), sku: sku,
      title: String(data.get("title") || sku), brand: String(data.get("brand") || ""),
      category: String(data.get("category") || ""), description: String(data.get("description") || ""),
      source_row_index: 0, source_data: attrs, variant_data: attrs, image_urls: []
    };
    const templateIds = catalogTemplateIds(state.currentCatalogRun);
    if (!templateIds.length) throw new Error("This catalog has no category template linked to it.");
    await importProductRows(state.currentCatalogId, [row], templateIds);
    $("#modal-root").innerHTML = "";
    toast("Product saved in this catalog.");
    await openCatalogDetail(state.currentCatalogId);
  }
  function bulkModal() {
    $("#modal-root").innerHTML = '<div class="modal-backdrop" data-action="close-modal"><div class="modal" role="dialog" aria-modal="true">' +
      '<div class="modal-head"><div><div class="eyebrow">CATALOG UPDATE</div><h2>Add or update products</h2><p>Use the same marketplace/category workbook format as this catalog.</p></div><button class="modal-close" data-action="close-modal">×</button></div>' +
      '<form id="v7-bulk-form"><div class="field"><label>Updated workbook</label><input id="v7-bulk-file" type="file" accept=".xlsx,.xls,.xlsm,.csv" required><small class="field-hint">Existing product keys and SKUs are updated; new records are added.</small></div>' +
      '<div class="alert alert-info">The uploaded source is stored as a new catalog version. The original upload is retained.</div>' +
      '<div class="modal-footer"><button type="button" class="btn btn-secondary" data-action="close-modal">Cancel</button><button class="btn btn-primary" type="submit">Import updates</button></div></form></div></div>';
  }
  async function saveBulk(form) {
    const file = $("#v7-bulk-file").files[0];
    if (!file) throw new Error("Choose the updated workbook.");
    const template = state.templates.find(function (t) { return t.id === catalogTemplateIds(state.currentCatalogRun)[0]; });
    const parsed = await loadRows(file, template);
    const map = inferMapping(parsed.headers);
    if (!map.sku) throw new Error("Could not identify the SKU column.");
    const rows = rowsToProducts(parsed.headers, parsed.rows, map);
    if (!rows.length) throw new Error("No usable product rows found.");
    const versionForm = new FormData();
    versionForm.append("run_id", state.currentCatalogId);
    versionForm.append("file", file);
    versionForm.append("source_rows", String(rows.length));
    versionForm.append("version_note", "Catalog products added or updated");
    await api("/catalog-versions", { method: "POST", body: versionForm });
    await importProductRows(state.currentCatalogId, rows, catalogTemplateIds(state.currentCatalogRun));
    $("#modal-root").innerHTML = "";
    toast(rows.length + " product rows imported.");
    await openCatalogDetail(state.currentCatalogId);
  }

  async function loadAccounts() {
    const result = await api("/marketplace-accounts");
    state.marketplaceAccounts = result.accounts || [];
  }
  function connectionGuide(key) {
    if (key === "amazon") return ["Seller-authorized OAuth · Login with Amazon", "Catazo must be registered as an Amazon Selling Partner API application. The seller grants consent in Seller Central; Catazo then stores the resulting authorization securely and verifies access with SP-API."];
    if (key === "myntra") return ["Merchant ID + Secret Key", "Myntra seller onboarding supplies a Merchant ID and Secret Key. Catazo must exchange those credentials for a token, refresh it and verify seller access before showing Connected."];
    if (key === "flipkart") return ["Flipkart Seller API authorization", "Seller API application setup and seller authorization are required. Catazo must verify the granted access before enabling API operations."];
    return ["Marketplace-specific API setup", "The marketplace's supported seller API, credential type and permissions must be confirmed before a live connection can be enabled."];
  }
  function marketplaceTabs(activeTab) {
    return '<div class="marketplace-v7-tabs">' +
      '<button class="marketplace-v7-tab ' + (activeTab === "templates" ? "active" : "") + '" data-action="v7-market-tab" data-tab="templates">Templates &amp; Rules</button>' +
      '<button class="marketplace-v7-tab ' + (activeTab === "accounts" ? "active" : "") + '" data-action="v7-market-tab" data-tab="accounts">Configure Seller Accounts</button>' +
      '</div>';
  }
  function accountConnectionStatus(account) {
    const value = String(account.connection_status || "Not connected").trim();
    const normalized = value.toLowerCase();
    const cls = normalized === "connected" ? "pill-ready" :
      normalized.includes("error") || normalized.includes("failed") ? "pill-error" : "pill-review";
    return '<span class="pill ' + cls + '">' + esc(value) + '</span>';
  }
  function renderMarketplace() {
    if (state.marketplaceTab === "templates") {
      baseRenderTemplates();
      const view = $("#view");
      if (view) view.insertAdjacentHTML("afterbegin", marketplaceTabs("templates"));
      return;
    }

    const markets = MARKETS.filter(function (m) { return hasMarketAccess(m.key); });
    const rows = markets.map(function (market) {
      const accounts = state.marketplaceAccounts.filter(function (account) {
        return account.marketplace_key === market.key;
      });
      if (!accounts.length) {
        return '<tr>' +
          '<td><div class="seller-market-cell">' + marketLogo(market) + '</div></td>' +
          '<td><span class="table-muted">Not added</span></td>' +
          '<td><span class="table-muted">—</span></td>' +
          '<td>' + accountConnectionStatus({ connection_status: "Not connected" }) + '</td>' +
          '<td><span class="table-muted">—</span></td>' +
          '</tr>';
      }
      return accounts.map(function (account) {
        return '<tr>' +
          '<td><div class="seller-market-cell">' + marketLogo(market) + '</div></td>' +
          '<td><b class="table-primary">' + esc(account.account_name || "Unnamed account") + '</b></td>' +
          '<td>' + (account.seller_identifier ? esc(account.seller_identifier) : '<span class="table-muted">Not provided</span>') + '</td>' +
          '<td>' + accountConnectionStatus(account) + '</td>' +
          '<td>' + (canProcess() ? '<button class="small-link danger-link" data-action="v7-remove-account" data-id="' + esc(account.id) + '">Remove</button>' : '<span class="table-muted">—</span>') + '</td>' +
          '</tr>';
      }).join("");
    }).join("");

    const empty = markets.length ? "" : '<div class="empty-state"><h3>No marketplaces assigned</h3><p>Your workspace administrator has not assigned any marketplaces to your account.</p></div>';
    const addAccountButton = canProcess() && markets.length ? '<button class="btn btn-primary seller-account-add-button" data-action="v7-add-account">＋ Add Seller Account</button>' : "";
    $("#view").innerHTML = marketplaceTabs("accounts") +
      setPageHeading("MARKETPLACE SETUP", "Configure seller accounts", "Manage seller account details and see which marketplace connections are active.", addAccountButton) +
      '<section class="panel panel-pad seller-accounts-panel">' +
      (empty || '<div class="table-wrap"><table class="data-table seller-accounts-table"><thead><tr><th>Marketplace</th><th>Account name</th><th>Seller ID</th><th>Connection status</th><th>Actions</th></tr></thead><tbody>' + rows + '</tbody></table></div>') +
      '</section>';
  }
  function addAccountModal() {
    const marketplaceOptions = MARKETS.filter(function (market) { return hasMarketAccess(market.key); }).map(function (market) {
      return '<option value="' + esc(market.key) + '">' + esc(market.label) + '</option>';
    }).join("");
    $("#modal-root").innerHTML = '<div class="modal-backdrop" data-action="close-modal"><div class="modal" role="dialog" aria-modal="true">' +
      '<div class="modal-head"><div><div class="eyebrow">SELLER ACCOUNT SETUP</div><h2>Add Seller Account</h2><p>Choose the marketplace first, then enter the account details.</p></div><button class="modal-close" data-action="close-modal">×</button></div>' +
      '<form id="v7-account-form">' +
      '<div class="field"><label>Marketplace</label><select name="marketplace_key" required><option value="" disabled selected>Select marketplace</option>' + marketplaceOptions + '</select></div>' +
      '<div class="field"><label>Account name</label><input name="account_name" placeholder="e.g. Brand India Store" required><small class="field-hint">An internal label to help your team identify this marketplace account.</small></div>' +
      '<div class="field"><label>Seller ID</label><input name="seller_identifier" placeholder="Seller ID from marketplace portal"><small class="field-hint">Enter the ID provided in the marketplace seller portal. Catazo does not fetch it automatically yet.</small></div>' +
      '<div class="alert alert-info">Do not enter passwords, secret keys, client secrets or refresh tokens here. Saving these details does not connect the account; authorization must be completed and verified separately.</div>' +
      '<div class="modal-footer"><button type="button" class="btn btn-secondary" data-action="close-modal">Cancel</button><button type="submit" class="btn btn-primary">Save account</button></div></form></div></div>';
  }
  async function saveAccount(form) {
    const data = new FormData(form);
    await api("/marketplace-accounts", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ marketplace_key: data.get("marketplace_key"), account_name: data.get("account_name"), seller_identifier: data.get("seller_identifier") }) });
    $("#modal-root").innerHTML = "";
    await loadAccounts();
    renderMarketplace();
    toast("Seller account setup record saved. API connection is still pending.");
  }

  async function searchMedia() {
    const q = String($("#v7-media-search").value || "").trim();
    if (q.length < 2) return toast("Enter at least two characters to search.", true);
    state.mediaSearch = q;
    const result = await api("/media/lookup?q=" + encodeURIComponent(q));
    state.mediaMatches = result.matches || [];
    renderMediaStudio();
  }
  async function chooseMediaSku(productId, variantId) {
    const selected = state.mediaMatches.find(function (m) { return m.product_id === productId && m.variant_id === variantId; });
    if (!selected) return;
    state.mediaSku = selected;
    const result = await api("/media?product_id=" + encodeURIComponent(productId));
    state.mediaAssets = (result.assets || []).filter(function (asset) { return asset.variant_id === variantId; });
    renderMediaStudio();
  }
  function mediaCard(asset) {
    const status = asset.review_status === "approved" ? "Approved" : asset.review_status === "rejected" ? "Rejected" : "Needs review";
    return '<article class="media-review-card"><div class="media-review-image">' +
      (asset.asset_url ? '<img src="' + esc(asset.asset_url) + '" alt="' + esc(asset.sku || "Product image") + '" loading="lazy">' : '<div class="media-image-missing">Image unavailable</div>') + '</div>' +
      '<div class="media-review-copy"><div class="media-card-top"><b>' + esc(asset.sku || "") + '</b>' + pill(status) + '</div><small>' + esc(String(asset.view_key || "main").replace(/_/g," ")) + ' · ' + (asset.asset_type === "ai_generated" ? "AI-generated draft" : "Source image") + '</small></div>' +
      (asset.review_status === "pending_review" && canProcess() ? '<div class="media-card-actions"><button class="btn btn-secondary" data-action="v7-reject-media" data-id="' + esc(asset.id) + '">Reject</button><button class="btn btn-primary" data-action="v7-approve-media" data-id="' + esc(asset.id) + '">Approve</button></div>' : '') +
      (asset.asset_type === "original" && canProcess() ? '<div class="media-generate-row"><select data-v7-view><option value="side">Side view</option><option value="back">Back view</option><option value="detail">Detail view</option><option value="lifestyle">Lifestyle view</option><option value="closeup">Material close-up</option></select><button class="small-link" data-action="v7-generate-media" data-id="' + esc(asset.id) + '">＋ Generate draft</button></div>' : '') +
      '</article>';
  }
  function renderMediaStudio() {
    const matches = state.mediaMatches.map(function (m) {
      return '<div class="media-sku-match"><div><b>' + esc(m.sku) + '</b><small>' + esc(m.title || m.product_key) + ' · ' + esc(m.catalog_name || "Catalog") + ' · ' + esc(marketInfo(m.marketplace_key).label) + ' · ' + esc(m.category || "Category") + '</small></div>' +
        '<button class="small-link" data-action="v7-select-media-sku" data-product="' + esc(m.product_id) + '" data-variant="' + esc(m.variant_id) + '">Select →</button></div>';
    }).join("");
    const selected = state.mediaSku;
    $("#view").innerHTML = setPageHeading("PRODUCT CONTENT", "Media Studio", "Search for a listing SKU, upload source images and review every generated view before use.") +
      '<section class="panel panel-pad"><div class="field"><label for="v7-media-search">Search catalog SKU</label><div class="media-search-row"><input id="v7-media-search" value="' + esc(state.mediaSearch) + '" placeholder="Search SKU, product name or product code"><button class="btn btn-primary" data-action="v7-search-media">Search</button></div><small class="field-hint">Choose the correct catalog and marketplace when a SKU appears in multiple listings.</small></div>' +
      (matches ? '<div class="media-sku-results">' + matches + '</div>' : (state.mediaSearch ? '<div class="empty-state" style="padding:18px">No matching SKU found. Add the product to a catalog first.</div>' : '')) + '</section>' +
      (selected ? '<section class="panel panel-pad" style="margin-top:18px"><div class="section-head"><div><div class="eyebrow">SELECTED LISTING SKU</div><h2 class="section-title">' + esc(selected.sku) + ' · ' + esc(selected.title || selected.product_key) + '</h2><p class="section-caption">' + esc(selected.catalog_name || "Catalog") + ' · ' + esc(marketInfo(selected.marketplace_key).label) + ' · ' + esc(selected.category || "") + '</p></div><button class="small-link" data-action="v7-clear-media">Change SKU</button></div>' +
      (canProcess() ? '<form id="v7-media-upload"><div class="field"><label>Upload source images</label><input id="v7-media-files" type="file" accept="image/jpeg,image/png,image/webp" multiple required><small class="field-hint">JPG, PNG or WebP · up to 8 images · 8 MB each.</small></div><button class="btn btn-primary" type="submit">Upload images</button></form>' : '') +
      '<div class="section-head" style="margin-top:22px"><div><h3 class="section-title">SKU image library</h3><p class="section-caption">Original images and AI-generated drafts.</p></div><span class="pill pill-draft">' + state.mediaAssets.length + ' assets</span></div>' +
      (state.mediaAssets.length ? '<div class="media-review-grid">' + state.mediaAssets.map(mediaCard).join("") + '</div>' : '<div class="empty-state" style="padding:20px"><h3>No images yet</h3><p>Upload a source image to start.</p></div>') +
      '</section>' : '<section class="panel panel-pad" style="margin-top:18px"><div class="empty-state"><h3>Start with a SKU</h3><p>Search and select a SKU from an existing catalog to manage its media.</p></div></section>') +
      '<p class="catalog-v7-footnote">Workspace image storage is private and its signed links are not treated as permanent public marketplace URLs. External CDN hosting must be configured before approved image links are exported to seller workbooks.</p>';
  }
  async function uploadMedia(form) {
    const files = [...($("#v7-media-files").files || [])];
    if (!files.length) throw new Error("Choose at least one source image.");
    const data = new FormData();
    data.append("product_id", state.mediaSku.product_id);
    data.append("variant_id", state.mediaSku.variant_id);
    files.forEach(function (file) { data.append("files", file); });
    const result = await api("/media/upload", { method: "POST", body: data });
    state.mediaAssets = (result.assets || []).concat(state.mediaAssets);
    renderMediaStudio();
    toast(result.assets.length + " source image(s) uploaded.");
  }
  async function reviewMedia(id, status) {
    await api("/media/review", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ asset_ids: [id], review_status: status }) });
    const result = await api("/media?product_id=" + encodeURIComponent(state.mediaSku.product_id));
    state.mediaAssets = (result.assets || []).filter(function (a) { return a.variant_id === state.mediaSku.variant_id; });
    renderMediaStudio();
    toast(status === "approved" ? "Image approved." : "Image rejected.");
  }
  async function generateMedia(button) {
    const card = button.closest(".media-review-card");
    const view = card && card.querySelector("[data-v7-view]") ? card.querySelector("[data-v7-view]").value : "side";
    button.disabled = true; button.textContent = "Generating…";
    try {
      await api("/media/generate", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ asset_id: button.dataset.id, view_key: view }) });
      const result = await api("/media?product_id=" + encodeURIComponent(state.mediaSku.product_id));
      state.mediaAssets = (result.assets || []).filter(function (a) { return a.variant_id === state.mediaSku.variant_id; });
      renderMediaStudio();
      toast("AI draft generated. Review it before approval.");
    } catch (error) {
      button.disabled = false; button.textContent = "＋ Generate draft";
      toast(error.message || "Image generation failed.", true);
    }
  }

  async function startValidation() {
    state.validationMode = true;
    state.productWorkflow = false;
    state.catalogName = "";
    state.inputType = "raw_catalog";
    state.autoDetectedType = "raw_catalog";
    state.inputTypeOverride = true;
    state.sourceFile = null; state.sourceWorkbook = null; state.sourceRows = []; state.sourceHeaders = [];
    state.selectedTemplateIds = []; state.templateCache = {}; state.mappings = {};
    baseSetView("new-run");
    nav("validation", "Template Validation");
    renderWizard();
  }

  const baseWizard = renderWizard;
  renderWizard = function () {
    baseWizard();
    if (state.validationMode && !state.productWorkflow) {
      const view = $("#view");
      if (view) view.innerHTML = view.innerHTML.replaceAll("Add a catalog", "Validate a source catalog").replaceAll("Create a catalog batch", "Validate a raw source file");
    }
  };

  setView = function (view) {
    if (view === "overview") {
      nav("overview", "Overview");
      Promise.all([refreshCatalogData(), loadAccounts()]).then(function () {
        const current = state.runs || [];
        const catalogs = current.filter(function (r) { return r.input_type === "marketplace_ready" || Number(r.indexed_product_count || 0) > 0; });
        const recent = catalogs.slice(0,5).map(function (r) {
          return '<tr><td><b>' + esc(r.catalog_name || r.source_filename) + '</b></td><td>' + esc((r.marketplace_keys || []).map(function (k) { return marketInfo(k).label; }).join(", ")) + '</td><td>' + Number(r.source_rows || 0) + '</td><td>' + pill(catalogStatus(r)) + '</td><td><button class="small-link" data-action="v7-open-catalog" data-id="' + esc(r.id) + '">Open →</button></td></tr>';
        }).join("");
        $("#view").innerHTML = '<div class="dash-head"><div><div class="eyebrow">CATALOG OPERATIONS</div><h1>Overview</h1><p>Catalog batches, marketplace setup and SKU-level media operations.</p></div><div class="dash-actions">' + (canProcess() ? '<button class="btn btn-primary" data-action="v7-new-catalog">＋ Add Catalog</button>' : '') + '</div></div>' +
          '<div class="catalog-v7-summary"><div><b>' + catalogs.length + '</b><small>Catalog batches</small></div><div><b>' + catalogs.reduce(function (n,r) { return n + Number(r.source_rows || 0); },0).toLocaleString("en-IN") + '</b><small>Imported rows</small></div><div><b>' + state.marketplaceAccounts.filter(function (a) { return a.connection_status === "Connected"; }).length + '</b><small>Verified seller accounts</small></div></div>' +
          '<div class="overview-product-grid"><section class="panel panel-pad"><div class="section-head"><div><h2 class="section-title">Recent catalogs</h2><p class="section-caption">Marketplace-ready workbooks added to Catazo</p></div><button class="small-link" data-action="open-catalogs">Manage catalogs →</button></div>' +
          (recent ? '<div class="table-wrap"><table class="data-table"><thead><tr><th>Catalog</th><th>Marketplace</th><th>Rows</th><th>Status</th><th></th></tr></thead><tbody>' + recent + '</tbody></table></div>' : '<div class="empty-state"><h3>No catalogs yet</h3><p>Import your first marketplace-ready workbook.</p><button class="btn btn-primary" data-action="v7-new-catalog">Add catalog</button></div>') +
          '</section><section class="panel panel-pad"><div class="section-head"><div><h2 class="section-title">Marketplace setup</h2><p class="section-caption">Templates and seller account authorization</p></div><button class="small-link" data-action="open-marketplaces">Configure →</button></div>' +
          '<div class="profile-list">' + MARKETS.filter(function (m) { return hasMarketAccess(m.key); }).map(function (m) {
            const n = state.marketplaceAccounts.filter(function (a) { return a.marketplace_key === m.key && a.connection_status === "Connected"; }).length;
            return '<div class="profile-row">' + marketLogo(m) + '<span class="profile-name"><b>' + esc(m.label) + '</b><small>' + n + ' verified connection(s)</small></span><span class="profile-status ' + (n ? "ready" : "") + '">' + (n ? "Connected" : "Not connected") + '</span></div>';
          }).join("") + '</div></section></div>';
      }).catch(function (error) { $("#view").innerHTML = '<div class="alert alert-error">' + esc(error.message) + '</div>'; });
      return;
    }
    if (view === "history") {
      state.validationMode = false; nav("history", "Manage Catalogs");
      refreshCatalogData().then(renderCatalogList).catch(function (e) { $("#view").innerHTML = '<div class="alert alert-error">' + esc(e.message) + '</div>'; });
      return;
    }
    if (view === "validation") return startValidation();
    if (view === "media-studio") {
      nav("media-studio", "Media Studio");
      state.mediaMatches = []; state.mediaSku = null; state.mediaAssets = [];
      return renderMediaStudio();
    }
    if (view === "templates") {
      nav("templates", "Marketplaces");
      loadAccounts().then(renderMarketplace).catch(function (e) { $("#view").innerHTML = '<div class="alert alert-error">' + esc(e.message) + '</div>'; });
      return;
    }
    return baseSetView(view);
  };

  handleAction = async function (action, el) {
    if (action === "open-catalogs") return setView("history");
    if (action === "open-marketplaces") return setView("templates");
    if (action === "v7-new-catalog") {
      resetUpload(); await refreshData(); nav("history", "Add Catalog"); renderCatalogUpload(); return;
    }
    if (action === "v7-clear-file") { resetUpload(); nav("history", "Add Catalog"); await refreshData(); return renderCatalogUpload(); }
    if (action === "v7-save-catalog") return saveCatalogUpload();
    if (action === "v7-open-catalog") return openCatalogDetail(el.dataset.id);
    if (action === "v7-add-product") return productModal(null);
    if (action === "v7-edit-product") return productModal({ product_key: el.dataset.key, sku: el.dataset.sku, title: el.dataset.title, brand: el.dataset.brand, category: el.dataset.category });
    if (action === "v7-bulk-update") return bulkModal();
    if (action === "v7-validation") return startValidation();
    if (action === "v7-market-tab") {
      state.marketplaceTab = el.dataset.tab === "templates" ? "templates" : "accounts";
      return renderMarketplace();
    }
    if (action === "v7-add-account") return addAccountModal();
    if (action === "v7-remove-account") {
      if (!confirm("Remove this setup record? It will not revoke credentials at the marketplace.")) return;
      await api("/marketplace-accounts?id=" + encodeURIComponent(el.dataset.id), { method: "DELETE" });
      await loadAccounts(); renderMarketplace(); toast("Account setup record removed."); return;
    }
    if (action === "v7-search-media") return searchMedia();
    if (action === "v7-select-media-sku") return chooseMediaSku(el.dataset.product, el.dataset.variant);
    if (action === "v7-clear-media") { state.mediaSku = null; state.mediaAssets = []; return renderMediaStudio(); }
    if (action === "v7-approve-media") return reviewMedia(el.dataset.id, "approved");
    if (action === "v7-reject-media") return reviewMedia(el.dataset.id, "rejected");
    if (action === "v7-generate-media") return generateMedia(el);
    if (action === "add-products") return setView("history");
    return baseHandleAction(action, el);
  };

  document.addEventListener("change", async function (event) {
    const target = event.target;
    if (target && target.id === "v7-market") {
      state.readyMarket = target.value; state.readyTemplate = ""; state.readyHeaders = []; state.readyRows = []; state.readyMap = {};
      await refreshData(); renderCatalogUpload(); return;
    }
    if (target && target.id === "v7-template") {
      state.readyTemplate = target.value;
      if (state.readyFile) {
        const template = state.templates.find(function (t) { return t.id === state.readyTemplate; });
        const parsed = await loadRows(state.readyFile, template);
        state.readyHeaders = parsed.headers; state.readyRows = parsed.rows; state.readySheet = parsed.sheet; state.readyMap = inferMapping(parsed.headers);
      }
      renderCatalogUpload(); return;
    }
    if (target && target.id === "v7-file") {
      const file = target.files && target.files[0]; if (!file) return;
      state.readyFile = file;
      if (!state.catalogName) state.catalogName = file.name.replace(/\.[^.]+$/, "").replace(/[_-]+/g," ");
      try {
        const template = state.templates.find(function (t) { return t.id === state.readyTemplate; });
        const parsed = await loadRows(file, template);
        state.readyHeaders = parsed.headers; state.readyRows = parsed.rows; state.readySheet = parsed.sheet; state.readyMap = inferMapping(parsed.headers);
        renderCatalogUpload();
      } catch (error) { toast(error.message || "Could not read workbook.", true); }
      return;
    }
    if (target && target.matches("[data-v7-map]")) {
      state.readyMap[target.dataset.v7Map] = target.value; renderCatalogUpload(); return;
    }
  });
  document.addEventListener("input", function (event) {
    if (event.target && event.target.id === "v7-catalog-name") state.catalogName = event.target.value.slice(0,120);
    if (event.target && event.target.id === "v7-media-search") state.mediaSearch = event.target.value;
  });
  document.addEventListener("submit", async function (event) {
    if (event.target && event.target.id === "v7-product-form") {
      event.preventDefault(); try { await saveProductForm(event.target); } catch (e) { toast(e.message || "Product could not be saved.", true); } return;
    }
    if (event.target && event.target.id === "v7-bulk-form") {
      event.preventDefault(); const button = event.target.querySelector('button[type="submit"]');
      if (button) { button.disabled = true; button.textContent = "Importing…"; }
      try { await saveBulk(event.target); } catch (e) { toast(e.message || "Catalog update failed.", true); if (button) { button.disabled = false; button.textContent = "Import updates"; } } return;
    }
    if (event.target && event.target.id === "v7-account-form") {
      event.preventDefault(); try { await saveAccount(event.target); } catch (e) { toast(e.message || "Account could not be saved.", true); } return;
    }
    if (event.target && event.target.id === "v7-media-upload") {
      event.preventDefault(); try { await uploadMedia(event.target); } catch (e) { toast(e.message || "Image upload failed.", true); } return;
    }
  });
})();