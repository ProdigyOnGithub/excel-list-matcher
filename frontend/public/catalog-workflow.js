/* Catazo catalog-first workflow. Existing workbook conversion logic is retained. */
(function () {
  const oldSetView = setView;
  const oldRenderHistory = renderHistory;
  const oldRenderTemplates = renderTemplates;
  const oldRenderWizard = renderWizard;
  const oldRenderSourceStep = renderSourceStep;
  const oldRenderDestinationStep = renderDestinationStep;
  const oldRenderMappingStep = renderMappingStep;
  const oldRenderExportStep = renderExportStep;
  const oldPrepareMappingStep = prepareMappingStep;
  const oldParseSourceFile = parseSourceFile;
  const oldUploadRunRecord = uploadRunRecord;
  const oldRunExport = runExport;
  const oldHandleAction = handleAction;
  const oldApi = api;
  const oldRenderOverview = renderOverview;

  Object.assign(state, {
    catalogName: "",
    inputType: "raw_catalog",
    autoDetectedType: "raw_catalog",
    inputTypeOverride: false,
    matchAnalysis: [],
    catalogTab: "catalogs"
  });

  function getCatalogStatus(run) {
    return run.catalog_status || (run.status === "completed" ? "Ready to Publish" : run.status === "failed" ? "Needs Attention" : "Processing");
  }
  function catalogPill(status) {
    const s = String(status || "").toLowerCase();
    const cl = s.indexOf("ready") >= 0 || s === "published" ? "pill-ready" : s.indexOf("attention") >= 0 || s.indexOf("failed") >= 0 ? "pill-error" : s.indexOf("process") >= 0 || s.indexOf("publish") >= 0 || s.indexOf("submitted") >= 0 ? "pill-review" : "pill-draft";
    return '<span class="pill ' + cl + '">' + esc(status || "Draft") + '</span>';
  }
  function uniqueMarkets() {
    return [...new Set(selectedTemplates().map(t => t.marketplace_key))];
  }
  function computeTemplateMatches() {
    state.matchAnalysis = selectedTemplates().map(template => {
      const cache = state.templateCache[template.id] || { headers: [] };
      const headers = cache.headers || [];
      const matched = headers.filter(header => guessSourceIndex(header, state.sourceHeaders) >= 0);
      const missing = headers.filter(header => guessSourceIndex(header, state.sourceHeaders) < 0);
      return { template, expected: headers.length, matched: matched.length, missing, coverage: headers.length ? matched.length / headers.length : 0 };
    });
    return state.matchAnalysis;
  }
  function detectionPanel() {
    const detectedReady = state.autoDetectedType === "marketplace_ready";
    const readySelected = state.inputType === "marketplace_ready";
    const line = (state.matchAnalysis || []).map(item => esc(item.template.marketplace_label) + ": " + Math.round(item.coverage * 100) + "% headers matched").join(" · ");
    return '<section class="panel panel-pad" style="margin:0 0 16px;box-shadow:none">' +
      '<div class="eyebrow">FILE TYPE DETECTION</div><div style="display:flex;justify-content:space-between;align-items:flex-start;gap:14px;flex-wrap:wrap;margin-top:8px">' +
      '<div style="min-width:220px;flex:1"><h3 class="section-title">' + (detectedReady ? "This looks like a marketplace-ready file" : "This looks like a raw source catalog") + '</h3>' +
      '<p class="section-caption" style="line-height:1.6;margin-top:6px">' + (detectedReady ? "The uploaded columns closely match the selected marketplace template. Catazo can validate the file without changing its structure." : "Catazo will map your source fields into the configured marketplace template(s) and prepare output files.") + '</p>' +
      '<small style="display:block;color:#758176;margin-top:8px">' + (line || "Select marketplace templates to inspect the file structure.") + '</small></div>' +
      '<span class="pill ' + (detectedReady ? "pill-ready" : "pill-review") + '">' + (detectedReady ? "Likely ready format" : "Conversion recommended") + '</span></div>' +
      '<div style="display:flex;gap:18px;flex-wrap:wrap;margin-top:16px;padding-top:13px;border-top:1px solid #e8ece6">' +
      '<label style="display:flex;align-items:center;gap:8px;font-size:11px;cursor:pointer"><input type="radio" name="catazo-input-type" value="raw_catalog" ' + (!readySelected ? "checked" : "") + '> Raw source catalog · convert</label>' +
      '<label style="display:flex;align-items:center;gap:8px;font-size:11px;cursor:pointer"><input type="radio" name="catazo-input-type" value="marketplace_ready" ' + (readySelected ? "checked" : "") + '> Already marketplace-ready · validate only</label></div>' +
      '<small class="field-hint" style="display:block;margin-top:8px">This suggestion uses header similarity. You can change the file type before continuing.</small></section>';
  }

  function renderCatalogHistory() {
    const runs = Array.isArray(state.runs) ? state.runs : [];
    const validationTab = state.catalogTab === "validation";
    const bodyRows = runs.map(run => {
      const markets = Array.isArray(run.marketplace_keys) ? run.marketplace_keys : [];
      const status = getCatalogStatus(run);
      const note = validationTab
        ? ((run.input_type === "marketplace_ready" ? "Marketplace-ready file" : "Raw source catalog") + " · " + Number(run.source_rows || 0).toLocaleString("en-IN") + " rows")
        : (esc(run.source_filename || "Source file") + " · " + fmtBytes(Number(run.source_bytes || 0)));
      return '<tr><td><span class="table-primary">' + esc(run.catalog_name || run.source_filename || "Untitled catalog") + '</span><br><span class="table-muted">' + note + '</span></td>' +
        '<td><div class="market-stack">' + (markets.map(k => marketLogo(k)).join("") || "—") + '</div></td>' +
        '<td>' + Number(run.source_rows || 0).toLocaleString("en-IN") + '</td><td>' + catalogPill(status) + '</td><td>' + fmtDate(run.created_at) + '</td>' +
        '<td><button class="small-link" data-action="view-catalog" data-id="' + esc(run.id) + '">' + (status === "Needs Attention" ? "Review issues" : "View details") + ' →</button></td></tr>';
    }).join("");
    const tabs = '<div class="catalog-tabs" role="tablist" aria-label="Catalog sections">' +
      '<button class="catalog-tab ' + (!validationTab ? "active" : "") + '" role="tab" aria-selected="' + (!validationTab) + '" data-action="catalog-tab" data-tab="catalogs">All catalogs <span>' + runs.length + '</span></button>' +
      '<button class="catalog-tab ' + (validationTab ? "active" : "") + '" role="tab" aria-selected="' + validationTab + '" data-action="catalog-tab" data-tab="validation">Template Validation <span>' + runs.length + '</span></button></div>';
    const addButton = canProcess() ? '<button class="btn btn-primary" data-action="add-catalog">＋ Add catalog</button>' : "";
    const heading = validationTab
      ? '<div class="catalog-tab-intro"><div><div class="eyebrow">CATALOG PREPARATION</div><h2 class="page-title">Template Validation</h2><p class="page-subtitle">Convert raw source files using configured marketplace templates, or check a marketplace-ready file without reformatting it.</p></div>' + addButton + '</div>'
      : setPageHeading("CATALOG OPERATIONS", "Manage catalogs", "One place to upload, prepare and track every catalog batch.", addButton);
    const empty = validationTab
      ? '<div class="empty-state"><div class="empty-icon">✓</div><h3>No validation activity yet</h3><p>When you add a catalog, its conversion or template check will appear here.</p><button class="btn btn-primary" data-action="add-catalog">Start template validation →</button></div>'
      : '<div class="empty-state"><div class="empty-icon">▧</div><h3>Your catalog workspace is ready</h3><p>Add a catalog, select its marketplaces and Catazo will check the required setup before processing.</p><button class="btn btn-primary" data-action="add-catalog">Add your first catalog →</button></div>';
    const issueCount = runs.filter(r => getCatalogStatus(r) === "Needs Attention").length;
    const readyCount = runs.filter(r => getCatalogStatus(r) === "Ready to Publish").length;
    $("#view").innerHTML = heading + tabs +
      (validationTab
        ? '<div class="alert alert-info" style="margin:16px 0"><b>Two preparation paths:</b> Raw source files are mapped and converted. Marketplace-ready files are checked against the selected template and kept in their original format.</div>'
        : '<div class="catalog-summary-strip"><span><b>' + runs.length + '</b> catalog batches</span><span><b>' + issueCount + '</b> need attention</span><span><b>' + readyCount + '</b> ready to publish</span></div>') +
      '<section class="panel" style="margin-top:18px"><div class="panel-pad">' +
      (bodyRows ? '<div class="table-wrap"><table class="data-table catalog-table"><thead><tr><th>' + (validationTab ? "Catalog / validation type" : "Catalog") + '</th><th>Marketplaces</th><th>Products</th><th>Status</th><th>Created</th><th></th></tr></thead><tbody>' + bodyRows + '</tbody></table></div>' : empty) +
      '</div></section>';
  }

  function showCatalogDetail(id) {
    const run = state.runs.find(item => item.id === id);
    if (!run) return toast("Catalog record not found. Refresh the page and try again.", true);
    const markets = Array.isArray(run.marketplace_keys) ? run.marketplace_keys : [];
    let dest = run.destination_status || {};
    if (typeof dest === "string") { try { dest = JSON.parse(dest); } catch (_) { dest = {}; } }
    const marketRows = markets.map(key => {
      const item = dest[key] || {};
      const status = item.status || getCatalogStatus(run);
      return '<div class="catalog-destination-row">' + marketLogo(key) + '<div class="catalog-destination-copy"><b>' + esc(marketInfo(key).label) + '</b><small>' + esc(item.category || item.template_name || "Configured marketplace template") + '</small></div>' + catalogPill(status) + '</div>';
    }).join("");
    const isReady = getCatalogStatus(run) === "Ready to Publish";
    $("#modal-root").innerHTML = '<div class="modal-backdrop" data-action="close-modal"><div class="modal catalog-detail-modal" role="dialog" aria-modal="true">' +
      '<div class="modal-head"><div><div class="eyebrow">CATALOG DETAILS</div><h2>' + esc(run.catalog_name || run.source_filename) + '</h2><p>' + esc(run.source_filename) + ' · Created ' + fmtDate(run.created_at) + '</p></div><button class="modal-close" data-action="close-modal">×</button></div>' +
      '<div class="catalog-detail-stats"><div><b>' + Number(run.source_rows || 0).toLocaleString("en-IN") + '</b><small>Source products</small></div><div><b>' + Number(run.ready_count || 0).toLocaleString("en-IN") + '</b><small>Prepared rows</small></div><div><b>' + Number(run.error_count || 0).toLocaleString("en-IN") + '</b><small>Reported issues</small></div></div>' +
      '<div class="field" style="margin-top:18px"><label>Preparation type</label><div class="file-summary"><div class="file-symbol">' + (run.input_type === "marketplace_ready" ? "✓" : "⇄") + '</div><div class="file-details"><b>' + (run.input_type === "marketplace_ready" ? "Marketplace-ready file" : "Raw source catalog") + '</b><small>' + (run.input_type === "marketplace_ready" ? "Original workbook preserved; structural validation only." : "Source fields mapped into selected marketplace template(s).") + '</small></div></div></div>' +
      '<div class="field" style="margin-top:16px"><label>Marketplace status</label><div class="catalog-destination-list">' + (marketRows || '<span class="table-muted">No destinations recorded.</span>') + '</div></div>' +
      '<div class="alert alert-info" style="margin-top:16px"><b>' + (isReady ? "Prepared for marketplace submission" : "Review required") + '</b><br>' +
      (isReady ? "The catalog files are prepared for review. Seller-account/API publishing is not enabled in this release, so this does not mean the products have been submitted or are live." : "Review the template match, field mappings or reported file/image issues before marketplace submission.") + '</div>' +
      '<div class="modal-footer"><button class="btn btn-secondary" data-action="close-modal">Close</button><button class="btn btn-primary" data-action="open-validation">Open Template Validation</button></div></div></div>';
  }

  function renderMarketplacesPage() {
    oldRenderTemplates();
    const view = $("#view");
    if (!view) return;
    view.innerHTML = view.innerHTML.replaceAll("Marketplace templates", "Marketplaces");
    const head = view.querySelector(".section-headline");
    if (head) {
      const subtitle = head.querySelector(".page-subtitle");
      if (subtitle) subtitle.textContent = "Configure official marketplace templates and category formats used to prepare your catalogs.";
      // The Marketplace Access notice in the base template view remains the single contextual notice.
    }
  }

  function renderReservedModule(view) {
    if (view === "billing" && typeof window.renderBillingWorkspace === "function") {
      window.renderBillingWorkspace();
      return;
    }
    const modules = {
      "product-master": ["PRODUCT DATA", "Product Master", "A central product and variant record will become the source of truth for marketplace-specific listing data.", "Next phase · Product and variant management"],
      "media-studio": ["PRODUCT CONTENT", "Media Studio", "Manage original product images and approved, channel-ready image variants from one place.", "Next phase · Image preparation and media workflows"],
      "billing": ["WORKSPACE ADMIN", "Billing & Usage", "Track catalog preparation usage and conversion credits as Catazo's commercial model is introduced.", "Next phase · Credits, usage ledger and billing"]
    };
    const item = modules[view];
    if (!item) return;
    $("#view").innerHTML = setPageHeading(item[0], item[1], item[2]) +
      '<section class="panel module-placeholder"><div class="module-placeholder-mark">✧</div><span class="pill pill-review">Planned module</span><h2>' + esc(item[3]) + '</h2><p>This area is reserved in the product navigation. It is not active yet, so no placeholder data or non-working actions are shown.</p><button class="btn btn-secondary" data-action="open-catalogs">Back to Manage catalogs</button></section>';
  }

  renderHistory = renderCatalogHistory;
  renderTemplates = renderMarketplacesPage;

  setView = function (view) {
    if (view === "history") {
      state.view = view;
      $$(".nav-item").forEach(btn => btn.classList.toggle("active", btn.dataset.view === view));
      $("#crumb-current").textContent = "Manage catalogs";
      renderCatalogHistory();
      return;
    }
    if (["product-master", "media-studio", "billing"].includes(view)) {
      state.view = view;
      $$(".nav-item").forEach(btn => btn.classList.toggle("active", btn.dataset.view === view));
      $("#crumb-current").textContent = view === "product-master" ? "Product Master" : view === "media-studio" ? "Media Studio" : "Billing & Usage";
      renderReservedModule(view);
      return;
    }
    oldSetView(view);
    if (view === "templates") $("#crumb-current").textContent = "Marketplaces";
    if (view === "new-run") $("#crumb-current").textContent = "Add catalog";
  };

  renderSourceStep = function () {
    const file = state.sourceFile;
    return '<div class="eyebrow">STEP 01 · CATALOG DETAILS</div><h2 style="margin-top:10px">Add a catalog</h2>' +
      '<p>Give this batch a name your team will recognise, then upload the source workbook. Catazo will inspect the file before you choose its marketplace destinations.</p>' +
      '<div class="field" style="max-width:560px;margin:18px 0"><label for="catalog-name">Catalog name</label><input id="catalog-name" maxlength="120" value="' + esc(state.catalogName) + '" placeholder="e.g. Winter Collection · December 2026" required><span class="field-hint">Use a clear name for the product batch or collection.</span></div>' +
      '<label class="dropzone ' + (file ? "has-file" : "") + '" id="source-drop"><input id="source-file-input" type="file" accept=".xlsx,.xls,.xlsm,.csv"><span class="upload-symbol">⇧</span><strong>Drop your catalog file here</strong><p>or click to browse · XLSX, XLSM, XLS or CSV · up to 25 MB</p><span class="btn btn-secondary">Choose catalog file</span></label>' +
      (file ? '<div class="file-summary"><div class="file-symbol">▤</div><div class="file-details"><b>' + esc(file.name) + '</b><small>' + fmtBytes(file.size) + ' · ' + state.sourceRows.length.toLocaleString("en-IN") + ' data rows · ' + state.sourceHeaders.length + ' columns · Sheet: ' + esc(state.sourceSheet) + '</small></div><button class="file-remove" data-action="remove-source" title="Remove file">×</button></div>' +
        '<div class="form-row"><div class="field"><label>Source worksheet</label><select id="source-sheet">' + state.sheetNames.map(n => '<option value="' + esc(n) + '" ' + (n === state.sourceSheet ? "selected" : "") + '>' + esc(n) + '</option>').join("") + '</select></div><div class="field"><label>Header row</label><input id="source-header-row" type="number" min="1" max="100" value="' + (state.headerIndex + 1) + '"><span class="field-hint">Row containing the source column names.</span></div></div>' +
        '<div class="section-head section-gap"><div><h3 class="section-title">File preview</h3><p class="section-caption">First four product rows from the selected worksheet</p></div><span class="pill pill-ready">' + state.sourceRows.length.toLocaleString("en-IN") + ' rows detected</span></div>' + renderSourcePreview() : "") +
      '<div class="wizard-footer"><span class="field-hint">Files are retained in this workspace.</span><button class="btn btn-primary" data-action="next-source" ' + (file && state.catalogName.trim() ? "" : "disabled") + '>Continue →</button></div>';
  };

  renderDestinationStep = function () {
    const markets = MARKETS.filter(m => hasMarketAccess(m.key));
    const cards = markets.map(m => {
      const items = templatesFor(m.key);
      const selected = items.some(t => state.selectedTemplateIds.includes(t.id));
      return '<button class="market-card ' + (selected ? "selected" : "") + ' ' + (items.length ? "" : "disabled") + '" data-action="select-market" data-market="' + m.key + '" ' + (items.length ? "" : 'title="Add an official category template under Marketplaces first"') + '>' +
        marketLogo(m) + '<span class="market-card-copy"><b>' + esc(m.label) + '</b><small>' + (items.length ? items.length + ' category template' + (items.length === 1 ? '' : 's') + ' configured' : 'Setup required') + '</small></span><span class="market-check">✓</span></button>';
    }).join("");
    const selectedKeys = [...new Set(state.selectedTemplateIds.map(id => state.templates.find(t => t.id === id)?.marketplace_key).filter(Boolean))];
    const configured = selectedKeys.map(key => {
      const options = templatesFor(key);
      const chosen = options.find(t => state.selectedTemplateIds.includes(t.id)) || options[0];
      return '<div class="file-summary" style="margin-bottom:8px">' + marketLogo(key) +
        '<div class="file-details"><b>' + esc(marketInfo(key).label) + '</b><small>Choose the product category template for this destination.</small></div>' +
        '<select data-market-template="' + key + '" aria-label="Category template for ' + esc(marketInfo(key).label) + '" style="max-width:260px;height:34px;padding:0 9px;border:1px solid #dfe6dc;border-radius:7px;background:#fff;font-size:10px">' +
        options.map(t => '<option value="' + esc(t.id) + '" ' + (t.id === chosen.id ? "selected" : "") + '>' + esc(t.category) + ' · ' + esc(t.template_name) + '</option>').join("") +
        '</select></div>';
    }).join("");
    return '<div class="eyebrow">STEP 02 · MARKETPLACE DESTINATIONS</div><h2 style="margin-top:10px">Choose marketplace destinations</h2>' +
      '<p>Select the marketplaces you want to prepare. Each selected destination must have an active official template configured under Marketplaces.</p>' +
      '<div class="market-grid">' + (cards || '<div class="empty-state">No marketplaces are assigned to your account.</div>') + '</div>' +
      '<div class="section-gap"><div class="section-head"><div><h3 class="section-title">Configured category templates</h3><p class="section-caption">Choose the correct product category template for every marketplace.</p></div><span class="pill ' + (selectedKeys.length ? "pill-ready" : "pill-draft") + '">' + selectedKeys.length + ' destinations selected</span></div>' +
      (configured || '<div class="empty-state" style="padding:24px"><h3>No destination selected</h3><p>Select a marketplace above. A destination is available only after its template is configured.</p></div>') + '</div>' +
      '<div class="wizard-footer"><button class="btn btn-secondary" data-action="wizard-back">← Back</button><button class="btn btn-primary" data-action="next-destinations" ' + (selectedKeys.length ? "" : "disabled") + '>Continue to template validation →</button></div>';
  };

  renderMappingStep = function () {
    if (state.inputType === "marketplace_ready") {
      const checks = (state.matchAnalysis || []).map(item =>
        '<div class="file-summary"><div class="file-symbol">✓</div><div class="file-details"><b>' + esc(item.template.marketplace_label) + ' · ' + esc(item.template.category) + '</b><small>' + item.matched + ' of ' + item.expected + ' expected headers found' +
        (item.missing.length ? ' · Missing: ' + esc(item.missing.slice(0,5).join(", ")) + (item.missing.length > 5 ? "…" : "") : ' · Header structure matched') + '</small></div>' +
        '<span class="pill ' + (item.coverage >= .95 ? "pill-ready" : "pill-review") + '">' + Math.round(item.coverage * 100) + '% match</span></div>'
      ).join("");
      return '<div class="eyebrow">STEP 03 · TEMPLATE VALIDATION</div><h2 style="margin-top:10px">Validate the existing marketplace file</h2>' +
        '<p>The uploaded workbook appears to use a marketplace template structure. Catazo will preserve the original workbook and check its headers; it will not remap or rewrite the file.</p>' +
        detectionPanel() + '<div class="section-head"><div><h3 class="section-title">Template structure checks</h3><p class="section-caption">Header coverage against each selected official template</p></div></div>' +
        checks + '<div class="alert alert-info" style="margin-top:14px">This first validation pass checks workbook structure and header coverage. Marketplace-specific mandatory values, conditional rules and seller-panel acceptance are not yet connected.</div>' +
        '<div class="wizard-footer"><button class="btn btn-secondary" data-action="wizard-back">← Back</button><button class="btn btn-primary" data-action="next-mapping">Continue to validation summary →</button></div>';
    }
    return detectionPanel() + oldRenderMappingStep();
  };

  renderExportStep = function () {
    if (state.inputType !== "marketplace_ready") {
      return oldRenderExportStep().replace("Ready to build your marketplace package", "Review your marketplace package").replace("Generate marketplace package", "Convert and prepare catalog");
    }
    const checks = (state.matchAnalysis || []);
    const passed = checks.length > 0 && checks.every(item => item.coverage >= .95) && state.sourceRows.length > 0;
    return '<div class="eyebrow">STEP 04 · VALIDATION SUMMARY</div><h2 style="margin-top:10px">Review before marking this catalog ready</h2>' +
      '<p>The original workbook will be retained unchanged. Catazo records the validation result and creates a review package for your team.</p>' +
      '<div class="stats-grid" style="grid-template-columns:repeat(3,minmax(0,1fr));margin:16px 0 20px"><div class="stat-card"><div class="stat-top">Catalog</div><strong class="stat-value" style="font-size:13px">' + esc(state.catalogName || "Untitled") + '</strong></div><div class="stat-card"><div class="stat-top">Products</div><strong class="stat-value">' + state.sourceRows.length.toLocaleString("en-IN") + '</strong></div><div class="stat-card"><div class="stat-top">File treatment</div><strong class="stat-value" style="font-size:13px">Validate only</strong></div></div>' +
      checks.map(item => '<div class="file-summary">' + marketLogo(item.template.marketplace_key) + '<div class="file-details"><b>' + esc(item.template.marketplace_label) + ' · ' + esc(item.template.category) + '</b><small>' + item.matched + '/' + item.expected + ' template headers matched</small></div><span class="pill ' + (item.coverage >= .95 ? "pill-ready" : "pill-error") + '">' + Math.round(item.coverage * 100) + '%</span></div>').join("") +
      '<div id="export-progress" style="display:none;margin-top:17px"><div class="section-head"><div><h3 id="progress-title" class="section-title">Checking catalog…</h3><p id="progress-note" class="section-caption">Running structural validation</p></div><b id="progress-pct">0%</b></div><div class="progress-bar"><span id="progress-fill" style="width:0%"></span></div></div><div id="export-result"></div>' +
      '<div class="alert alert-info" style="margin-top:14px">' + (passed ? "All selected templates have at least 95% header coverage. This is a structural check, not marketplace approval or live listing confirmation." : "One or more templates have less than 95% header coverage, or the file contains no product rows. The catalog will need attention after validation.") + '</div>' +
      '<div class="wizard-footer"><button class="btn btn-secondary" data-action="wizard-back" ' + (state.exporting ? "disabled" : "") + '>← Back</button><button class="btn btn-primary" id="build-export" data-action="build-export" ' + (state.exporting ? "disabled" : "") + '>Run template validation →</button></div>';
  };

  parseSourceFile = async function (file) {
    await oldParseSourceFile(file);
    if (!state.catalogName) state.catalogName = String(file.name || "New catalog").replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ").trim();
    state.inputType = "raw_catalog";
    state.autoDetectedType = "raw_catalog";
    state.inputTypeOverride = false;
    state.matchAnalysis = [];
    renderWizard();
  };

  prepareMappingStep = async function () {
    await oldPrepareMappingStep();
    const analysis = computeTemplateMatches();
    const looksReady = analysis.length > 0 && analysis.every(item => item.coverage >= .92);
    state.autoDetectedType = looksReady ? "marketplace_ready" : "raw_catalog";
    if (!state.inputTypeOverride) state.inputType = state.autoDetectedType;
    renderWizard();
  };

  uploadRunRecord = async function () {
    const form = new FormData();
    form.append("source_file", state.sourceFile);
    form.append("source_headers", JSON.stringify(state.sourceHeaders));
    form.append("marketplace_keys", JSON.stringify(uniqueMarkets()));
    form.append("template_ids", JSON.stringify(selectedTemplates().map(t => t.id)));
    form.append("source_rows", String(state.sourceRows.length));
    form.append("source_sheet", state.sourceSheet);
    form.append("catalog_name", String(state.catalogName || "Untitled catalog").slice(0,120));
    form.append("input_type", state.inputType || "raw_catalog");
    const result = await oldApi("/runs", { method: "POST", body: form });
    return result.run;
  };

  api = async function (url, options) {
    options = options || {};
    if (/^\/runs\/[^/]+$/.test(url) && String(options.method || "GET").toUpperCase() === "PUT" && typeof options.body === "string") {
      try {
        const body = JSON.parse(options.body);
        if (body.status === "completed" && body.catalog_status === undefined) {
          const destinations = {};
          let allReady = true;
          selectedTemplates().forEach(template => {
            const headers = state.templateCache[template.id]?.headers || [];
            const mapping = state.mappings[template.id] || {};
            const unmapped = headers.filter(field => mapping[field] === undefined || mapping[field] === null || mapping[field] === "").length;
            const needsAttention = Number(body.error_count || 0) > 0 || Number(body.review_count || 0) > 0 || unmapped > 0;
            if (needsAttention) allReady = false;
            destinations[template.marketplace_key] = {
              status: needsAttention ? "Needs Attention" : "Ready to Publish",
              category: template.category,
              template_name: template.template_name,
              products: Number(body.ready_count || state.sourceRows.length),
              unmapped_fields: unmapped
            };
          });
          body.catalog_status = allReady ? "Ready to Publish" : "Needs Attention";
          body.destination_status = destinations;
          options = Object.assign({}, options, { body: JSON.stringify(body) });
        }
      } catch (_) {}
    }
    return oldApi(url, options);
  };

  async function validateReadyFile() {
    if (state.exporting) return;
    const selected = selectedTemplates();
    if (!state.sourceFile || !state.sourceRows.length || !selected.length) return toast("Upload a catalog with product rows and choose at least one configured destination.", true);
    state.exporting = true;
    if ($("#build-export")) $("#build-export").disabled = true;
    $("#export-result").innerHTML = "";
    try {
      updateProgress(8, "Saving catalog", "Recording the original file and selected marketplace templates.");
      const run = await uploadRunRecord();
      state.createdRun = run;
      const zip = new JSZip();
      const manifest = [];
      const destinations = {};
      let missingTotal = 0;
      let allPassed = state.matchAnalysis.length > 0;
      state.matchAnalysis.forEach(item => {
        const pass = item.coverage >= .95 && state.sourceRows.length > 0;
        if (!pass) allPassed = false;
        missingTotal += item.missing.length;
        destinations[item.template.marketplace_key] = {
          status: pass ? "Ready to Publish" : "Needs Attention",
          category: item.template.category,
          template_name: item.template.template_name,
          matched_headers: item.matched,
          expected_headers: item.expected,
          products: state.sourceRows.length
        };
        const folder = "marketplaces/" + item.template.marketplace_key + "/";
        zip.file(folder + state.sourceFile.name, state.sourceFile);
        manifest.push({
          type: "template_validation",
          marketplace: item.template.marketplace_label,
          category: item.template.category,
          original_file: folder + state.sourceFile.name,
          products: state.sourceRows.length,
          matched_headers: item.matched,
          expected_headers: item.expected,
          status: pass ? "Ready to Publish" : "Needs Attention"
        });
      });
      const status = allPassed ? "Ready to Publish" : "Needs Attention";
      zip.file("README.txt", [
        "CATAZO · TEMPLATE VALIDATION",
        "Catalog: " + state.catalogName,
        "Original file: " + state.sourceFile.name,
        "Product rows: " + state.sourceRows.length,
        "Validation outcome: " + status,
        "",
        "The original workbook is included unchanged in each marketplace folder.",
        "This pass checks header structure and coverage only; it does not verify every marketplace business rule, seller-panel acceptance or live publication."
      ].join("\n"));
      updateProgress(75, "Finishing validation", "Recording structural checks for each marketplace.");
      await api("/runs/" + run.id, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          status: "completed",
          catalog_status: status,
          destination_status: destinations,
          ready_count: allPassed ? state.sourceRows.length : 0,
          review_count: allPassed ? 0 : state.sourceRows.length,
          error_count: missingTotal,
          output_manifest: manifest
        })
      });
      const blob = await zip.generateAsync({ type: "blob", compression: "DEFLATE", compressionOptions: { level: 5 } });
      state.exportBlob = blob;
      state.exportName = String(state.catalogName || "Catazo_Catalog").replace(/[^a-z0-9_-]+/gi,"_") + "_validated_files.zip";
      await refreshData();
      updateProgress(100, "Validation complete", status === "Ready to Publish" ? "The original workbook passed the header-coverage check." : "Review missing template headers before marketplace submission.");
      $("#export-result").innerHTML = '<div class="file-summary" style="margin-top:15px"><div class="file-symbol">' + (allPassed ? "✓" : "!") + '</div><div class="file-details"><b>' + (allPassed ? "Catalog is ready for review" : "Catalog needs attention") + '</b><small>' + state.sourceRows.length.toLocaleString("en-IN") + ' product rows · original workbook preserved · ' + missingTotal + ' missing template headers across destinations</small></div><button class="btn btn-primary" id="download-export">Download ZIP ↓</button></div>' +
        '<div class="alert alert-info" style="margin-top:10px">Catazo has checked the file structure only. It has not submitted products to a marketplace or confirmed that they are live.</div>';
      $("#download-export").addEventListener("click", () => downloadBlob(state.exportBlob, state.exportName));
      toast("Template validation completed.");
    } catch (error) {
      console.error(error);
      toast(error.message || "Template validation failed.", true);
      $("#export-result").innerHTML = '<div class="alert" style="margin-top:15px;color:#994b43;background:#fff0ee">' + esc(error.message || "Validation failed.") + '</div>';
    } finally {
      state.exporting = false;
      if ($("#build-export")) $("#build-export").disabled = false;
    }
  }

  runExport = async function () {
    if (state.inputType === "marketplace_ready") return validateReadyFile();
    return oldRunExport();
  };

  renderWizard = function () {
    const step = state.currentStep || 1;
    const steps = [["01","Catalog details"],["02","Marketplaces"],["03","Template validation"],["04","Prepare"]];
    const nav = '<div class="wizard-steps">' + steps.map((s,i) => '<div class="step ' + (step === i+1 ? "active" : step > i+1 ? "done" : "") + '"><span class="step-num">' + (step > i+1 ? "✓" : s[0]) + '</span><span>' + s[1] + '</span></div>').join("") + '</div>';
    let body = step === 1 ? renderSourceStep() : step === 2 ? renderDestinationStep() : step === 3 ? renderMappingStep() : renderExportStep();
    $("#view").innerHTML = '<div class="wizard-head">' + setPageHeading("ADD CATALOG", step === 1 ? "Create a catalog batch" : step === 2 ? "Select destinations" : step === 3 ? "Check the template" : "Prepare your catalog", "A single workflow from file upload to marketplace-ready preparation.") + '</div>' + nav + '<section class="wizard-card">' + body + '</section>';
    if (step === 3 && state.inputType === "raw_catalog") wireMappingControls();
  };

  handleAction = async function (action, el) {
    if (action === "catalog-tab") {
      state.catalogTab = el.dataset.tab === "validation" ? "validation" : "catalogs";
      return renderCatalogHistory();
    }
    if (action === "view-catalog") return showCatalogDetail(el.dataset.id);
    if (action === "open-validation") {
      $("#modal-root").innerHTML = "";
      state.catalogTab = "validation";
      return setView("history");
    }
    if (action === "open-catalogs") {
      state.catalogTab = "catalogs";
      return setView("history");
    }
    if (action === "add-catalog" || action === "start-run") {
      state.catalogName = "";
      state.inputType = "raw_catalog";
      state.autoDetectedType = "raw_catalog";
      state.inputTypeOverride = false;
      state.matchAnalysis = [];
      state.catalogTab = "catalogs";
      return oldHandleAction("start-run", el);
    }
    if (action === "next-source" && !String(state.catalogName || "").trim()) return toast("Enter a catalog name before continuing.", true);
    return oldHandleAction(action, el);
  };

  document.addEventListener("input", function (event) {
    if (event.target && event.target.id === "catalog-name") {
      state.catalogName = event.target.value.slice(0,120);
      const next = $('[data-action="next-source"]');
      if (next) next.disabled = !state.sourceFile || !state.catalogName.trim();
    }
  });
  document.addEventListener("change", function (event) {
    if (event.target && event.target.name === "catazo-input-type") {
      state.inputType = event.target.value === "marketplace_ready" ? "marketplace_ready" : "raw_catalog";
      state.inputTypeOverride = true;
      renderWizard();
    }
    const templateSelect = event.target && event.target.closest("[data-market-template]");
    if (templateSelect) {
      const marketKey = templateSelect.dataset.marketTemplate;
      const templateId = templateSelect.value;
      state.selectedTemplateIds = state.selectedTemplateIds.filter(id => {
        const item = state.templates.find(t => t.id === id);
        return !item || item.marketplace_key !== marketKey;
      });
      if (templateId) state.selectedTemplateIds.push(templateId);
      state.mappingMarketIdx = 0;
      renderWizard();
    }
  });

  renderOverview = function () {
    oldRenderOverview();
    const view = $("#view");
    if (!view) return;
    view.innerHTML = view.innerHTML.replaceAll("New catalog conversion", "Add catalog").replaceAll("Start your first conversion", "Add your first catalog");
  };
  const marketplaceNav = $('[data-view="templates"]');
  if (marketplaceNav) marketplaceNav.innerHTML = '<span class="nav-icon">▤</span>Marketplaces';
})();