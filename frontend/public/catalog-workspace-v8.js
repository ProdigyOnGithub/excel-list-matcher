/* Catazo v9 — streamlined operations and dual-entry Media Studio. */
(function () {
  const priorSetView = setView;
  const priorHandleAction = handleAction;
  const priorRenderWizard = renderWizard;
  const priorParseSourceFile = parseSourceFile;

  Object.assign(state, {
    mediaMode: "existing",
    mediaMarketplace: "",
    mediaCatalogId: "",
    mediaSearch: "",
    mediaMatches: [],
    mediaSku: null,
    mediaAssets: [],
    mediaAttachMarketplace: "",
    mediaAttachCatalogId: "",
    mediaAttachSearch: "",
    mediaAttachMatches: [],
    mediaAttachTarget: null,
    mediaAttachSelected: [],
    validationMarketplace: "",
    validationTemplate: "",
    overviewPreset: "30d",
    overviewFrom: "",
    overviewTo: "",
    catalogSearch: "",
    catalogMarketplaceFilter: "",
    catalogPublicationFilter: "",
    catalogDateFrom: "",
    catalogDateTo: "",
    catalogAppliedFilters: { search:"", marketplace:"", publication:"", from:"", to:"" },
    mediaUploadName: "",
    mediaUploadMarketplace: ""
  });

  function v9nav(view, label) {
    state.view = view;
    if (typeof updateNavigationAccess === "function") updateNavigationAccess();
    if (window.CatazoSidebar && typeof window.CatazoSidebar.setActive === "function") {
      window.CatazoSidebar.setActive(view);
    } else {
      $$(".nav-item").forEach(el => el.classList.toggle("active", el.dataset.view === view));
    }
    const crumb = $("#crumb-current");
    if (crumb) crumb.textContent = label || view;
  }
  function v9pill(value) {
    const v = String(value || "Draft"), s = v.toLowerCase();
    const cls = s.includes("approved") || s.includes("ready") || s.includes("in catazo") ? "pill-ready" :
      s.includes("reject") || s.includes("attention") || s.includes("failed") ? "pill-error" :
      s.includes("review") || s.includes("pending") || s.includes("required") ? "pill-review" : "pill-draft";
    return '<span class="pill ' + cls + '">' + esc(v) + '</span>';
  }
  function catalogRuns() {
    return (state.runs || []).filter(r => r.input_type === "marketplace_ready" || Number(r.indexed_product_count || 0) > 0);
  }
  function marketplacesInCatalogs() {
    const keys = [...new Set(catalogRuns().flatMap(r => Array.isArray(r.marketplace_keys) ? r.marketplace_keys : []))];
    return MARKETS.filter(m => keys.includes(m.key) && hasMarketAccess(m.key));
  }
  const DEMO_CATALOGS = [
    { id:"demo-myntra-footwear", catalog_name:"Myntra · Winter Footwear Collection", marketplace_keys:["myntra"], indexed_product_count:1240, catalog_status:"Demo sample", updated_at:"2026-12-18T10:30:00Z", source_filename:"Illustrative sample workbook", _sample:true },
    { id:"demo-flipkart-home", catalog_name:"Flipkart · Home & Living Essentials", marketplace_keys:["flipkart"], indexed_product_count:820, catalog_status:"Demo sample", updated_at:"2026-12-16T08:15:00Z", source_filename:"Illustrative sample workbook", _sample:true },
    { id:"demo-nykaa-beauty", catalog_name:"Nykaa · Beauty & Personal Care", marketplace_keys:["nykaa"], indexed_product_count:460, catalog_status:"Demo sample", updated_at:"2026-12-12T12:00:00Z", source_filename:"Illustrative sample workbook", _sample:true },
    { id:"demo-myntra-apparel", catalog_name:"Myntra · Women’s Everyday Apparel", marketplace_keys:["myntra"], indexed_product_count:2150, catalog_status:"Demo sample", updated_at:"2026-12-09T07:45:00Z", source_filename:"Illustrative sample workbook", _sample:true }
  ];

  function renderManageCatalogs() {
    const realCatalogs = catalogRuns().map(run => Object.assign({}, run, { _sample:false }));
    const samples = DEMO_CATALOGS.filter(row => (row.marketplace_keys || []).some(key => hasMarketAccess(key)));
    const allCatalogs = realCatalogs.concat(samples);
    const marketKeys = [...new Set(allCatalogs.flatMap(row => Array.isArray(row.marketplace_keys) ? row.marketplace_keys : []))];
    const applied = state.catalogAppliedFilters || { search:"", marketplace:"", publication:"", from:"", to:"" };
    const search = String(applied.search || "").trim().toLowerCase();
    const marketFilter = applied.marketplace || "";
    const publicationFilter = applied.publication || "";
    const filtered = allCatalogs.filter(row => {
      const name = String(row.catalog_name || row.source_filename || "").toLowerCase();
      const matchesSearch = !search || name.includes(search) || String(row.source_filename || "").toLowerCase().includes(search);
      const matchesMarket = !marketFilter || (row.marketplace_keys || []).includes(marketFilter);
      const destinationValues = row.destination_status && typeof row.destination_status === "object"
        ? Object.values(row.destination_status).map(value => typeof value === "string" ? value : value?.status || "")
        : [];
      const statusValues = [row.catalog_status || "", ...destinationValues].map(value => String(value).trim().toLowerCase());
      const isPublished = statusValues.some(value => value === "published" || value === "partially published");
      const matchesPublication = !publicationFilter || (!row._sample && (publicationFilter === "published" ? isPublished : !isPublished));
      const updatedValue = row.updated_at || row.created_at;
      const updatedDay = updatedValue ? localDate(new Date(updatedValue)) : "";
      const matchesFrom = !applied.from || (updatedDay && updatedDay >= applied.from);
      const matchesTo = !applied.to || (updatedDay && updatedDay <= applied.to);
      return matchesSearch && matchesMarket && matchesPublication && matchesFrom && matchesTo;
    });
    // Keep a predictable default order: recently updated catalogs first.
    filtered.sort((a,b) => new Date(b.updated_at || b.created_at || 0).getTime() - new Date(a.updated_at || a.created_at || 0).getTime());
    const rows = filtered.map(run => {
      const keys = Array.isArray(run.marketplace_keys) ? run.marketplace_keys : [];
      const count = Number(run.indexed_product_count || 0);
      const catalogStatus = run._sample ? "Demo sample" : (count > 0 && String(run.catalog_status || "").toLowerCase() === "processing"
        ? "In Catazo"
        : (run.catalog_status || (run.status === "completed" ? "In Catazo" : "Processing")));
      const title = esc(run.catalog_name || run.source_filename || "Untitled catalog");
      const nameCell = '<b class="table-primary">' + title + (run._sample ? ' <span class="v10-demo-tag">DEMO</span>' : '') + '</b><small class="table-muted">' + (run._sample ? 'Illustrative sample · not saved to your workspace' : esc(run.source_filename || "")) + '</small>';
      const action = run._sample ? '<span class="table-muted">Sample only</span>' : '<button class="small-link" data-action="v7-open-catalog" data-id="' + esc(run.id) + '">Open catalog →</button>';
      return '<tr class="' + (run._sample ? "v10-demo-row" : "") + '"><td>' + nameCell + '</td>' +
        '<td><div class="market-stack">' + keys.map(k => marketLogo(k)).join("") + '</div></td>' +
        '<td>' + count.toLocaleString("en-IN") + '</td><td>' + v9pill(catalogStatus) + '</td>' +
        '<td>' + fmtDate(run.updated_at || run.created_at) + '</td><td>' + action + '</td></tr>';
    }).join("");
    const marketOptions = marketKeys.map(key => '<option value="' + esc(key) + '" ' + (state.catalogMarketplaceFilter === key ? "selected" : "") + '>' + esc(marketInfo(key).label) + '</option>').join("");
    const publicationOptions = '<option value="">All publication statuses</option>' +
      '<option value="in_catazo" ' + (state.catalogPublicationFilter === "in_catazo" ? "selected" : "") + '>In Catazo</option>' +
      '<option value="published" ' + (state.catalogPublicationFilter === "published" ? "selected" : "") + '>Published to marketplace</option>';
    const controls = '<div class="v11-catalog-filters">' +
      '<div class="v11-filter-field v11-search-field"><input id="v10-catalog-search" type="search" aria-label="Catalog name" value="' + esc(state.catalogSearch || "") + '" placeholder="Search catalog names…"></div>' +
      '<div class="v11-filter-field"><select id="v10-catalog-market" aria-label="Marketplace"><option value="">All marketplaces</option>' + marketOptions + '</select></div>' +
      '<div class="v11-filter-field"><select id="v10-catalog-publication" aria-label="Publication status">' + publicationOptions + '</select></div>' +
      '<div class="v11-filter-field v11-date-range"><div class="v11-date-inputs"><input id="v11-catalog-from" type="date" aria-label="Last updated from" value="' + esc(state.catalogDateFrom || "") + '"><span>to</span><input id="v11-catalog-to" type="date" aria-label="Last updated to" value="' + esc(state.catalogDateTo || "") + '"></div></div>' +
      '<button class="btn btn-primary v11-filter-go" data-action="v11-apply-catalog-filters">Go</button>' +
      '</div>';
    $("#view").innerHTML = setPageHeading("CATALOG OPERATIONS", "Manage Catalogs", "Import marketplace-ready workbooks and manage products within each catalog.",
      canProcess() ? '<button class="btn btn-primary v10-add-catalog" data-action="v7-new-catalog">＋ Add Catalog</button>' : "") +
      controls +
      '<section class="panel panel-pad v9-list-panel">' +
      (rows ? '<div class="table-wrap"><table class="data-table"><thead><tr><th>Catalog</th><th>Marketplace</th><th>Products in Catazo</th><th>Status</th><th>Last updated</th><th></th></tr></thead><tbody>' + rows + '</tbody></table></div>' :
        '<div class="empty-state"><div class="empty-icon">▧</div><h3>No matching catalogs</h3><p>Change your filters to see other catalogs.</p></div>') +
      '<p class="v10-demo-note">Demo rows are illustrative only. They are not saved in your workspace and are excluded from Overview totals.</p></section>';
  }

  function localDate(value) {
    const d = value instanceof Date ? value : new Date(value);
    return d.getFullYear() + "-" + String(d.getMonth()+1).padStart(2,"0") + "-" + String(d.getDate()).padStart(2,"0");
  }
  function overviewRange() {
    const now = new Date();
    const today = localDate(now);
    const preset = state.overviewPreset || "30d";
    let from = today;
    if (preset === "7d" || preset === "30d" || preset === "90d" || preset === "12m") {
      const days = preset === "7d" ? 6 : preset === "30d" ? 29 : preset === "90d" ? 89 : 364;
      const start = new Date(now);
      start.setDate(start.getDate() - days);
      from = localDate(start);
    } else if (preset === "all") {
      from = "2000-01-01";
    } else {
      from = state.overviewFrom || localDate(new Date(now.getFullYear(),now.getMonth(),now.getDate()-29));
      state.overviewFrom = from;
      state.overviewTo = state.overviewTo || today;
      return { from, to: state.overviewTo, preset };
    }
    return { from, to: today, preset };
  }
  function chartHtml(title, timeline, key, label) {
    const grouped = {};
    (timeline || []).forEach(row => {
      const period = String(row.period || "");
      grouped[period] ||= { total:0, markets:{} };
      const value = Number(row[key] || 0);
      grouped[period].total += value;
      grouped[period].markets[row.marketplace_key] = (grouped[period].markets[row.marketplace_key] || 0) + value;
    });
    const items = Object.keys(grouped).sort().map(period => ({ period, ...grouped[period] }));
    const max = Math.max(1, ...items.map(item => item.total));
    if (!items.length) return '<section class="panel panel-pad v10-chart-panel"><div><h2 class="section-title">' + title + '</h2><p class="section-caption">No activity in the selected date range.</p></div></section>';
    const every = Math.max(1, Math.ceil(items.length / 9));
    const bars = items.map((item,index) => {
      const height = Math.max(3, Math.round(item.total / max * 100));
      const marketTip = Object.entries(item.markets).map(([market,value]) => marketInfo(market).label + ': ' + value).join(' · ');
      const displayPeriod = item.period.length >= 10 ? item.period.slice(5) : item.period;
      const tick = index % every === 0 || index === items.length - 1 ? displayPeriod : "";
      return '<div class="v10-chart-column" title="' + esc(item.period + ' · ' + item.total + ' ' + label + (marketTip ? ' · ' + marketTip : '')) + '"><div class="v10-chart-value">' + (item.total ? item.total.toLocaleString("en-IN") : "") + '</div><div class="v10-chart-track"><i style="height:' + height + '%"></i></div><small>' + esc(tick) + '</small></div>';
    }).join("");
    return '<section class="panel panel-pad v10-chart-panel"><div class="v10-chart-heading"><div><h2 class="section-title">' + title + '</h2><p class="section-caption">' + items.length + ' active time buckets · Hover a bar for marketplace details.</p></div><b>' + items.reduce((sum,item)=>sum+item.total,0).toLocaleString("en-IN") + '</b></div><div class="v10-chart-bars">' + bars + '</div></section>';
  }
  async function loadOverviewTeamAccessPanel() {
    const list = document.getElementById("overview-team-access-list");
    const summary = document.getElementById("overview-team-access-summary");
    if (!list || !summary || !isTeamAdmin()) return;
    try {
      const result = await api("/team");
      if (!list.isConnected) return;
      const members = Array.isArray(result.members) ? result.members : [];
      const active = members.filter(member => member.status === "active").length;
      const pending = members.filter(member => member.status === "pending").length;
      summary.textContent = (active + pending) + " people · " + active + " active · " + pending + " pending";
      const rows = members.map(member => {
        const name = member.full_name || String(member.email || "Teammate").split("@")[0];
        const keys = Array.isArray(member.marketplace_keys) ? member.marketplace_keys : [];
        const scope = ["owner", "admin"].includes(member.role)
          ? "All marketplaces"
          : (keys.length
            ? '<div class="overview-team-market-marks">' + keys.map(key => teamMarketplaceLogo(marketInfo(key))).join("") + "</div>"
            : '<span class="overview-team-muted">No marketplaces</span>');
        const status = member.status === "active" ? ["Active", "pill-ready"]
          : member.status === "pending" ? ["Invitation pending", "pill-draft"]
          : ["Deactivated", "pill-error"];
        return '<tr><td><div class="overview-team-person"><b>' + esc(name) + '</b><small>' + esc(member.email || "") + '</small></div></td><td><span class="role-pill">' + esc(roleName(member.role)) + '</span></td><td>' + scope + '</td><td><span class="pill ' + status[1] + '">' + status[0] + '</span></td></tr>';
      }).join("");
      list.innerHTML = rows
        ? '<div class="table-wrap"><table class="overview-team-table"><thead><tr><th>Team member</th><th>Role</th><th>Marketplace access</th><th>Status</th></tr></thead><tbody>' + rows + "</tbody></table></div>"
        : '<div class="overview-team-empty">No teammates have been invited yet.</div>';
    } catch (error) {
      if (list.isConnected) list.innerHTML = '<div class="overview-team-empty">Team access details could not be loaded.</div>';
    }
  }

  async function renderOverviewDashboard() {
    v9nav("overview", "Overview");
    $("#view").innerHTML = '<div class="loading-state"><span class="spinner"></span> Loading workspace metrics…</div>';
    try {
      const range = overviewRange();
      if (!/^\d{4}-\d{2}-\d{2}$/.test(range.from) || !/^\d{4}-\d{2}-\d{2}$/.test(range.to) || range.from > range.to) {
        throw new Error("Choose a valid date range. The start date must be on or before the end date.");
      }
      const suffix = "&date_from=" + encodeURIComponent(range.from) + "&date_to=" + encodeURIComponent(range.to);
      const [unused, catalogData, mediaData] = await Promise.all([
        refreshData(),
        api("/runs?summary=1" + suffix),
        api("/media?summary=1" + suffix)
      ]);
      // Platform Admin access is established once during authenticated app startup.
      // Do not re-fetch it here: an Overview-only refresh could overwrite the
      // already verified entitlement and hide the shared sidebar entry.
      updateNavigationAccess();
      const catalogSummary = catalogData.summary || {};
      const mediaStats = mediaData.stats || {};
      const catalogMarkets = catalogData.marketplaces || [];
      const imageMarkets = mediaData.marketplaces || [];
      const catalogByMarket = Object.fromEntries(catalogMarkets.map(row => [row.marketplace_key,row]));
      const imagesByMarket = Object.fromEntries(imageMarkets.map(row => [row.marketplace_key,Number(row.generated || 0)]));
      const allKeys = [...new Set([...Object.keys(catalogByMarket),...Object.keys(imagesByMarket)])];
      const orderedKeys = MARKETS.filter(m => allKeys.includes(m.key)).map(m => m.key).concat(allKeys.filter(key => !MARKETS.some(m => m.key === key)));
      const marketRows = orderedKeys.map(key => {
        const c = catalogByMarket[key] || {};
        return '<tr><td><span class="v10-market-cell">' + marketLogo(key) + '</span></td><td>' + Number(c.catalog_count || 0).toLocaleString("en-IN") + '</td><td>' + Number(c.product_count || 0).toLocaleString("en-IN") + '</td><td>' + Number(imagesByMarket[key] || 0).toLocaleString("en-IN") + '</td></tr>';
      }).join("");
      const periodOptions = '<option value="7d" ' + (range.preset === "7d" ? "selected" : "") + '>Last 7 days</option><option value="30d" ' + (range.preset === "30d" ? "selected" : "") + '>Last 30 days</option><option value="90d" ' + (range.preset === "90d" ? "selected" : "") + '>Last 90 days</option><option value="12m" ' + (range.preset === "12m" ? "selected" : "") + '>Last 12 months</option><option value="all" ' + (range.preset === "all" ? "selected" : "") + '>All time</option><option value="custom" ' + (range.preset === "custom" ? "selected" : "") + '>Custom range</option>';
      const dateInputs = range.preset === "custom" ? '<label class="v11-date-field"><span>From</span><input type="date" id="v10-overview-from" value="' + esc(range.from) + '"></label><label class="v11-date-field"><span>To</span><input type="date" id="v10-overview-to" value="' + esc(range.to) + '"></label>' : '';
      const dateControl = '<div class="v11-overview-period"><label for="v10-overview-range">Reporting period</label><select id="v10-overview-range">' + periodOptions + '</select>' + dateInputs + (range.preset === "custom" ? '<button class="btn btn-secondary" data-action="v10-apply-range">Apply</button>' : '') + '</div>';
      const listings = Number(catalogSummary.total_products || 0);
      const catalogs = Number(catalogSummary.total_catalogs || 0);
      const generated = Number(mediaStats.generated || 0);
      const catalogTimeline = chartHtml("Catalogs added over time", catalogData.timeline || [], "catalog_count", "catalogs");
      const imageTimeline = chartHtml("AI images generated over time", mediaData.timeline || [], "generated", "AI images");
      const teamPanel = isTeamAdmin()
        ? '<section class="panel panel-pad overview-team-panel"><div class="v10-section-heading"><div><h2 class="section-title">Team access</h2><p class="section-caption">People who can access this workspace, their roles and marketplace scope.</p></div><span class="overview-team-summary" id="overview-team-access-summary">Loading team…</span></div><div id="overview-team-access-list"><div class="loading-state">Loading team access…</div></div><div class="overview-team-footer"><button class="link-btn" data-action="open-team">Manage team →</button></div></section>'
        : "";
      $("#view").innerHTML = setPageHeading("CATALOG OPERATIONS", "Overview", "A marketplace-level view of catalog activity, managed products and AI image generation.", dateControl) +
        '<div class="v10-overview-kpis">' +
          '<section class="panel panel-pad v9-kpi"><span>Catalogs added</span><strong>' + catalogs.toLocaleString("en-IN") + '</strong><small>Managed catalogs uploaded in this period</small></section>' +
          '<section class="panel panel-pad v9-kpi"><span>Products managed</span><strong>' + listings.toLocaleString("en-IN") + '</strong><small>Indexed product records across those catalogs</small></section>' +
          '<section class="panel panel-pad v9-kpi"><span>AI images generated</span><strong>' + generated.toLocaleString("en-IN") + '</strong><small>Generated image variations in this period</small></section>' +
        '</div>' +
        '<section class="panel panel-pad v10-market-breakdown"><div class="v10-section-heading"><div><h2 class="section-title">Marketplace breakdown</h2><p class="section-caption">Catalogs, indexed products and AI images in the selected period.</p></div></div>' +
          (marketRows ? '<div class="table-wrap"><table class="data-table"><thead><tr><th>Marketplace</th><th>Catalogs</th><th>Products</th><th>AI images generated</th></tr></thead><tbody>' + marketRows + '</tbody></table></div>' : '<div class="empty-state" style="padding:18px"><p>No marketplace catalog or AI image activity in this period.</p></div>') +
        '</section>' +
        '<div class="v10-chart-grid">' + catalogTimeline + imageTimeline + '</div>' + teamPanel;
      if (isTeamAdmin()) loadOverviewTeamAccessPanel();
    } catch (error) {
      $("#view").innerHTML = '<div class="alert alert-error">' + esc(error.message || "Could not load the overview.") + '</div>';
    }
  }

  function activeTemplates() {
    return (state.templates || []).filter(t => t.active !== false && hasMarketAccess(t.marketplace_key));
  }
  function validationSetupHtml() {
    const templates = activeTemplates();
    const markets = MARKETS.filter(m => templates.some(t => t.marketplace_key === m.key));
    if (!state.validationMarketplace || !markets.some(m => m.key === state.validationMarketplace)) {
      state.validationMarketplace = markets[0]?.key || "";
    }
    const options = templates.filter(t => t.marketplace_key === state.validationMarketplace);
    if (!options.some(t => t.id === state.validationTemplate)) state.validationTemplate = options[0]?.id || "";
    state.selectedTemplateIds = state.validationTemplate ? [state.validationTemplate] : [];
    const marketOptions = markets.map(m => '<option value="' + esc(m.key) + '" ' + (m.key === state.validationMarketplace ? "selected" : "") + '>' + esc(m.label) + '</option>').join("");
    const categoryOptions = options.map(t => '<option value="' + esc(t.id) + '" ' + (t.id === state.validationTemplate ? "selected" : "") + '>' + esc(t.category) + ' · ' + esc(t.template_name) + '</option>').join("");
    const file = state.sourceFile;
    return setPageHeading("CATALOG PREPARATION", "Template Validation", "Name the catalog, choose its marketplace and category template, then upload the raw source file.") +
      '<section class="panel panel-pad v9-validation-setup">' +
        '<div class="form-row"><div class="field"><label for="v9-validation-name">Catalog name</label><input id="v9-validation-name" maxlength="120" value="' + esc(state.catalogName || "") + '" placeholder="e.g. Winter collection · December 2026"></div>' +
        '<div class="field"><label for="v9-validation-market">Marketplace</label><select id="v9-validation-market">' + (marketOptions || '<option value="">No marketplace templates configured</option>') + '</select></div></div>' +
        '<div class="field"><label for="v9-validation-template">Category template</label><select id="v9-validation-template">' + (categoryOptions || '<option value="">No active category templates for this marketplace</option>') + '</select></div>' +
        '<label class="dropzone ' + (file ? "has-file" : "") + '" for="v9-validation-file"><input id="v9-validation-file" type="file" accept=".xlsx,.xls,.xlsm,.csv"><span class="upload-symbol">⇧</span><strong>' + (file ? esc(file.name) : "Drop your raw source file here") + '</strong><p>XLSX, XLSM or CSV · Upload the unformatted source catalog.</p><span class="btn btn-secondary">Choose source file</span></label>' +
        (file ? '<div class="file-summary"><div class="file-symbol">▤</div><div class="file-details"><b>' + esc(file.name) + '</b><small>' + fmtBytes(file.size) + ' · ' + Number(state.sourceRows.length || 0).toLocaleString("en-IN") + ' rows · ' + (state.sourceHeaders || []).length + ' columns</small></div><button class="file-remove" data-action="v9-clear-validation-file">×</button></div>' : '') +
        (!templates.length ? '<div class="alert alert-info">No active category templates are configured for your accessible marketplaces. Set up an official template in <button type="button" class="small-link" data-action="open-templates">Marketplaces</button> first.</div>' : '') +
        '<div class="wizard-footer"><span class="field-hint">The source file is preserved; validation creates a separate output workbook.</span><button class="btn btn-primary" data-action="v9-validation-proceed" ' + (!file || !state.catalogName?.trim() || !state.validationTemplate ? "disabled" : "") + '>Continue to field mapping →</button></div>' +
      '</section>';
  }

  const priorRenderWizardWithValidation = renderWizard;
  renderWizard = function () {
    if (state.validationMode && !state.productWorkflow && (state.currentStep || 1) === 1) {
      $("#view").innerHTML = validationSetupHtml();
      return;
    }
    priorRenderWizardWithValidation();
    if (state.validationMode && !state.productWorkflow) {
      const bar = $("#view .wizard-steps");
      if (bar) bar.style.display = "none";
      const heading = $("#view .page-title");
      const subtitle = $("#view .page-subtitle");
      if (heading) heading.textContent = "Template Validation";
      if (subtitle) subtitle.textContent = "Map raw source fields into the selected marketplace category template and validate the output.";
    }
  };

  function setMediaMode(mode) {
    state.mediaMode = mode === "upload" ? "upload" : "existing";
    state.mediaSku = null;
    state.mediaMatches = [];
    state.mediaAssets = [];
    state.mediaSearch = "";
    state.mediaAttachTarget = null;
    state.mediaAttachMatches = [];
    state.mediaAttachSelected = [];
    renderMediaStudio();
  }
  function mediaAssetCard(asset) {
    const status = asset.review_status === "approved" ? "Approved" : asset.review_status === "rejected" ? "Rejected" : "Needs review";
    const unassignedApproved = !asset.product_id && asset.review_status === "approved" && state.mediaMode === "upload";
    const name = asset.asset_name || asset.view_key || "Product image";
    return '<article class="media-review-card v9-media-card">' +
      '<div class="media-review-image">' + (asset.asset_url ? '<img src="' + esc(asset.asset_url) + '" alt="' + esc(name) + '" loading="lazy">' : '<div class="media-image-missing">Image unavailable</div>') + '</div>' +
      '<div class="media-review-copy"><div class="media-card-top"><b>' + esc(name) + '</b>' + v9pill(status) + '</div>' +
      '<small>' + esc(asset.sku || (asset.product_id ? "Linked to listing" : "Unassigned upload")) + ' · ' + esc(asset.marketplace_key ? marketInfo(asset.marketplace_key).label : "Marketplace not assigned") + ' · ' + (asset.asset_type === "ai_generated" ? "AI-generated variation" : "Source image") + '</small>' +
      '<label class="v9-name-field"><span>Image name</span><input type="text" maxlength="160" data-v9-asset-name="' + esc(asset.id) + '" value="' + esc(name) + '"></label></div>' +
      (asset.review_status === "pending_review" && canProcess() ? '<div class="media-card-actions"><button class="btn btn-secondary" data-action="v9-reject-media" data-id="' + esc(asset.id) + '">Reject</button><button class="btn btn-primary" data-action="v9-approve-media" data-id="' + esc(asset.id) + '">Approve</button></div>' : '') +
      (asset.asset_type === "original" && canProcess() ? '<div class="media-generate-row"><span class="field-hint">Create 3 draft views</span><button class="small-link" data-action="v9-generate-media" data-id="' + esc(asset.id) + '">Generate 3 variations →</button></div>' : '') +
      (unassignedApproved ? '<div class="v10-assign-action"><button class="btn btn-secondary" data-action="v10-open-assign" data-id="' + esc(asset.id) + '">Assign to SKU →</button></div>' : '') +
      '</article>';
  }

  function mediaSearchResults(matches, action) {
    return matches.map(m => '<div class="media-sku-match"><div><b>' + esc(m.sku) + '</b><small>' + esc(m.title || m.product_key) + ' · ' + esc(m.catalog_name || "Catalog") + ' · ' + esc(marketInfo(m.marketplace_key).label) + ' · ' + esc(m.category || "") + '</small></div><button class="small-link" data-action="' + action + '" data-product="' + esc(m.product_id) + '" data-variant="' + esc(m.variant_id) + '" data-market="' + esc(m.marketplace_key) + '">Select →</button></div>').join("");
  }
  function renderMediaStudio() {
    const markets = marketplacesInCatalogs();
    const uploadMarkets = MARKETS.filter(m => hasMarketAccess(m.key));
    if (!state.mediaMarketplace || !markets.some(m => m.key === state.mediaMarketplace)) state.mediaMarketplace = markets[0]?.key || "";
    if (!state.mediaUploadMarketplace || !uploadMarkets.some(m => m.key === state.mediaUploadMarketplace)) state.mediaUploadMarketplace = uploadMarkets[0]?.key || "";
    const marketRuns = catalogRuns().filter(r => (r.marketplace_keys || []).includes(state.mediaMarketplace));
    if (!marketRuns.some(r => r.id === state.mediaCatalogId)) state.mediaCatalogId = marketRuns[0]?.id || "";
    const attachMarkets = markets;
    if (!state.mediaAttachMarketplace || !attachMarkets.some(m => m.key === state.mediaAttachMarketplace)) state.mediaAttachMarketplace = attachMarkets[0]?.key || "";
    const attachRuns = catalogRuns().filter(r => (r.marketplace_keys || []).includes(state.mediaAttachMarketplace));
    if (!attachRuns.some(r => r.id === state.mediaAttachCatalogId)) state.mediaAttachCatalogId = attachRuns[0]?.id || "";
    const selected = state.mediaSku;
    const modeTabs = '<div class="v9-media-mode-row"><button class="v9-media-mode ' + (state.mediaMode === "existing" ? "active" : "") + '" data-action="v9-media-mode" data-mode="existing"><b>Choose an existing listing</b><small>Fetch its saved product image automatically</small></button><button class="v9-media-mode ' + (state.mediaMode === "upload" ? "active" : "") + '" data-action="v9-media-mode" data-mode="upload"><b>Upload images</b><small>Start with image files and link a SKU after approval</small></button></div>';
    let content = "";
    if (state.mediaMode === "existing") {
      const marketOptions = markets.map(m => '<option value="' + esc(m.key) + '" ' + (m.key === state.mediaMarketplace ? "selected" : "") + '>' + esc(m.label) + '</option>').join("");
      const catalogOptions = marketRuns.map(r => '<option value="' + esc(r.id) + '" ' + (r.id === state.mediaCatalogId ? "selected" : "") + '>' + esc(r.catalog_name || r.source_filename) + '</option>').join("");
      const matches = mediaSearchResults(state.mediaMatches, "v9-select-existing-sku");
      content = '<section class="panel panel-pad"><div class="form-row"><div class="field"><label>Marketplace</label><select id="v9-media-market">' + (marketOptions || '<option value="">No marketplace catalogs</option>') + '</select></div><div class="field"><label>Listing / catalog</label><select id="v9-media-catalog">' + (catalogOptions || '<option value="">No catalogs for this marketplace</option>') + '</select></div></div>' +
        '<div class="field"><label>Search SKU</label><div class="media-search-row"><input id="v9-media-search" value="' + esc(state.mediaSearch) + '" placeholder="Enter or search a seller SKU"><button class="btn btn-primary" data-action="v9-search-existing">Search</button></div><small class="field-hint">Search by SKU or product name. The results are limited to the selected catalog and marketplace.</small></div>' +
        (matches ? '<div class="media-sku-results">' + matches + '</div>' : (state.mediaSearch ? '<div class="empty-state" style="padding:16px">No matching SKU found. Check the SKU or use Upload images.</div>' : '')) +
        '</section>' +
        (selected ? '<section class="panel panel-pad" style="margin-top:16px"><div class="section-head"><div><div class="eyebrow">SELECTED LISTING</div><h2 class="section-title">' + esc(selected.sku) + ' · ' + esc(selected.title || selected.product_key) + '</h2><p class="section-caption">' + esc(selected.catalog_name || "Catalog") + ' · ' + esc(marketInfo(selected.marketplace_key).label) + '</p></div><button class="small-link" data-action="v9-clear-media">Change SKU</button></div>' +
          (selected.source_image_url ? '<div class="v9-source-preview"><img src="' + esc(selected.source_image_url) + '" alt="Stored listing image"><div><b>Source image found</b><small>Stored against this SKU. Catazo will fetch and retain a working copy before image generation.</small><button class="btn btn-primary" data-action="v9-pull-source">Pull image & continue →</button></div></div>' : '<div class="alert alert-info">No source image URL was found against this SKU. Use Upload images to add an image manually.</div>') +
          (state.mediaAssets.length ? '<div class="section-head" style="margin-top:24px"><div><h3 class="section-title">Image review</h3><p class="section-caption">Source images and generated variations for this SKU.</p></div><span class="pill pill-draft">' + state.mediaAssets.length + ' assets</span></div><div class="media-review-grid">' + state.mediaAssets.map(mediaAssetCard).join("") + '</div>' : '') +
        '</section>' : '');
    } else {
      const marketOptions = uploadMarkets.map(m => '<option value="' + esc(m.key) + '" ' + (m.key === state.mediaUploadMarketplace ? "selected" : "") + '>' + esc(m.label) + '</option>').join("");
      content = '<section class="panel panel-pad"><form id="v9-media-upload">' +
        '<div class="form-row"><div class="field"><label for="v10-upload-name">Image name</label><input id="v10-upload-name" maxlength="160" value="' + esc(state.mediaUploadName || "") + '" placeholder="e.g. Blue sneaker · front image" required></div>' +
        '<div class="field"><label for="v10-upload-market">Marketplace</label><select id="v10-upload-market" required>' + (marketOptions || '<option value="">No marketplace access</option>') + '</select></div></div>' +
        '<div class="field"><label>Choose image file(s)</label><input id="v9-media-files" type="file" accept="image/jpeg,image/png,image/webp" multiple required><small class="field-hint">JPG, PNG or WebP · up to 8 images · 8 MB each. Each uploaded file uses the image name above.</small></div>' +
        '<button class="btn btn-primary" type="submit" ' + (canProcess() && uploadMarkets.length ? "" : "disabled") + '>Upload images →</button></form>' +
        '<div class="section-head" style="margin-top:22px"><div><h3 class="section-title">Image inbox</h3><p class="section-caption">Unassigned uploads and AI-generated variations. Assign a SKU only when an image is approved.</p></div><span class="pill pill-draft">' + state.mediaAssets.length + ' assets</span></div>' +
        (state.mediaAssets.length ? '<div class="media-review-grid">' + state.mediaAssets.map(mediaAssetCard).join("") + '</div>' : '<div class="empty-state" style="padding:20px"><h3>No uploaded images yet</h3><p>Give an image a name, select its marketplace and upload it to begin.</p></div>') +
        '</section>';
    }
    $("#view").innerHTML = setPageHeading("PRODUCT CONTENT", "Media Studio", "Generate marketplace-ready image variations, review them and connect approved images to catalog SKUs.") +
      modeTabs + content +
      '<p class="catalog-v7-footnote">Approved image files are hosted at stable Catazo image links. Catalog updates are saved as new workbook versions; original uploads remain preserved.</p>';
  }

  function renderAttachApprovedPanel(markets, attachRuns) {
    const marketOptions = markets.map(m => '<option value="' + esc(m.key) + '" ' + (m.key === state.mediaAttachMarketplace ? "selected" : "") + '>' + esc(m.label) + '</option>').join("");
    const runOptions = attachRuns.map(r => '<option value="' + esc(r.id) + '" ' + (r.id === state.mediaAttachCatalogId ? "selected" : "") + '>' + esc(r.catalog_name || r.source_filename) + '</option>').join("");
    return '<section class="panel panel-pad v9-attach-panel"><div class="eyebrow">NEXT STEP</div><h2 class="section-title">Attach approved images to a listing</h2><p class="section-caption">Select the marketplace and catalog, search for the SKU, then attach the approved images selected above.</p>' +
      '<div class="form-row"><div class="field"><label>Marketplace</label><select id="v9-attach-market">' + (marketOptions || '<option value="">No catalog marketplaces</option>') + '</select></div><div class="field"><label>Catalog / listing</label><select id="v9-attach-catalog">' + (runOptions || '<option value="">No catalogs for this marketplace</option>') + '</select></div></div>' +
      '<div class="field"><label>Find SKU</label><div class="media-search-row"><input id="v9-attach-search" value="' + esc(state.mediaAttachSearch) + '" placeholder="Search or enter seller SKU"><button class="btn btn-secondary" data-action="v9-search-attach">Search</button></div></div>' +
      (state.mediaAttachMatches.length ? '<div class="media-sku-results">' + mediaSearchResults(state.mediaAttachMatches, "v9-select-attach-sku") + '</div>' : '') +
      (state.mediaAttachTarget ? '<div class="v9-selected-target"><b>Selected SKU: ' + esc(state.mediaAttachTarget.sku) + '</b><small>' + esc(state.mediaAttachTarget.title || "") + ' · ' + esc(state.mediaAttachTarget.catalog_name || "") + '</small></div>' : '') +
      '<div class="wizard-footer"><span class="field-hint">' + state.mediaAttachSelected.length + ' approved image(s) selected</span><button class="btn btn-primary" data-action="v9-attach-approved" ' + (!state.mediaAttachTarget || !state.mediaAttachSelected.length ? "disabled" : "") + '>Attach to SKU & update workbook →</button></div></section>';
  }

  async function loadUnassignedMedia() {
    const result = await api("/media?unassigned=1");
    state.mediaAssets = result.assets || [];
  }
  async function loadSelectedSkuMedia() {
    if (!state.mediaSku?.product_id) return;
    const result = await api("/media?product_id=" + encodeURIComponent(state.mediaSku.product_id));
    state.mediaAssets = (result.assets || []).filter(a => a.variant_id === state.mediaSku.variant_id);
  }
  async function searchExistingSku() {
    const q = String($("#v9-media-search")?.value || "").trim();
    if (q.length < 2) return toast("Enter at least two characters to search.", true);
    state.mediaSearch = q;
    const result = await api("/media/lookup?q=" + encodeURIComponent(q) + "&marketplace_key=" + encodeURIComponent(state.mediaMarketplace) + "&run_id=" + encodeURIComponent(state.mediaCatalogId));
    state.mediaMatches = result.matches || [];
    renderMediaStudio();
  }
  async function chooseExistingSku(productId, variantId) {
    const selected = state.mediaMatches.find(m => m.product_id === productId && m.variant_id === variantId);
    if (!selected) return;
    state.mediaSku = selected;
    state.mediaAssets = [];
    await loadSelectedSkuMedia();
    renderMediaStudio();
  }
  async function searchAttachSku() {
    const q = String($("#v9-attach-search")?.value || "").trim();
    if (q.length < 2) return toast("Enter at least two characters to search.", true);
    state.mediaAttachSearch = q;
    const result = await api("/media/lookup?q=" + encodeURIComponent(q) + "&marketplace_key=" + encodeURIComponent(state.mediaAttachMarketplace) + "&run_id=" + encodeURIComponent(state.mediaAttachCatalogId));
    state.mediaAttachMatches = result.matches || [];
    renderAssignModal();
  }
  async function chooseAttachSku(productId, variantId) {
    state.mediaAttachTarget = state.mediaAttachMatches.find(m => m.product_id === productId && m.variant_id === variantId) || null;
    renderAssignModal();
  }
  function renderAssignModal() {
    const markets = MARKETS.filter(m => hasMarketAccess(m.key));
    const runs = catalogRuns().filter(r => (r.marketplace_keys || []).includes(state.mediaAttachMarketplace));
    const marketOptions = markets.map(m => '<option value="' + esc(m.key) + '" ' + (m.key === state.mediaAttachMarketplace ? "selected" : "") + '>' + esc(m.label) + '</option>').join("");
    const runOptions = runs.map(r => '<option value="' + esc(r.id) + '" ' + (r.id === state.mediaAttachCatalogId ? "selected" : "") + '>' + esc(r.catalog_name || r.source_filename) + '</option>').join("");
    const selectedAsset = state.mediaAssets.find(a => a.id === state.mediaAttachSelected[0]);
    const selected = state.mediaAttachTarget;
    $("#modal-root").innerHTML = '<div class="modal-backdrop v10-assign-backdrop"><div class="modal v10-assign-modal" role="dialog" aria-modal="true" aria-labelledby="v10-assign-title">' +
      '<div class="modal-head"><div><div class="eyebrow">MEDIA ASSIGNMENT</div><h2 id="v10-assign-title">Assign approved image</h2><p>Choose the catalog SKU this image belongs to.</p></div><button class="modal-close" data-action="close-modal" aria-label="Close">×</button></div>' +
      '<div class="v10-assign-image">' + (selectedAsset?.asset_url ? '<img src="' + esc(selectedAsset.asset_url) + '" alt="' + esc(selectedAsset.asset_name || "Approved image") + '">' : '') + '<div><b>' + esc(selectedAsset?.asset_name || "Approved image") + '</b><small>Only approved images can be attached to a listing.</small></div></div>' +
      '<div class="form-row"><div class="field"><label>Marketplace</label><select id="v9-attach-market">' + (marketOptions || '<option value="">No marketplaces available</option>') + '</select></div><div class="field"><label>Catalog</label><select id="v9-attach-catalog">' + (runOptions || '<option value="">No catalogs for this marketplace</option>') + '</select></div></div>' +
      '<div class="field"><label>Find SKU</label><div class="media-search-row"><input id="v9-attach-search" value="' + esc(state.mediaAttachSearch) + '" placeholder="Search SKU or product name"><button class="btn btn-secondary" data-action="v9-search-attach">Search</button></div></div>' +
      (state.mediaAttachMatches.length ? '<div class="media-sku-results v10-modal-results">' + mediaSearchResults(state.mediaAttachMatches, "v9-select-attach-sku") + '</div>' : '') +
      (selected ? '<div class="v10-selected-target"><b>' + esc(selected.sku) + ' · ' + esc(selected.title || selected.product_key) + '</b><small>' + esc(selected.catalog_name || "Catalog") + ' · ' + esc(marketInfo(selected.marketplace_key).label) + '</small></div>' : '') +
      '<div class="modal-footer"><button class="btn btn-secondary" data-action="close-modal">Cancel</button><button class="btn btn-primary" data-action="v9-attach-approved" ' + (!selected || !state.mediaAttachSelected.length ? "disabled" : "") + '>Attach image & update workbook →</button></div></div></div>';
  }
  function openAssignModal(assetId) {
    const asset = state.mediaAssets.find(a => a.id === assetId);
    if (!asset || asset.product_id || asset.review_status !== "approved") return toast("Only approved, unassigned images can be attached.", true);
    const markets = MARKETS.filter(m => hasMarketAccess(m.key));
    state.mediaAttachSelected = [assetId];
    state.mediaAttachMarketplace = markets.some(m => m.key === asset.marketplace_key) ? asset.marketplace_key : (markets[0]?.key || "");
    const runs = catalogRuns().filter(r => (r.marketplace_keys || []).includes(state.mediaAttachMarketplace));
    state.mediaAttachCatalogId = runs[0]?.id || "";
    state.mediaAttachSearch = "";
    state.mediaAttachMatches = [];
    state.mediaAttachTarget = null;
    renderAssignModal();
  }

  async function pullListingImage() {
    if (!state.mediaSku) return;
    const result = await api("/media/pull", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ product_id: state.mediaSku.product_id, variant_id: state.mediaSku.variant_id, marketplace_key: state.mediaSku.marketplace_key }) });
    await loadSelectedSkuMedia();
    renderMediaStudio();
    toast(result.reused ? "Existing source image loaded from Media Studio." : "Listing image fetched and added to Media Studio.");
  }

  async function uploadMediaForm(form) {
    const files = [...($("#v9-media-files")?.files || [])];
    const name = String($("#v10-upload-name")?.value || "").trim();
    const marketplace = String($("#v10-upload-market")?.value || "").trim();
    if (!name) throw new Error("Enter a name for this image.");
    if (!marketplace) throw new Error("Choose a marketplace for this image.");
    if (!files.length) throw new Error("Choose at least one source image.");
    const data = new FormData();
    data.append("asset_name", name);
    data.append("marketplace_key", marketplace);
    files.forEach(file => data.append("files", file));
    const result = await api("/media/upload", { method: "POST", body: data });
    state.mediaUploadName = name;
    state.mediaUploadMarketplace = marketplace;
    await loadUnassignedMedia();
    renderMediaStudio();
    toast((result.assets || []).length + " source image(s) uploaded to the " + marketInfo(marketplace).label + " Image Inbox.");
  }

  async function generateThreeViews(id, button) {
    button.disabled = true;
    button.textContent = "Generating variations…";
    const views = ["side", "back", "detail"];
    const outcomes = await Promise.allSettled(views.map(view => api("/media/generate", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ asset_id: id, view_key: view })
    })));
    const succeeded = outcomes.filter(x => x.status === "fulfilled").length;
    if (state.mediaMode === "existing") await loadSelectedSkuMedia(); else await loadUnassignedMedia();
    renderMediaStudio();
    if (succeeded) toast(succeeded + " image variation(s) generated. Review each draft before approval.");
    const failed = outcomes.find(x => x.status === "rejected");
    if (failed) toast(failed.reason?.message || "One or more image variations could not be generated.", true);
  }

  async function reviewMediaAsset(id, status) {
    const field = document.querySelector('[data-v9-asset-name="' + CSS.escape(id) + '"]');
    const name = String(field?.value || "").trim();
    await api("/media/review", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ asset_ids: [id], review_status: status, asset_names: { [id]: name } }) });
    if (state.mediaMode === "existing") {
      await loadSelectedSkuMedia();
      renderMediaStudio();
      if (status === "approved") {
        try { await syncApprovedImagesToWorkbook(state.mediaSku); }
        catch (error) { toast(error.message || "Image approved, but the workbook could not be updated.", true); }
      } else toast("Image rejected.");
    } else {
      await loadUnassignedMedia();
      renderMediaStudio();
      toast(status === "approved" ? "Image approved. Attach it to a listing when ready." : "Image rejected.");
    }
  }

  function bytesFromBase64(base64) {
    const raw = atob(base64);
    const bytes = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
    return bytes;
  }
  function headerRowIndex(grid, expectedHeaders) {
    let best = { index: -1, score: 0 };
    const expected = (expectedHeaders || []).map(x => String(x || "").trim().toLowerCase()).filter(Boolean);
    for (let r = 0; r < Math.min(grid.length, 100); r++) {
      const row = (grid[r] || []).map(x => String(x || "").trim().toLowerCase());
      const score = expected.length ? expected.filter(h => row.includes(h)).length : row.filter(h => /sku|product code|item code/i.test(h)).length;
      if (score > best.score) best = { index: r, score };
    }
    return best.index >= 0 && best.score > 0 ? best.index : 0;
  }
  async function syncApprovedImagesToWorkbook(target, explicitAssets) {
    if (!target?.source_run_id && !target?.run_id) throw new Error("This SKU is not linked to a catalog workbook.");
    const runId = target.source_run_id || target.run_id;
    const runResult = await api("/runs/" + encodeURIComponent(runId));
    const run = runResult.run;
    const mediaResult = explicitAssets ? { assets: explicitAssets } : await api("/media?product_id=" + encodeURIComponent(target.product_id));
    const assets = (mediaResult.assets || []).filter(a => a.variant_id === target.variant_id && a.review_status === "approved" && a.asset_url);
    if (!assets.length) return;
    const download = await api("/catalog-versions?run_id=" + encodeURIComponent(runId) + "&download=1");
    const bytes = bytesFromBase64(download.base64);
    const ext = String(download.file_name || run.source_filename || "catalog.xlsx").split(".").pop().toLowerCase();
    let workbook;
    if (ext === "csv") workbook = XLSX.read(new TextDecoder().decode(bytes), { type: "string" });
    else workbook = XLSX.read(bytes, { type: "array", cellStyles: true, bookVBA: true });
    const sheetName = run.source_sheet && workbook.Sheets[run.source_sheet] ? run.source_sheet : workbook.SheetNames[0];
    const sheet = workbook.Sheets[sheetName];
    const grid = XLSX.utils.sheet_to_json(sheet, { header: 1, defval: "", raw: false, blankrows: false });
    const headerIndex = headerRowIndex(grid, run.source_headers || []);
    const headers = (grid[headerIndex] || []).map(x => String(x || "").trim());
    let skuCol = headers.findIndex(h => /^sku(?:\s|$)|seller\s*sku|sku\s*id|buyer\s*sku|child\s*id|style\s*sku|item\s*sku/i.test(h));
    if (skuCol < 0) skuCol = headers.findIndex(h => /sku|product code|item code|style id/i.test(h));
    if (skuCol < 0) throw new Error("The catalog workbook does not have a recognisable SKU column. The approved images remain in Media Studio.");
    const sku = String(target.sku || "").trim();
    let rowIndex = -1;
    for (let r = headerIndex + 1; r < grid.length; r++) {
      if (String((grid[r] || [])[skuCol] || "").trim() === sku) { rowIndex = r; break; }
    }
    if (rowIndex < 0) throw new Error("SKU " + sku + " was not found in the current workbook. The approved images remain attached to the listing.");
    const template = (state.templates || []).find(t => t.id === target.template_id) ||
      (state.templates || []).find(t => t.marketplace_key === target.marketplace_key && (!target.category || t.category === target.category));
    let requirements = [];
    try {
      const config = typeof template?.config === "string" ? JSON.parse(template.config) : (template?.config || {});
      requirements = Array.isArray(config.media_requirements) ? config.media_requirements : [];
    } catch (_) {}
    let columns = requirements.map(item => ({ key: String(item.key || "main"), column: headers.indexOf(String(item.column || "").trim()) })).filter(item => item.column >= 0);
    if (!columns.length) {
      columns = headers.map((header,index) => ({ key: "", column: index, header }))
        .filter(item => /image|photo|picture|img|media/i.test(item.header || ""));
      columns.sort((a,b) => {
        const an = Number((a.header || "").match(/\d+/)?.[0] || 0), bn = Number((b.header || "").match(/\d+/)?.[0] || 0);
        return an - bn || a.column - b.column;
      });
    }
    if (!columns.length) throw new Error("No image URL columns were found in this catalog workbook. Configure image slots in the marketplace template first.");
    const priority = { main:0, front:1, side:2, back:3, detail:4, closeup:5, lifestyle:6 };
    assets.sort((a,b) => (priority[a.view_key] ?? 10) - (priority[b.view_key] ?? 10) || String(a.view_key).localeCompare(String(b.view_key)));
    let written = 0;
    for (let i = 0; i < Math.min(columns.length, assets.length); i++) {
      const requirement = columns.find(c => c.key && c.key === assets[i].view_key) || columns[i];
      const cell = XLSX.utils.encode_cell({ r: rowIndex, c: requirement.column });
      sheet[cell] = { t: "s", v: assets[i].asset_url };
      written++;
    }
    const output = XLSX.write(workbook, { bookType: "xlsx", type: "array", cellStyles: true });
    const blob = new Blob([output], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
    const fileName = String(download.file_name || run.source_filename || "catalog.xlsx").replace(/\.(xlsx|xlsm|xls|csv)$/i, "") + "-media-update.xlsx";
    const form = new FormData();
    form.append("run_id", runId);
    form.append("file", blob, fileName);
    form.append("source_rows", String(run.source_rows || 0));
    form.append("version_note", "Approved media added for SKU " + sku + " (" + written + " image URL fields)");
    const saved = await api("/catalog-versions", { method: "POST", body: form });
    toast(written + " approved image URL(s) saved in catalog workbook version " + saved.version.version_number + ".");
    await refreshData();
  }

  async function attachApprovedImages() {
    const target = state.mediaAttachTarget;
    if (!target || !state.mediaAttachSelected.length) return toast("Select a SKU and at least one approved image.", true);
    const result = await api("/media/assign", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ asset_ids: state.mediaAttachSelected, product_id: target.product_id, variant_id: target.variant_id, marketplace_key: target.marketplace_key }) });
    try { await syncApprovedImagesToWorkbook(target, result.assets); }
    catch (error) { toast(error.message || "Images were attached, but the workbook could not be updated.", true); }
    state.mediaAttachSelected = [];
    state.mediaAttachTarget = null;
    state.mediaAttachMatches = [];
    $("#modal-root").innerHTML = "";
    await loadUnassignedMedia();
    renderMediaStudio();
    toast(result.attached + " approved image(s) attached to SKU " + target.sku + ".");
  }

  async function promotePreparedWorkbook() {
    if (!state.exportBlob || !state.createdRun?.id) throw new Error("Run Template Validation first and generate the marketplace workbook.");
    const templateId = state.selectedTemplateIds?.[0];
    const template = (state.templates || []).find(t => t.id === templateId);
    if (!template) throw new Error("The selected category template is no longer available. Refresh and try again.");
    const archive = await JSZip.loadAsync(state.exportBlob);
    const workbookPath = Object.keys(archive.files).find(name => !archive.files[name].dir && name.startsWith("marketplaces/") && /\.(xlsx|xlsm|xls|csv)$/i.test(name));
    if (!workbookPath) throw new Error("No generated marketplace workbook was found in the validation package.");
    const workbookBytes = await archive.files[workbookPath].async("uint8array");
    const ext = workbookPath.split(".").pop().toLowerCase();
    const workbook = ext === "csv"
      ? XLSX.read(new TextDecoder().decode(workbookBytes), { type: "string" })
      : XLSX.read(workbookBytes, { type: "array", cellStyles: true, bookVBA: true });
    const sheetName = template.sheet_name && workbook.Sheets[template.sheet_name] ? template.sheet_name : workbook.SheetNames[0];
    const grid = XLSX.utils.sheet_to_json(workbook.Sheets[sheetName], { header: 1, defval: "", raw: false, blankrows: false });
    const headerIndex = Math.max(0, Number(template.header_row || 1) - 1);
    const dataStart = Math.max(headerIndex + 1, Number(template.data_start_row || headerIndex + 2) - 1);
    const headers = (grid[headerIndex] || []).map(value => String(value || "").trim());
    const dataRows = grid.slice(dataStart).filter(row => row.some(value => String(value ?? "").trim() !== ""));
    if (!headers.length || !dataRows.length) throw new Error("The generated workbook has no product rows to add to Manage Catalogs.");
    const skuCol = headers.findIndex(header => /(^|\b)(seller\s*)?sku(\b|\s*(id|code)\b)|buyer\s*sku|child\s*id|variant\s*id|style\s*sku|item\s*code/i.test(header));
    if (skuCol < 0 || !dataRows.some(row => String(row[skuCol] || "").trim())) {
      throw new Error("Catazo could not identify a SKU column in the generated template. The workbook remains available in your validation ZIP; configure the template's SKU field before adding it as a catalog.");
    }
    const findCol = regex => headers.findIndex(header => regex.test(header));
    const titleCol = findCol(/product\s*name|item\s*name|product\s*title|listing\s*title|style\s*name|^title$/i);
    const parentCol = findCol(/parent\s*(id|sku)|style\s*id|product\s*(id|code)|parent\s*product/i);
    const brandCol = findCol(/^brand(\s*name)?$/i);
    const categoryCol = findCol(/category|department|product\s*type/i);
    const descriptionCol = findCol(/description/i);
    const rows = dataRows.map((row,index) => {
      const record = {};
      headers.forEach((header,col) => { if (header) record[header] = row[col] == null ? "" : String(row[col]).trim(); });
      const sku = String(row[skuCol] || "").trim();
      if (!sku) return null;
      const title = String(titleCol >= 0 ? row[titleCol] || "" : "").trim() || sku;
      const productKey = String(parentCol >= 0 ? row[parentCol] || "" : "").trim() || sku;
      const imageUrls = [];
      headers.forEach((header,col) => {
        if (/image|photo|picture|img|media/i.test(header)) {
          const value = String(row[col] || "");
          (value.match(/https:\/\/[^\s,;]+/g) || []).forEach(url => { if (!imageUrls.includes(url)) imageUrls.push(url); });
        }
      });
      return {
        product_key: productKey, sku, title,
        brand: brandCol >= 0 ? row[brandCol] : "",
        category: categoryCol >= 0 ? row[categoryCol] : template.category,
        description: descriptionCol >= 0 ? row[descriptionCol] : "",
        source_row_index: index + 1,
        source_data: record, variant_data: record,
        image_urls: imageUrls.slice(0,8)
      };
    }).filter(Boolean);
    if (!rows.length) throw new Error("No valid SKU rows were found in the generated workbook.");

    const readyFile = new File([workbookBytes], workbookPath.split("/").pop(), {
      type: ext === "csv" ? "text/csv" : "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    });
    const form = new FormData();
    form.append("source_file", readyFile);
    form.append("source_headers", JSON.stringify(headers));
    form.append("marketplace_keys", JSON.stringify([template.marketplace_key]));
    form.append("template_ids", JSON.stringify([template.id]));
    form.append("source_rows", String(rows.length));
    form.append("source_sheet", sheetName);
    form.append("catalog_name", (state.catalogName || "Prepared catalog").slice(0, 90) + " · " + String(template.category || "Marketplace").slice(0,25));
    form.append("input_type", "marketplace_ready");
    const created = await api("/runs", { method: "POST", body: form });
    const catalogRun = created.run;
    for (let start = 0; start < rows.length; start += 200) {
      await api("/products/import", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ run_id: catalogRun.id, template_ids: [template.id], rows: rows.slice(start,start+200) })
      });
    }
    await api("/runs/" + encodeURIComponent(catalogRun.id), {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        status: "completed", catalog_status: "In Catazo",
        ready_count: rows.length, review_count: 0, error_count: 0,
        destination_status: { [template.marketplace_key]: { status: "In Catazo", category: template.category, template_name: template.template_name, template_id: template.id, products: rows.length } },
        output_manifest: [{ type: "marketplace_ready_catalog", source_validation_run_id: state.createdRun.id, workbook: workbookPath, imported_rows: rows.length }]
      })
    });
    await refreshData();
    state.promotedCatalogId = catalogRun.id;
    const result = $("#export-result");
    if (result) result.insertAdjacentHTML("beforeend", '<div class="alert alert-info" style="margin-top:12px"><b>Added to Manage Catalogs.</b> ' + rows.length.toLocaleString("en-IN") + ' SKU rows are now indexed in Catazo. The original validation run and workbook remain preserved.</div>');
    toast("Prepared workbook added to Manage Catalogs.");
  }

  const priorRunExportV9 = runExport;
  runExport = async function () {
    await priorRunExportV9();
    if (state.validationMode && !state.productWorkflow && state.inputType === "raw_catalog" && state.exportBlob && state.createdRun?.id) {
      const result = $("#export-result");
      if (result && !result.querySelector('[data-action="v9-promote-output"]')) {
        result.insertAdjacentHTML("beforeend", '<div class="v9-promote-row"><span class="field-hint">Ready to manage these converted listings in Catazo?</span><button class="btn btn-secondary" data-action="v9-promote-output">Add prepared workbook to Manage Catalogs →</button></div>');
      }
    }
  };

  setView = function (view) {
    if (view === "overview") return renderOverviewDashboard();
    if (view === "history") {
      state.validationMode = false;
      v9nav("history", "Manage Catalogs");
      refreshData().then(renderManageCatalogs).catch(error => { $("#view").innerHTML = '<div class="alert alert-error">' + esc(error.message) + '</div>'; });
      return;
    }
    if (view === "validation") {
      state.exportBlob = null; state.exportName = ""; state.createdRun = null; state.promotedCatalogId = null;
      refreshData().then(() => priorSetView("validation")).catch(error => { $("#view").innerHTML = '<div class="alert alert-error">' + esc(error.message) + '</div>'; });
      return;
    }
    if (view === "media-studio") {
      v9nav("media-studio", "Media Studio");
      Promise.all([refreshData(), loadUnassignedMedia()]).then(renderMediaStudio).catch(error => { $("#view").innerHTML = '<div class="alert alert-error">' + esc(error.message) + '</div>'; });
      return;
    }
    return priorSetView(view);
  };

  handleAction = async function (action, el) {
    if (action === "v9-promote-output") {
      el.disabled = true; el.textContent = "Adding to Manage Catalogs…";
      try { await promotePreparedWorkbook(); el.textContent = "Added to Manage Catalogs ✓"; }
      catch (error) { toast(error.message || "Could not add the prepared workbook.", true); el.disabled = false; el.textContent = "Retry adding to Manage Catalogs →"; }
      return;
    }
    if (action === "v10-apply-range") return renderOverviewDashboard();
    if (action === "v11-apply-catalog-filters") {
      const from = String(state.catalogDateFrom || "");
      const to = String(state.catalogDateTo || "");
      if (from && to && from > to) return toast("Choose a valid date range. The start date must be on or before the end date.", true);
      state.catalogAppliedFilters = {
        search: String(state.catalogSearch || "").trim(),
        marketplace: state.catalogMarketplaceFilter || "",
        publication: state.catalogPublicationFilter || "",
        from,
        to
      };
      return renderManageCatalogs();
    }
    if (action === "v10-open-assign") return openAssignModal(el.dataset.id);
    if (action === "v9-media-mode") return setMediaMode(el.dataset.mode);
    if (action === "v9-clear-media") { state.mediaSku = null; state.mediaAssets = []; state.mediaMatches = []; return renderMediaStudio(); }
    if (action === "v9-search-existing") return searchExistingSku();
    if (action === "v9-select-existing-sku") return chooseExistingSku(el.dataset.product, el.dataset.variant);
    if (action === "v9-pull-source") return pullListingImage();
    if (action === "v9-generate-media") return generateThreeViews(el.dataset.id, el);
    if (action === "v9-approve-media") return reviewMediaAsset(el.dataset.id, "approved");
    if (action === "v9-reject-media") return reviewMediaAsset(el.dataset.id, "rejected");
    if (action === "v9-search-attach") return searchAttachSku();
    if (action === "v9-select-attach-sku") return chooseAttachSku(el.dataset.product, el.dataset.variant);
    if (action === "v9-attach-approved") return attachApprovedImages();
    if (action === "v9-clear-validation-file") {
      state.sourceFile = null; state.sourceWorkbook = null; state.sourceRows = []; state.sourceHeaders = []; state.sourceGrid = []; state.sheetNames = [];
      return renderWizard();
    }
    if (action === "v9-validation-proceed") {
      if (!state.catalogName?.trim()) return toast("Enter a catalog name.", true);
      if (!state.sourceFile) return toast("Upload the raw source file.", true);
      if (!state.validationTemplate) return toast("Choose a category template.", true);
      state.selectedTemplateIds = [state.validationTemplate];
      state.inputType = "raw_catalog"; state.autoDetectedType = "raw_catalog"; state.inputTypeOverride = true;
      state.currentStep = 3;
      try { await prepareMappingStep(); } catch (error) { toast(error.message || "Could not prepare the field mapping.", true); }
      return;
    }
    if (action === "next-source" && state.validationMode) {
      if (!state.sourceFile || !state.catalogName?.trim() || !state.validationTemplate) return;
      state.selectedTemplateIds = [state.validationTemplate];
      state.inputType = "raw_catalog"; state.inputTypeOverride = true; state.currentStep = 3;
      try { await prepareMappingStep(); } catch (error) { toast(error.message || "Could not prepare field mapping.", true); }
      return;
    }
    return priorHandleAction(action, el);
  };

  document.addEventListener("change", async function (event) {
    const target = event.target;
    if (!target) return;
    if (target.id === "v9-validation-market") {
      state.validationMarketplace = target.value;
      const next = activeTemplates().find(t => t.marketplace_key === state.validationMarketplace);
      state.validationTemplate = next?.id || "";
      state.selectedTemplateIds = state.validationTemplate ? [state.validationTemplate] : [];
      renderWizard();
    } else if (target.id === "v9-validation-template") {
      state.validationTemplate = target.value;
      state.selectedTemplateIds = target.value ? [target.value] : [];
      renderWizard();
    } else if (target.id === "v9-validation-file") {
      const file = target.files?.[0];
      if (!file) return;
      try {
        await priorParseSourceFile(file);
        state.inputType = "raw_catalog"; state.autoDetectedType = "raw_catalog"; state.inputTypeOverride = true;
        state.selectedTemplateIds = state.validationTemplate ? [state.validationTemplate] : [];
        renderWizard();
      } catch (error) { toast(error.message || "Could not read the source file.", true); }
    } else if (target.id === "v9-media-market") {
      state.mediaMarketplace = target.value; state.mediaCatalogId = "";
      state.mediaSku = null; state.mediaMatches = []; state.mediaSearch = "";
      renderMediaStudio();
    } else if (target.id === "v9-media-catalog") {
      state.mediaCatalogId = target.value; state.mediaSku = null; state.mediaMatches = []; state.mediaSearch = "";
      renderMediaStudio();
    } else if (target.id === "v10-upload-market") {
      state.mediaUploadMarketplace = target.value;
    } else if (target.id === "v9-attach-market") {
      state.mediaAttachMarketplace = target.value; state.mediaAttachCatalogId = ""; state.mediaAttachMatches = []; state.mediaAttachTarget = null;
      renderAssignModal();
    } else if (target.id === "v9-attach-catalog") {
      state.mediaAttachCatalogId = target.value; state.mediaAttachMatches = []; state.mediaAttachTarget = null;
      renderAssignModal();
    } else if (target.id === "v10-overview-range") {
      state.overviewPreset = target.value;
      if (target.value === "custom") {
        const range = overviewRange();
        state.overviewFrom = state.overviewFrom || range.from;
        state.overviewTo = state.overviewTo || range.to;
      }
      renderOverviewDashboard();
    } else if (target.id === "v10-overview-from") {
      state.overviewFrom = target.value;
    } else if (target.id === "v10-overview-to") {
      state.overviewTo = target.value;
    } else if (target.id === "v10-catalog-market") {
      state.catalogMarketplaceFilter = target.value;
    } else if (target.id === "v10-catalog-publication") {
      state.catalogPublicationFilter = target.value;
    } else if (target.id === "v11-catalog-from") {
      state.catalogDateFrom = target.value;
    } else if (target.id === "v11-catalog-to") {
      state.catalogDateTo = target.value;
    }
  });

  document.addEventListener("input", function (event) {
    const target = event.target;
    if (!target) return;
    if (target.id === "v9-validation-name") state.catalogName = target.value.slice(0,120);
    if (target.id === "v10-catalog-search") state.catalogSearch = target.value;
    if (target.id === "v9-media-search") state.mediaSearch = target.value;
    if (target.id === "v9-attach-search") state.mediaAttachSearch = target.value;
    if (target.id === "v10-upload-name") state.mediaUploadName = target.value.slice(0,160);
  });

  document.addEventListener("submit", async function (event) {
    if (event.target?.id === "v9-media-upload") {
      event.preventDefault();
      const button = event.target.querySelector('button[type="submit"]');
      if (button) { button.disabled = true; button.textContent = "Uploading…"; }
      try { await uploadMediaForm(event.target); }
      catch (error) { toast(error.message || "Image upload failed.", true); if (button) { button.disabled = false; button.textContent = "Upload images →"; } }
    }
  });
})();