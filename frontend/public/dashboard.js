/* Catazo unified workspace dashboard.
   Uses live catalog_runs and marketplace_templates data loaded by app.js.
   No sample or illustrative metrics are injected here. */
(function () {
  async function loadOverviewTeamAccess() {
    const list = document.getElementById("overview-team-access-list");
    const summary = document.getElementById("overview-team-access-summary");
    if (!list || !summary || !isTeamAdmin()) return;
    try {
      const result = await api("/team");
      if (!list.isConnected) return;
      const members = Array.isArray(result.members) ? result.members : [];
      const active = members.filter(m => m.status === "active").length;
      const pending = members.filter(m => m.status === "pending").length;
      summary.textContent = (active + pending) + " people · " + active + " active · " + pending + " pending";
      const rows = members.map(member => {
        const name = member.full_name || String(member.email || "Teammate").split("@")[0];
        const role = roleName(member.role);
        const keys = Array.isArray(member.marketplace_keys) ? member.marketplace_keys : [];
        const scope = ["owner","admin"].includes(member.role)
          ? "All marketplaces"
          : (keys.length ? '<div class="overview-team-market-marks">' + keys.map(key => teamMarketplaceLogo(marketInfo(key))).join("") + "</div>" : '<span class="overview-team-muted">No marketplaces</span>');
        const status = member.status === "active" ? ["Active","pill-ready"] : member.status === "pending" ? ["Invitation pending","pill-draft"] : ["Deactivated","pill-error"];
        return '<tr><td><div class="overview-team-person"><b>' + esc(name) + '</b><small>' + esc(member.email || "") + '</small></div></td><td><span class="role-pill">' + esc(role) + '</span></td><td>' + scope + '</td><td><span class="pill ' + status[1] + '">' + status[0] + '</span></td></tr>';
      }).join("");
      list.innerHTML = rows
        ? '<div class="table-wrap"><table class="overview-team-table"><thead><tr><th>Team member</th><th>Role</th><th>Marketplace access</th><th>Status</th></tr></thead><tbody>' + rows + "</tbody></table></div>"
        : '<div class="overview-team-empty">No teammates have been invited yet.</div>';
    } catch (error) {
      if (list.isConnected) list.innerHTML = '<div class="overview-team-empty">Team access details could not be loaded.</div>';
    }
  }

  function renderUnifiedOverview() {
    const runs = Array.isArray(state.runs) ? state.runs : [];
    const templates = Array.isArray(state.templates) ? state.templates : [];
    const totalProducts = runs.reduce((n, r) => n + Number(r.source_rows || 0), 0);
    const outputRows = runs.reduce((n, r) => n + Number(r.ready_count || 0), 0);
    const imageErrors = runs.reduce((n, r) => n + Number(r.error_count || 0), 0);
    const configured = new Set(templates.filter(t => t.active !== false).map(t => t.marketplace_key)).size;
    const multiRuns = runs.filter(r => Array.isArray(r.marketplace_keys) && r.marketplace_keys.length > 1).length;
    const coverage = runs.length ? Math.round((multiRuns / runs.length) * 100) : 0;
    const recent = runs.slice(0, 6);
    const allowedMarkets = MARKETS.filter(m => hasMarketAccess(m.key));
    const canStart = canProcess();
    const startButton = canStart ? '<button class="btn btn-primary" data-action="start-run">＋ New catalog conversion</button>' : '';

    function metric(label, value, note, icon) {
      return '<div class="dash-metric"><div class="dash-metric-top"><span>' + label + '</span><span class="dash-metric-icon">' + icon + '</span></div><strong>' + value + '<small>' + note + '</small></strong></div>';
    }

    const marketData = allowedMarkets.map(m => {
      const related = runs.filter(r => Array.isArray(r.marketplace_keys) && r.marketplace_keys.includes(m.key));
      const products = related.reduce((n, r) => n + Number(r.source_rows || 0), 0);
      return { market: m, batches: related.length, products: products };
    });
    const maxProducts = Math.max(1, ...marketData.map(m => m.products));
    const momentum = marketData.map(item => {
      const width = item.products ? Math.max(3, Math.round(item.products / maxProducts * 100)) : 0;
      const detail = item.batches ? item.batches + ' catalog batch' + (item.batches === 1 ? '' : 'es') : 'No catalog runs yet';
      return '<div class="momentum-row"><div class="momentum-name">' + marketLogo(item.market) + '</div><div class="momentum-track"><i style="width:' + width + '%"></i></div><div class="momentum-value"><b>' + item.products.toLocaleString('en-IN') + '</b><small>' + detail + '</small></div></div>';
    }).join('');

    const profiles = allowedMarkets.map(m => {
      const count = templates.filter(t => t.marketplace_key === m.key && t.active !== false).length;
      const status = count ? 'Configured' : 'Setup required';
      return '<div class="profile-row" title="' + esc(m.label) + '">' + marketLogo(m) + '<span class="profile-name"><small>' + (count ? count + ' template' + (count === 1 ? '' : 's') : 'Official template not added') + '</small></span><span class="profile-status ' + (count ? 'ready' : '') + '">' + status + '</span></div>';
    }).join('');

    const recentRows = recent.map(r => {
      const keys = Array.isArray(r.marketplace_keys) ? r.marketplace_keys : [];
      const markets = keys.map(k => marketLogo(k)).join('');
      const status = r.catalog_status || (r.status === 'completed' ? 'Ready to Publish' : r.status === 'failed' ? 'Needs Attention' : 'Processing');
      const statusClass = status === 'Ready to Publish' ? 'pill-ready' : status === 'Needs Attention' ? 'pill-error' : 'pill-review';
      return '<tr><td><strong class="dash-table-primary">' + esc(r.catalog_name || r.source_filename) + '</strong><small class="dash-table-muted">' + fmtBytes(Number(r.source_bytes || 0)) + ' · ' + esc(r.source_filename || '') + '</small></td><td><div class="market-stack">' + (markets || '—') + '</div></td><td>' + Number(r.source_rows || 0).toLocaleString('en-IN') + '</td><td>' + Number(r.ready_count || 0).toLocaleString('en-IN') + '</td><td><span class="pill ' + statusClass + '">' + esc(status) + '</span></td><td>' + fmtDate(r.created_at) + '</td></tr>';
    }).join('');

    const empty = '<div class="empty-state"><div class="empty-icon">◷</div><h3>No catalog activity yet</h3><p>Your first source catalog and its marketplace outputs will appear here.</p>' + (canStart ? '<button class="btn btn-primary" data-action="start-run">Start your first conversion →</button>' : '') + '</div>';
    const teamPanel = isTeamAdmin()
      ? '<section class="dash-panel overview-team-panel"><div class="dash-panel-head"><div><h2>Team access</h2><p>People who can access this workspace, their roles and marketplace scope.</p></div><div class="overview-team-summary" id="overview-team-access-summary">Loading team…</div></div><div id="overview-team-access-list"><div class="loading-state">Loading team access…</div></div><div class="overview-team-footer"><button class="link-btn" data-action="open-team">Manage team →</button></div></section>'
      : '';

    document.getElementById('view').innerHTML =
      '<div class="dash-head"><div><div class="eyebrow">CATALOG OPERATIONS</div><h1>Overview</h1><p>Marketplace activity, catalog throughput and listing preparation across your workspace.</p></div><div class="dash-actions">' + startButton + '</div></div>' +
      '<div class="dash-metrics">' +
        metric('Catalog batches', runs.length.toLocaleString('en-IN'), 'visible in this workspace', '◷') +
        metric('Source products', totalProducts.toLocaleString('en-IN'), 'rows across catalog runs', '↗') +
        metric('Output rows generated', outputRows.toLocaleString('en-IN'), 'recorded in output manifests', '✓') +
        metric('Multi-marketplace coverage', coverage + '%', multiRuns + ' of ' + runs.length + ' catalog runs', '⇄') +
        metric('Image download errors', imageErrors.toLocaleString('en-IN'), 'reported across completed runs', '⚑') +
      '</div>' +
      '<div class="dash-grid">' +
        '<section class="dash-panel"><div class="dash-panel-head"><div><h2>Marketplace momentum</h2><p>Source products by destination · based on recorded catalog runs</p></div><span class="dash-badge">WORKSPACE DATA</span></div><div class="momentum-list">' + (momentum || '<div class="empty-state">No marketplaces are assigned to this account.</div>') + '</div></section>' +
        '<section class="dash-panel"><div class="dash-panel-head"><div><h2>Marketplace profiles</h2><p>Destinations available to your role</p></div><button class="link-btn" data-action="open-templates">Manage →</button></div><div class="profile-list">' + (profiles || '<div class="empty-state">No marketplace access assigned.</div>') + '</div><div class="profile-foot">' + configured + ' of ' + allowedMarkets.length + ' available marketplaces have at least one active template.</div></section>' +
      '</div>' +
      '<div class="dash-bottom">' +
        '<section class="dash-panel"><div class="dash-panel-head"><div><h2>Recent catalog activity</h2><p>Source batches and their recorded marketplace outputs</p></div><button class="link-btn" data-action="open-history">Manage catalogs →</button></div>' +
          (recent.length ? '<div class="table-wrap"><table class="dash-table"><thead><tr><th>Catalog batch</th><th>Marketplaces</th><th>Products</th><th>Output rows</th><th>Status</th><th>Date</th></tr></thead><tbody>' + recentRows + '</tbody></table></div>' : empty) +
        '</section>' +
        '<section class="dash-panel workflow-panel"><div class="dash-panel-head"><div><h2>Catalog workflow</h2><p>From raw source to marketplace-ready files</p></div></div>' +
          '<div class="workflow-step"><span>01</span><div><b>Upload catalog</b><small>Bring in your Excel or CSV source file.</small></div></div>' +
          '<div class="workflow-step"><span>02</span><div><b>Choose marketplaces</b><small>Use the official templates configured for your team.</small></div></div>' +
          '<div class="workflow-step"><span>03</span><div><b>Map and review</b><small>Match source columns and check the output structure.</small></div></div>' +
          '<div class="workflow-step"><span>04</span><div><b>Export package</b><small>Download marketplace workbooks and SKU-organized images.</small></div></div>' +
          (canStart ? '<button class="btn btn-primary workflow-cta" data-action="start-run">Start a conversion →</button>' : '') +
        '</section>' +
      '</div>' + teamPanel;
    if (isTeamAdmin()) loadOverviewTeamAccess();
  }

  /* app.js starts its async authentication/bootstrap before this file is loaded.
     Replacing the global renderer ensures the authenticated first render uses this
     data-backed dashboard, while all existing navigation and permission checks remain. */
  renderOverview = renderUnifiedOverview;
})();