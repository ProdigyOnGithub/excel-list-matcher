const API = "/api";
const MARKETS = [
  { key: "myntra", label: "Myntra", short: "MY", note: "Fashion & lifestyle", asset: "/assets/marketplaces/myntra.svg" },
  { key: "amazon", label: "Amazon", short: "AM", note: "Seller Central templates", asset: "/assets/marketplaces/amazon.svg" },
  { key: "flipkart", label: "Flipkart", short: "FK", note: "Marketplace listings", asset: "/assets/marketplaces/flipkart.svg" },
  { key: "nykaa", label: "Nykaa Fashion", short: "NY", note: "Fashion & beauty", asset: "/assets/marketplaces/nykaa.svg" },
  { key: "ajio", label: "AJIO", short: "AJ", note: "Fashion & lifestyle" },
  { key: "meesho", label: "Meesho", short: "ME", note: "Supplier panel" }
];

const state = {
  view: "overview",
  member: null,
  workspace: null,
  workspaces: [],
  platformAdmin: false,
  platformAdminData: null,
  team: [],
  activities: [],
  templates: [],
  runs: [],
  sourceFile: null,
  sourceWorkbook: null,
  sourceSheet: "",
  sourceGrid: [],
  sourceHeaders: [],
  sourceRows: [],
  headerIndex: 0,
  sheetNames: [],
  selectedTemplateIds: [],
  templateCache: {},
  mappings: {},
  mappingMarketIdx: 0,
  mappingFilter: "",
  includeImages: true,
  skuColumn: -1,
  imageColumns: [],
  createdRun: null,
  exportBlob: null,
  exportName: "",
  exporting: false,
  templateSearchDraft: "",
  templateMarketplaceDraft: "",
  templateCategoryDraft: "",
  templateAddedFromDraft: "",
  templateAddedToDraft: "",
  templateAppliedFilters: { search:"", marketplace:"", category:"", from:"", to:"" }
};

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, ch => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[ch]));
}
function fmtBytes(n) {
  if (!n) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  const i = Math.min(Math.floor(Math.log(n) / Math.log(1024)), units.length - 1);
  return (n / Math.pow(1024, i)).toFixed(i ? 1 : 0) + " " + units[i];
}
function fmtDate(value) {
  if (!value) return "—";
  return new Date(value).toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}
function marketInfo(key) {
  return MARKETS.find(m => m.key === key) || { key, label: key, short: key.slice(0,2).toUpperCase(), note: "Marketplace template" };
}
function marketLogo(market, extraClass = "") {
  const m = typeof market === "string" ? marketInfo(market) : market;
  const mark = m.asset
    ? `<img src="${m.asset}" alt="${esc(m.label)}" loading="lazy">`
    : `<span class="market-wordmark">${esc(m.label === "Nykaa Fashion" ? "NYKAA" : m.label)}</span>`;
  return `<span class="market-logo ${esc(m.key)} ${extraClass}">${mark}</span>`;
}
function toast(message, isError = false) {
  const el = $("#toast");
  el.textContent = message;
  el.classList.toggle("error", isError);
  el.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => el.classList.remove("show"), 3400);
}
function getStoredToken() {
  try { return localStorage.getItem("catazo_token") || ""; } catch (_) { return ""; }
}
async function api(url, options = {}) {
  const headers = new Headers(options.headers || {});
  const token = getStoredToken();
  if (token && !headers.has("Authorization")) {
    headers.set("Authorization", "Bearer " + token);
  }
  if (state.workspace?.id && !url.startsWith("/account/workspaces") && !url.startsWith("/platform/admin/")) {
    headers.set("X-Workspace-Id", state.workspace.id);
  }
  const response = await fetch(API + url, {
    ...options,
    headers,
    credentials: options.credentials || "same-origin"
  });
  const type = response.headers.get("content-type") || "";
  let body;
  if (type.includes("application/json")) body = await response.json();
  else body = await response.text();
  if (response.status === 401) {
    try { localStorage.removeItem("catazo_token"); } catch (_) {}
    location.replace("/login?next=" + encodeURIComponent(location.pathname + location.search));
    throw new Error("Session expired. Redirecting to sign in...");
  }
  if (!response.ok) throw new Error(body?.detail || body?.error || body?.message || "Request failed (" + response.status + ").");
  return body;
}
function bindSignOutButton(button) {
  if (!button || button.dataset.signOutBound === "true") return;
  button.dataset.signOutBound = "true";
  button.hidden = false;
  button.addEventListener("click", async () => {
    if (button.disabled) return;
    const label = button.querySelector("[data-sign-out-label]");
    button.disabled = true;
    button.setAttribute("aria-busy", "true");
    if (label) label.textContent = "Signing out…";
    else button.textContent = "Signing out…";
    try {
      await fetch("/auth/logout", { method: "POST", credentials: "same-origin" });
      localStorage.removeItem("catazo_token");
      localStorage.removeItem("catazo_workspace_id");
      location.replace("/login");
    } catch (error) {
      button.disabled = false;
      button.removeAttribute("aria-busy");
      if (label) label.textContent = "Sign out";
      else button.textContent = "Sign out";
      toast(error?.message || "Could not sign out. Please try again.", true);
    }
  });
}
function setupAccountMenu() {
  const root = $("#account-menu");
  const trigger = $("#account-menu-trigger");
  const panel = $("#account-menu-panel");
  if (!root || !trigger || !panel) return;

  const email = String(state.member?.email || "").trim();
  const name = String(state.member?.name || email || "Account").trim();
  const displayName = name || "Account";
  const initialsSource = (displayName && displayName !== email ? displayName : email.split("@")[0]) || "A";
  const parts = initialsSource.split(/[\s._-]+/).filter(Boolean);
  const initials = (parts.length > 1 ? parts[0][0] + parts[1][0] : initialsSource.slice(0, 2)).toUpperCase();

  $("#account-avatar").textContent = initials || "A";
  $("#account-menu-avatar").textContent = initials || "A";
  $("#account-trigger-name").textContent = displayName;
  $("#account-menu-name").textContent = displayName;
  $("#account-menu-email").textContent = email;
  trigger.setAttribute("aria-label", "Account menu for " + displayName);
  bindSignOutButton($("#sign-out-button"));

  if (trigger.dataset.accountMenuBound === "true") return;
  trigger.dataset.accountMenuBound = "true";
  const closeMenu = () => {
    panel.hidden = true;
    trigger.setAttribute("aria-expanded", "false");
  };
  trigger.addEventListener("click", () => {
    const open = panel.hidden;
    panel.hidden = !open;
    trigger.setAttribute("aria-expanded", String(open));
  });
  document.addEventListener("click", event => {
    if (!root.contains(event.target)) closeMenu();
  });
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && !panel.hidden) {
      closeMenu();
      trigger.focus();
    }
  });
}
function updateWorkspaceSwitcher() {
  setupAccountMenu();
  const name = $("#workspace-name");
  const icon = $("#workspace-icon");
  const select = $("#workspace-switcher");
  const currentName = state.workspace?.name || "Workspace";
  if (name) name.textContent = currentName;
  if (icon) icon.textContent = currentName.trim().charAt(0).toUpperCase() || "W";
  if (!select) return;
  select.innerHTML = (state.workspaces || []).map(workspace =>
    '<option value="' + esc(workspace.id) + '">' + esc(workspace.name) + '</option>'
  ).join("");
  select.value = state.workspace?.id || "";
  select.hidden = (state.workspaces || []).length < 2;
  select.onchange = () => {
    const selected = state.workspaces.find(workspace => workspace.id === select.value);
    if (!selected) return;
    localStorage.setItem("catazo_workspace_id", selected.id);
    location.reload();
  };
}
function isTeamAdmin() { return !!state.member && ["owner", "admin"].includes(state.member.role); }
function canProcess() { return !!state.member && ["owner", "admin", "marketplace_manager"].includes(state.member.role); }
function canManageTemplates() { return canProcess(); }
function hasMarketAccess(key) {
  if (!state.member) return false;
  if (["owner", "admin"].includes(state.member.role)) return true;
  return (state.member.marketplace_keys || []).includes(key);
}
function roleName(role) {
  return ({ owner:"Admin / Owner", admin:"Admin / Owner", marketplace_manager:"Marketplace Manager", reviewer:"Reviewer", viewer:"Legacy Viewer" })[role] || role;
}
function marketNames(keys) {
  return (keys || []).map(key => marketInfo(key).label).join(", ");
}
function teamMarketplaceLogo(market) {
  const m = typeof market === "string" ? marketInfo(market) : market;
  return m.asset
    ? marketLogo(m, "team-market-logo")
    : `<span class="team-market-fallback ${esc(m.key)}" role="img" aria-label="${esc(m.label)}" title="${esc(m.label)}">${esc(m.short || String(m.label).slice(0,2).toUpperCase())}</span>`;
}
function updateNavigationAccess() {
  const access = {
    teamAdmin: isTeamAdmin(),
    canProcess: canProcess(),
    platformAdmin: state.platformAdmin === true
  };
  if (window.CatazoSidebar && typeof window.CatazoSidebar.setAccess === "function") {
    window.CatazoSidebar.setAccess(access);
    return;
  }
  // Defensive fallback while the shared sidebar component is loading.
  const team = $("#team-nav"), activity = $("#activity-nav"), label = $("#team-label");
  const platformGroup = $("#platform-admin-group"), platformNav = $("#platform-admin-nav"), platformLabel = $("#platform-admin-label");
  if (team) team.hidden = !access.teamAdmin;
  if (activity) activity.hidden = !access.teamAdmin;
  if (label) label.hidden = !access.teamAdmin;
  if (platformGroup) platformGroup.hidden = !access.platformAdmin;
  if (platformNav) platformNav.hidden = !access.platformAdmin;
  if (platformLabel) platformLabel.hidden = !access.platformAdmin;
}
function setView(view) {
  if (view === "team" || view === "activity") {
    if (!isTeamAdmin()) return toast("Only workspace Owners and Admins can open this section.", true);
  }
  if ((view === "platform-admin" || view === "platform-plans") && !state.platformAdmin) return toast("Platform Admin access is required.", true);
  if (view === "new-run" && !canProcess()) return toast("Your role is read-only for catalog processing.", true);
  state.view = view;
  updateNavigationAccess();
  if (window.CatazoSidebar && typeof window.CatazoSidebar.setActive === "function") {
    window.CatazoSidebar.setActive(view);
  } else {
    $$(".nav-item").forEach(btn => btn.classList.toggle("active", btn.dataset.view === view));
  }
  const labels = { overview: "Overview", "new-run": "New conversion", templates: "Marketplace templates", history: "Manage catalogs", team: "Team & Access", activity: "Activity log", "platform-admin": "Platform Admin", "platform-plans": "Plans & Billing" };
  $("#crumb-current").textContent = labels[view] || "Workspace";
  if (view === "overview") renderOverview();
  if (view === "new-run") renderWizard();
  if (view === "templates") renderTemplates();
  if (view === "history") renderHistory();
  if (view === "team") renderTeam();
  if (view === "activity") renderActivity();
  if (view === "platform-admin") renderPlatformAdmin();
  if (view === "platform-plans" && typeof window.renderPlatformPlans === "function") window.renderPlatformPlans();
}
function setPageHeading(eyebrow, title, subtitle, action = "") {
  return `<div class="section-headline">
    <div>${eyebrow ? '<div class="eyebrow">' + eyebrow + '</div>' : ''}<h1 class="page-title">${title}</h1><p class="page-subtitle">${subtitle}</p></div>
    ${action}
  </div>`;
}
async function refreshData() {
  const [t, r] = await Promise.all([api("/templates"), api("/runs")]);
  state.templates = t.templates || [];
  state.runs = r.runs || [];
}
function templatesFor(key) {
  return state.templates.filter(t => t.marketplace_key === key && t.active !== false);
}
function statCard(label, value, note, symbol) {
  return `<div class="stat-card"><div class="stat-top"><span>${label}</span><span class="stat-icon">${symbol}</span></div><strong class="stat-value">${value}<small class="stat-note">${note}</small></strong></div>`;
}

function renderOverview() {
  const processed = state.runs.filter(r => r.status === "completed").reduce((n, r) => n + Number(r.source_rows || 0), 0);
  const rowsGenerated = state.runs.reduce((n, r) => n + Number(r.ready_count || 0), 0);
  const imageErrors = state.runs.reduce((n, r) => n + Number(r.error_count || 0), 0);
  const configured = new Set(state.templates.map(t => t.marketplace_key)).size;
  const recent = state.runs.slice(0, 5);
  const startRunAction = canProcess() ? '<button class="btn btn-primary" data-action="start-run">＋ Start a conversion</button>' : '';
  const emptyRunAction = canProcess() ? '<button class="btn btn-dark" data-action="start-run">Create your first run →</button>' : '';
  $("#view").innerHTML = `
    <section class="hero">
      <div class="hero-copy">
        <div class="eyebrow"><span class="status-dot"></span> YOUR CATALOG OPERATIONS WORKSPACE</div>
        <h1>One raw catalog.<br>Every marketplace, <span style="color:#c8ed9f">in sync.</span></h1>
        <p>Turn messy product spreadsheets into structured marketplace templates. Map once, validate every field, and export product images in SKU-ready folders.</p>
        <div class="hero-actions">
          ${startRunAction}
          <button class="btn btn-secondary" data-action="open-templates">Manage marketplaces <span>↗</span></button>
        </div>
      </div>
      <div class="hero-side">
        <span class="micro-label">Marketplace templates ready</span>
        <strong>${configured}<small style="font-size:16px;color:#8ea38d"> / 6</small></strong>
        <small>Configure your official marketplace templates once. Reuse them for every catalog batch.</small>
      </div>
    </section>
    <div class="stats-grid">
      ${statCard("Products processed", processed.toLocaleString("en-IN"), "across completed runs", "↗")}
      ${statCard("Rows generated", rowsGenerated.toLocaleString("en-IN"), "across output workbooks", "✓")}
      ${statCard("Image download errors", imageErrors.toLocaleString("en-IN"), "review failed image links", "◷")}
      ${statCard("Templates configured", configured + " / 6", "marketplace adapters", "▤")}
    </div>
    <div class="content-grid">
      <section class="panel">
        <div class="panel-pad">
          <div class="section-head"><div><h2 class="section-title">Recent conversions</h2><p class="section-caption">Your latest catalog processing activity</p></div><button class="small-link" data-action="open-history">Manage catalogs →</button></div>
          ${recent.length ? `<div class="table-wrap"><table class="data-table"><thead><tr><th>Source file</th><th>Products</th><th>Marketplace</th><th>Status</th><th>Created</th></tr></thead><tbody>${recent.map(r => {
            const keys = Array.isArray(r.marketplace_keys) ? r.marketplace_keys : [];
            return `<tr><td><span class="table-primary">${esc(r.source_filename)}</span><br><span class="table-muted">Catalog batch</span></td><td>${Number(r.source_rows || 0).toLocaleString("en-IN")}</td><td><div class="market-stack">${keys.map(k => marketLogo(k)).join("") || "—"}</div></td><td><span class="pill ${r.status === "completed" ? "pill-ready" : r.status === "failed" ? "pill-error" : "pill-draft"}">${esc(r.status || "uploaded")}</span></td><td>${fmtDate(r.created_at)}</td></tr>`;
          }).join("")}</tbody></table></div>` : `<div class="empty-state"><div class="empty-icon">⇧</div><h3>Your first catalog run starts here</h3><p>Upload a raw product file, choose a marketplace template, and let Catazo handle the repetitive mapping work.</p>${emptyRunAction}</div>`}
        </div>
      </section>
      <section class="panel panel-pad">
        <div class="section-head"><div><h2 class="section-title">Manage marketplaces</h2><p class="section-caption">Configure the marketplace formats your team works with</p></div></div>
        <div class="market-list">${MARKETS.filter(m => hasMarketAccess(m.key)).map(m => {
          const count = templatesFor(m.key).length;
          return `<div class="market-row">${marketLogo(m)}<div class="market-name"><b>${m.label}</b><small>${m.note}</small></div><span class="market-status">${count ? count + " template" + (count > 1 ? "s" : "") : "Not configured"}</span></div>`;
        }).join("")}</div>
        <button class="btn btn-secondary" style="width:100%;margin-top:14px" data-action="open-templates">Manage marketplaces →</button>
      </section>
    </div>
    <section class="section-gap">
      <div class="section-head"><div><h2 class="section-title">The workflow</h2><p class="section-caption">A repeatable process from raw data to marketplace-ready files</p></div></div>
      <div class="market-grid">
        <div class="panel panel-pad"><div class="eyebrow">01 · INGEST</div><h3 class="section-title" style="margin-top:9px">Upload once</h3><p class="section-caption">Bring in your source Excel, CSV and image links.</p></div>
        <div class="panel panel-pad"><div class="eyebrow">02 · TRANSFORM</div><h3 class="section-title" style="margin-top:9px">Map intelligently</h3><p class="section-caption">Reuse marketplace-specific field mappings and rules.</p></div>
        <div class="panel panel-pad"><div class="eyebrow">03 · EXPORT</div><h3 class="section-title" style="margin-top:9px">Ship the package</h3><p class="section-caption">Download completed workbooks and SKU-organized assets.</p></div>
      </div>
    </section>`;
}

function renderTemplates() {
  const manage = canManageTemplates();
  const allTemplates = (state.templates || []).filter(t => t.active !== false);
  const applied = state.templateAppliedFilters || { search:"", marketplace:"", category:"", from:"", to:"" };
  const search = String(applied.search || "").trim().toLowerCase();
  const marketplace = applied.marketplace || "";
  const category = applied.category || "";
  const from = applied.from || "";
  const to = applied.to || "";
  const dateKey = value => {
    if (!value) return "";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "";
    return date.getFullYear() + "-" + String(date.getMonth() + 1).padStart(2, "0") + "-" + String(date.getDate()).padStart(2, "0");
  };
  const categories = [...new Set(allTemplates.map(t => String(t.category || "").trim()).filter(Boolean))]
    .sort((a,b) => a.localeCompare(b));
  const visibleMarkets = MARKETS.filter(m => hasMarketAccess(m.key));
  const filtered = allTemplates.filter(t => {
    const marketLabel = String(t.marketplace_label || marketInfo(t.marketplace_key).label || "");
    const searchable = [t.template_name, t.category, t.file_name, marketLabel].join(" ").toLowerCase();
    const addedOn = dateKey(t.created_at);
    return (!search || searchable.includes(search)) &&
      (!marketplace || t.marketplace_key === marketplace) &&
      (!category || String(t.category || "") === category) &&
      (!from || (addedOn && addedOn >= from)) &&
      (!to || (addedOn && addedOn <= to));
  });
  filtered.sort((a,b) => new Date(b.created_at || 0).getTime() - new Date(a.created_at || 0).getTime());
  const marketOptions = visibleMarkets.map(m => '<option value="' + esc(m.key) + '" ' + (state.templateMarketplaceDraft === m.key ? "selected" : "") + '>' + esc(m.label) + '</option>').join("");
  const categoryOptions = categories.map(c => '<option value="' + esc(c) + '" ' + (state.templateCategoryDraft === c ? "selected" : "") + '>' + esc(c) + '</option>').join("");
  const formatFilters = '<div class="template-library-filters">' +
    '<div class="template-filter-field template-search-field"><input id="template-search" type="search" aria-label="Template name" value="' + esc(state.templateSearchDraft || "") + '" placeholder="Search template names…"></div>' +
    '<div class="template-filter-field"><select id="template-market-filter" aria-label="Marketplace"><option value="">All marketplaces</option>' + marketOptions + '</select></div>' +
    '<div class="template-filter-field"><select id="template-category-filter" aria-label="Category"><option value="">All categories</option>' + categoryOptions + '</select></div>' +
    '<div class="template-filter-field template-date-range"><div class="template-date-inputs"><input id="template-added-from" type="date" aria-label="Added on from" value="' + esc(state.templateAddedFromDraft || "") + '"><span>to</span><input id="template-added-to" type="date" aria-label="Added on to" value="' + esc(state.templateAddedToDraft || "") + '"></div></div>' +
    '<button class="btn btn-primary template-filter-go" data-action="apply-template-filters">Go</button>' +
    '</div>';
  const rows = filtered.map(t => {
    const marketLabel = t.marketplace_label || marketInfo(t.marketplace_key).label;
    const fileName = t.file_name || "Unnamed file";
    const extension = (String(fileName).split(".").pop() || "FILE").toUpperCase();
    const size = fmtBytes(Number(t.file_bytes || 0));
    const added = t.created_at ? new Date(t.created_at).toLocaleDateString("en-IN", { day:"2-digit", month:"short", year:"numeric" }) : "—";
    const actions = manage
      ? '<div class="template-library-actions"><button class="small-link" data-action="edit-template" data-id="' + esc(t.id) + '">Edit</button><button class="small-link danger-link" data-action="delete-template" data-id="' + esc(t.id) + '">Remove</button></div>'
      : '<span class="pill pill-draft">Read only</span>';
    return '<tr>' +
      '<td><div class="template-library-market">' + marketLogo(t.marketplace_key) + '<span>' + esc(marketLabel) + '</span></div></td>' +
      '<td>' + esc(t.category || "—") + '</td>' +
      '<td><div class="template-library-name"><b>' + esc(t.template_name || "Untitled template") + '</b><small>' + esc(fileName) + '</small></div></td>' +
      '<td class="template-library-date">' + esc(added) + '</td>' +
      '<td><span class="template-file-type">' + esc(extension) + '</span><small class="template-file-size">' + esc(size) + '</small></td>' +
      '<td>' + actions + '</td></tr>';
  }).join("");
  const action = manage ? '<button class="btn btn-primary v11-add-template" data-action="add-template">＋ Add marketplace template</button>' : "";
  const emptyMessage = allTemplates.length
    ? '<div class="empty-state"><div class="empty-icon">⌕</div><h3>No matching templates</h3><p>Change your search or filters to see other templates.</p></div>'
    : '<div class="empty-state"><div class="empty-icon">▤</div><h3>No templates configured yet</h3><p>Add an official marketplace template to make it available in catalog workflows.</p>' + (manage ? '<button class="btn btn-primary" data-action="add-template">＋ Add marketplace template</button>' : '') + '</div>';
  $("#view").innerHTML = `
    ${setPageHeading("", "Marketplace Templates", "Manage official category templates across your marketplaces.", action)}
    ${formatFilters}
    <section class="panel panel-pad template-library-panel">
      ${filtered.length ? '<div class="template-library-count">' + filtered.length.toLocaleString("en-IN") + ' template' + (filtered.length === 1 ? '' : 's') + '</div><div class="table-wrap"><table class="data-table template-library-table"><thead><tr><th>Marketplace</th><th>Category</th><th>Template name</th><th>Added on</th><th>File</th><th>Actions</th></tr></thead><tbody>' + rows + '</tbody></table></div>' : emptyMessage}
    </section>
  `;
}

function renderHistory() {
  const action = canProcess() ? '<button class="btn btn-primary" data-action="start-run">＋ New conversion</button>' : "";
  const emptyAction = canProcess() ? '<button class="btn btn-dark" data-action="start-run">Start a conversion →</button>' : "";
  $("#view").innerHTML = `
    ${setPageHeading("CATALOG OPERATIONS", "Manage catalogs", "View and manage catalog batches available within your assigned marketplace access.", action)}
    <section class="panel" style="margin-top:22px"><div class="panel-pad">
      ${state.runs.length ? `<div class="table-wrap"><table class="data-table"><thead><tr><th>Source file</th><th>Products</th><th>Targets</th><th>Rows generated</th><th>Image errors</th><th>Status</th><th>Created</th></tr></thead><tbody>${state.runs.map(r => {
        const keys = Array.isArray(r.marketplace_keys) ? r.marketplace_keys : [];
        return `<tr><td><span class="table-primary">${esc(r.source_filename)}</span><br><span class="table-muted">${fmtBytes(Number(r.source_bytes || 0))}</span></td><td>${Number(r.source_rows || 0).toLocaleString("en-IN")}</td><td><div class="market-stack">${keys.map(k => marketLogo(k)).join("") || "—"}</div></td><td>${Number(r.ready_count || 0)}</td><td>${Number(r.error_count || 0)}</td><td><span class="pill ${r.status === "completed" ? "pill-ready" : r.status === "failed" ? "pill-error" : "pill-draft"}">${esc(r.status || "uploaded")}</span></td><td>${fmtDate(r.created_at)}</td></tr>`;
      }).join("")}</tbody></table></div>` : `<div class="empty-state"><div class="empty-icon">◷</div><h3>No conversions yet</h3><p>Catalog runs you are permitted to access will appear here.</p>${emptyAction}</div>`}
    </div></section>`;
}

async function renderTeam() {
  $("#view").innerHTML = `
    ${setPageHeading("WORKSPACE ADMINISTRATION", "Team & Access", "Invite colleagues and control which marketplaces each person can work with.", '<button class="btn btn-primary team-invite-button" data-action="invite-teammate">＋ Invite teammate</button>')}
    <section class="panel team-panel"><div class="panel-pad"><div class="table-wrap" id="team-table-wrap"><div class="loading-state">Loading teammates…</div></div></div></section>
    <section class="panel role-reference"><div class="panel-pad"><div class="section-head"><div><h2 class="section-title">Role permissions</h2><p class="section-caption">Each teammate has one role. Marketplace Managers and Reviewers are limited to their assigned marketplaces.</p></div></div><div class="table-wrap"><table class="data-table role-permissions-table"><thead><tr><th>Role</th><th>Permissions</th><th>Marketplace access</th></tr></thead><tbody>
      <tr><td><span class="role-pill">Admin / Owner</span></td><td>Full workspace control. Invite and manage teammates, assign roles, manage templates and catalog operations, and administer workspace settings.</td><td>All marketplaces</td></tr>
      <tr><td><span class="role-pill">Marketplace Manager</span></td><td>Upload and process catalogs, manage templates and prepare exports for marketplace listings.</td><td>Assigned marketplaces</td></tr>
      <tr><td><span class="role-pill">Reviewer</span></td><td>Inspect listings and review or approve product images. Cannot import or process catalogs or edit templates.</td><td>Assigned marketplaces</td></tr>
    </tbody></table></div></div></section>
  `;
  try {
    const result = await api("/team");
    state.team = result.members || [];
    const rows = state.team.map(m => {
      const isOwner = m.role === "owner";
      const cannotEdit = isOwner;
      const statusClass = m.status === "active" ? "pill-ready" : m.status === "pending" ? "pill-draft" : "pill-error";
      const scope = ["owner","admin"].includes(m.role) ? "All marketplaces" : marketNames(m.marketplace_keys) || "No marketplaces";
      const name = m.full_name || m.email.split("@")[0];
      const actions = cannotEdit ? '<span class="table-muted">—</span>' : m.status === "suspended"
        ? `<button class="small-link" data-action="reinvite-member" data-id="${m.id}">Invite again</button>`
        : `<button class="small-link" data-action="edit-member" data-id="${m.id}">Edit</button><button class="small-link danger-link" data-action="deactivate-member" data-id="${m.id}">${m.status === "pending" ? "Cancel invite" : "Deactivate"}</button>`;
      return `<tr><td><div class="team-person"><span class="team-initial">${esc(name.slice(0,1).toUpperCase())}</span><span><b>${esc(name)}</b><small>${esc(m.email)}</small></span></div></td><td><span class="role-pill">${esc(roleName(m.role))}</span></td><td><div class="team-markets">${esc(scope)}</div></td><td><span class="pill ${statusClass}">${m.status === "pending" ? "Invitation pending" : m.status === "suspended" ? "Deactivated" : "Active"}</span></td><td><div class="team-actions">${actions}</div></td></tr>`;
    }).join("");
    $("#team-table-wrap").innerHTML = state.team.length
      ? `<table class="data-table team-table"><thead><tr><th>Teammate</th><th>Role</th><th>Marketplace access</th><th>Status</th><th></th></tr></thead><tbody>${rows}</tbody></table>`
      : '<div class="empty-state"><div class="empty-icon">♧</div><h3>No teammates yet</h3><p>Invite the people who manage your marketplace catalogs.</p><button class="btn btn-primary" data-action="invite-teammate">＋ Invite your first teammate</button></div>';
  } catch (error) {
    $("#team-table-wrap").innerHTML = '<div class="alert alert-error">' + esc(error.message) + '</div>';
  }
}

function openTeamModal(id = "", seed = null) {
  const existing = id ? state.team.find(m => m.id === id) : null;
  const member = existing || seed || null;
  const editing = !!existing;
  const currentRole = member?.role || "marketplace_manager";
  const currentMarkets = Array.isArray(member?.marketplace_keys) ? member.marketplace_keys : [];
  const options = ["admin","marketplace_manager","reviewer"];
  const roleOptions = options.map(role => `<option value="${role}" ${currentRole === role ? "selected" : ""}>${roleName(role)}</option>`).join("") + (currentRole === "viewer" ? '<option value="viewer" selected disabled>Legacy Viewer — choose a new role</option>' : "");
  const configuredMarketplaces = MARKETS.filter(m => hasMarketAccess(m.key) && (templatesFor(m.key).length > 0 || currentMarkets.includes(m.key)));
  const markets = configuredMarketplaces.length
    ? configuredMarketplaces.map(m => `<label class="team-market-option" title="${esc(m.label)}"><span class="team-market-logo-wrap">${teamMarketplaceLogo(m)}</span><input type="checkbox" name="marketplace_keys" value="${m.key}" aria-label="${esc(m.label)} access" ${currentMarkets.includes(m.key) ? "checked" : ""}></label>`).join("")
    : '<div class="team-market-empty">No marketplaces are configured yet. Add an active marketplace template under Marketplaces first.</div>';
  $("#modal-root").innerHTML = `
    <div class="modal-backdrop" data-action="close-modal"><div class="modal team-modal" role="dialog" aria-modal="true" aria-labelledby="team-modal-title">
      <div class="modal-head"><div><h2 id="team-modal-title">${editing ? "Edit teammate access" : "Invite teammate"}</h2><p>${editing ? "Change this teammate's role or marketplace assignments." : "Invite a colleague to the Email Fashion workspace."}</p></div><button class="modal-close" data-action="close-modal">×</button></div>
      <form id="team-member-form">
        <div class="field"><label for="member-name">Name</label><input id="member-name" name="full_name" value="${esc(member?.full_name || "")}" placeholder="Teammate name"></div>
        <div class="field"><label for="member-email">Work email</label><input id="member-email" name="email" type="email" value="${esc(member?.email || "")}" placeholder="name@company.com" ${editing ? "readonly" : "required"}></div>
        <div class="field"><label for="member-role">Role</label><select id="member-role" name="role" required>${roleOptions}</select><span class="field-hint" id="role-help"></span></div>
        <div class="field" id="market-scope-field"><label>Marketplace access</label><div class="team-market-grid">${markets}</div><span class="field-hint">Select one or more configured marketplaces. Admin / Owner automatically has access to all marketplaces.</span></div>
        <div class="modal-footer"><button type="submit" class="btn btn-primary" id="save-team-member">${editing ? "Save access changes" : "Create invitation"} →</button></div>
      </form>
    </div></div>`;
  const roleHelp = {
    admin: "Admin / Owner has full workspace control, including teammate management, role assignment, workspace settings and all marketplaces.",
    marketplace_manager: "Marketplace Manager can upload and process catalogs, manage templates and prepare exports for assigned marketplaces.",
    reviewer: "Reviewer can inspect listings and review or approve product images in assigned marketplaces. Catalog processing and template edits are restricted.",
    viewer: "Viewer is no longer an assignable role. Choose Admin / Owner, Marketplace Manager or Reviewer to replace this legacy access."
  };
  const updateRoleHelp = () => {
    const role = $("#member-role").value;
    $("#role-help").textContent = roleHelp[role] || "Admin / Owner has full control over the workspace, team, settings and all marketplaces."; 
    $("#market-scope-field").hidden = ["owner","admin"].includes(role);
  };
  $("#member-role").addEventListener("change", updateRoleHelp);
  updateRoleHelp();

  $("#team-member-form").addEventListener("submit", async event => {
    event.preventDefault();
    const form = event.currentTarget;
    const role = $("#member-role").value;
    const keys = $$('input[name="marketplace_keys"]:checked', form).map(el => el.value);
    if (!options.includes(role)) return toast("Choose one of the three available roles before saving.", true);
    if (!["owner","admin"].includes(role) && !keys.length) return toast(configuredMarketplaces.length ? "Select at least one configured marketplace for this role." : "Add an active marketplace template under Marketplaces before assigning this role.", true);
    const body = {
      id: member?.id,
      email: $("#member-email").value.trim(),
      full_name: $("#member-name").value.trim(),
      role,
      marketplace_keys: ["owner","admin"].includes(role) ? [] : keys
    };
    const button = $("#save-team-member");
    button.disabled = true;
    button.textContent = editing ? "Saving…" : "Creating invitation…";
    try {
      if (editing) {
        await api("/team", { method:"PATCH", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body) });
        $("#modal-root").innerHTML = "";
        toast("Teammate permissions updated.");
        await renderTeam();
      } else {
        const result = await api("/team", { method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body) });
        const shareUrl = result.invite_url || (location.origin + "/login");
        $("#modal-root").innerHTML = `
          <div class="modal-backdrop"><div class="modal invite-success" role="dialog" aria-modal="true">
            <div class="success-mark">✓</div><h2>Invitation created</h2>
            <p>${result.email_sent ? "An invitation email has been sent to " : "Share this sign-in link with "}<b>${esc(body.email)}</b>.</p>
            <label for="invite-link">Workspace sign-in link</label><div class="copy-line"><input id="invite-link" value="${esc(shareUrl)}" readonly><button type="button" class="btn btn-secondary" data-action="copy-invite">Copy</button></div>
            <p class="field-hint">${result.email_sent ? "They can sign in using the invited email address." : "Email delivery is not configured yet, so share this link directly. Access is granted only to the invited email."}</p>
            <div class="modal-footer"><button type="button" class="btn btn-primary" data-action="close-modal">Done</button></div>
          </div></div>`;
        await renderTeam();
      }
    } catch (error) {
      toast(error.message, true);
      button.disabled = false;
      button.textContent = editing ? "Save access changes" : "Create invitation →";
    }
  });
}

async function renderActivity() {
  if (typeof window.renderActivityEnhanced === "function") return window.renderActivityEnhanced();
  $("#view").innerHTML = `
    ${setPageHeading("WORKSPACE ADMINISTRATION", "Activity log", "A record of teammate changes, catalog uploads, exports and template updates.")}
    <section class="panel activity-panel"><div class="panel-pad"><div id="activity-feed"><div class="loading-state">Loading activity…</div></div></div></section>
  `;
  try {
    const result = await api("/activity");
    state.activities = result.activities || [];
    const descriptions = {
      workspace_initialized:"Workspace created",
      teammate_invited:"Teammate invited",
      teammate_joined:"Teammate joined the workspace",
      teammate_permissions_updated:"Teammate permissions updated",
      teammate_deactivated:"Teammate deactivated",
      teammate_invite_cancelled:"Teammate invitation cancelled",
      catalog_uploaded:"Catalog uploaded",
      catalog_run_updated:"Catalog run updated",
      catalog_export_completed:"Catalog export completed",
      catalog_export_downloaded:"Catalog export downloaded",
      marketplace_template_added:"Marketplace template added",
      marketplace_template_updated:"Marketplace template updated",
      marketplace_template_removed:"Marketplace template removed",
      marketplace_template_downloaded:"Marketplace template downloaded"
    };
    const summary = item => {
      const d = item.details || {};
      if (item.action === "teammate_invited") return (d.email || "A teammate") + " · " + roleName(d.role || "viewer");
      if (item.action === "teammate_permissions_updated") return (d.email || "A teammate") + " · " + roleName(d.role || "viewer");
      if (item.action === "teammate_deactivated") return d.email || "Workspace access removed";
      if (item.action === "catalog_uploaded") return (d.source_filename || "Source catalog") + " · " + Number(d.source_rows || 0).toLocaleString("en-IN") + " records";
      if (item.action === "catalog_export_completed") return (d.source_filename || "Catalog") + " · " + Number(d.ready_count || 0).toLocaleString("en-IN") + " rows prepared";
      if (item.action === "catalog_export_downloaded") return (d.source_filename || "Catalog") + " · " + marketNames(d.marketplace_keys);
      if (item.action.startsWith("marketplace_template_")) return (d.template_name || "Marketplace template") + (d.marketplace_key ? " · " + marketInfo(d.marketplace_key).label : "");
      return d.source_filename || d.email || item.entity_type || "Workspace";
    };
    $("#activity-feed").innerHTML = state.activities.length ? `
      <div class="activity-feed">${state.activities.map(item => `
        <div class="activity-row"><span class="activity-dot"></span><div class="activity-main"><b>${esc(descriptions[item.action] || item.action.replace(/_/g," "))}</b><span>${esc(summary(item))}</span><small>${esc(item.actor_name || item.actor_email || "System")} · ${esc(item.actor_email || "")}</small></div><time>${fmtDate(item.created_at)}</time></div>
      `).join("")}</div>`
      : '<div class="empty-state"><div class="empty-icon">☷</div><h3>No activity recorded yet</h3><p>Workspace actions will appear here as your team uses Catazo.</p></div>';
  } catch (error) {
    $("#activity-feed").innerHTML = '<div class="alert alert-error">' + esc(error.message) + '</div>';
  }
}

async function deactivateTeammate(id) {
  const member = state.team.find(m => m.id === id);
  if (!member || !confirm("Deactivate " + member.email + "? They will immediately lose workspace access.")) return;
  try {
    await api("/team", { method:"DELETE", headers:{"Content-Type":"application/json"}, body:JSON.stringify({id}) });
    toast("Workspace access deactivated.");
    await renderTeam();
  } catch (error) { toast(error.message, true); }
}

function renderWizard() {
  const step = state.currentStep || 1;
  const steps = [
    ["01", "Source file"],
    ["02", "Destinations"],
    ["03", "Field mapping"],
    ["04", "Export"]
  ];
  const stepbar = `<div class="wizard-steps">${steps.map((s,i) => `<div class="step ${step === i+1 ? "active" : step > i+1 ? "done" : ""}"><span class="step-num">${step > i+1 ? "✓" : s[0]}</span><span>${s[1]}</span></div>`).join("")}</div>`;
  let body = "";
  if (step === 1) body = renderSourceStep();
  if (step === 2) body = renderDestinationStep();
  if (step === 3) body = renderMappingStep();
  if (step === 4) body = renderExportStep();
  $("#view").innerHTML = `
    <div class="wizard-head">${setPageHeading("NEW CATALOG RUN", "Build a marketplace-ready catalog", "Follow the steps to transform one source catalog into one or more marketplace templates.")}</div>
    ${stepbar}
    <section class="wizard-card">${body}</section>
  `;
  if (step === 3) wireMappingControls();
}
function renderSourceStep() {
  const file = state.sourceFile;
  return `
    <div class="eyebrow">STEP 01 · SOURCE INGESTION</div>
    <h2 style="margin-top:10px">Start with your raw catalog</h2>
    <p>Upload the spreadsheet your team receives today. We’ll inspect its sheets, identify the header row and detect likely SKU and image columns.</p>
    <label class="dropzone ${file ? "has-file" : ""}" id="source-drop">
      <input id="source-file-input" type="file" accept=".xlsx,.xls,.xlsm,.csv">
      <span class="upload-symbol">⇧</span>
      <strong>Drop your source catalog here</strong>
      <p>or click to browse · XLSX, XLSM, XLS or CSV · recommended under 25 MB</p>
      <span class="btn btn-secondary">Choose source file</span>
    </label>
    ${file ? `<div class="file-summary"><div class="file-symbol">▤</div><div class="file-details"><b>${esc(file.name)}</b><small>${fmtBytes(file.size)} · ${state.sourceRows.length.toLocaleString("en-IN")} data rows · ${state.sourceHeaders.length} detected columns · Sheet: ${esc(state.sourceSheet)}</small></div><button class="file-remove" data-action="remove-source" title="Remove file">×</button></div>
      <div class="form-row">
        <div class="field"><label>Source sheet</label><select id="source-sheet">${state.sheetNames.map(n => `<option value="${esc(n)}" ${n === state.sourceSheet ? "selected" : ""}>${esc(n)}</option>`).join("")}</select><span class="field-hint">Choose the sheet containing your product rows.</span></div>
        <div class="field"><label>Source header row</label><input id="source-header-row" type="number" min="1" max="100" value="${state.headerIndex + 1}"><span class="field-hint">Change this if the detected column names are on a different row.</span></div>
      </div>
      <div class="section-head section-gap"><div><h3 class="section-title">Source preview</h3><p class="section-caption">First 4 records from the selected sheet</p></div><span class="pill pill-ready">${state.sourceRows.length.toLocaleString("en-IN")} products detected</span></div>
      ${renderSourcePreview()}
      <div class="alert alert-info" style="margin-top:14px">Image columns detected: <b>${state.imageColumns.length ? state.imageColumns.map(i => esc(state.sourceHeaders[i])).join(", ") : "None detected yet"}</b>. You can adjust these later before packaging assets.</div>` : ""}
    <div class="wizard-footer"><span class="field-hint">Your source file is retained in this run’s private workspace.</span><button class="btn btn-primary" data-action="next-source" ${file ? "" : "disabled"}>Continue to destinations →</button></div>
  `;
}
function renderSourcePreview() {
  const rows = state.sourceRows.slice(0,4);
  const headers = state.sourceHeaders.slice(0,7);
  return `<div class="preview-table"><table class="data-table"><thead><tr>${headers.map(h => `<th>${esc(h || "Unnamed")}</th>`).join("")}</tr></thead><tbody>${rows.map(row => `<tr>${headers.map((h,i) => `<td title="${esc(row[i] ?? "")}">${esc(String(row[i] ?? "").slice(0,70))}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}
function renderDestinationStep() {
  const cards = MARKETS.filter(m => hasMarketAccess(m.key)).map(m => {
    const items = templatesFor(m.key);
    const selected = state.selectedTemplateIds.some(id => items.some(t => t.id === id));
    return `<button class="market-card ${selected ? "selected" : ""} ${items.length ? "" : "disabled"}" data-action="select-market" data-market="${m.key}" ${items.length ? "" : "title='Add an official template under Manage marketplaces first'"}>${marketLogo(m)}<span class="market-card-copy"><b>${m.label}</b><small>${items.length ? items.length + " template" + (items.length > 1 ? "s" : "") + " available" : "Template needed"}</small></span><span class="market-check">✓</span></button>`;
  }).join("");
  const selected = state.selectedTemplateIds.map(id => state.templates.find(t => t.id === id)).filter(Boolean);
  return `
    <div class="eyebrow">STEP 02 · MARKETPLACE DESTINATIONS</div>
    <h2 style="margin-top:10px">Where should this catalog go?</h2>
    <p>Select the marketplaces you want to prepare. A marketplace becomes selectable after its official template is configured under Manage marketplaces.</p>
    <div class="market-grid">${cards}</div>
    <div class="section-gap">
      <div class="section-head"><div><h3 class="section-title">Selected output templates</h3><p class="section-caption">Choose the right category template for each marketplace.</p></div><span class="pill ${selected.length ? "pill-ready" : "pill-draft"}">${selected.length} selected</span></div>
      ${selected.length ? selected.map(t => `<div class="file-summary" style="margin-bottom:8px">${marketLogo(t.marketplace_key)}<div class="file-details"><b>${esc(t.marketplace_label)} · ${esc(t.template_name)}</b><small>${esc(t.category)} · header row ${t.header_row} · data starts row ${t.data_start_row}</small></div><button class="file-remove" data-action="remove-target" data-id="${t.id}">×</button></div>`).join("") : `<div class="empty-state" style="padding:24px"><div class="empty-icon">▤</div><h3>No output template selected</h3><p>Open Manage marketplaces to upload at least one official marketplace template before continuing.</p><button class="btn btn-secondary" data-action="open-templates">Manage marketplaces →</button></div>`}
    </div>
    <div class="wizard-footer"><button class="btn btn-secondary" data-action="wizard-back">← Back</button><button class="btn btn-primary" data-action="next-destinations" ${selected.length ? "" : "disabled"}>Continue to field mapping →</button></div>
  `;
}
function renderMappingStep() {
  const selected = state.selectedTemplateIds.map(id => state.templates.find(t => t.id === id)).filter(Boolean);
  if (!selected.length) return '<div class="empty-state"><h3>No templates selected</h3><button class="btn btn-secondary" data-action="wizard-back">Go back</button></div>';
  state.mappingMarketIdx = Math.min(state.mappingMarketIdx, selected.length - 1);
  const active = selected[state.mappingMarketIdx];
  const cache = state.templateCache[active.id];
  if (!cache) return `<div class="empty-state"><span class="spinner"></span><h3>Reading ${esc(active.marketplace_label)} template…</h3><p>Loading the official workbook and inspecting its column structure.</p></div>`;
  const fields = cache.headers || [];
  const mapping = state.mappings[active.id] || {};
  const mapped = fields.filter(f => mapping[f] !== undefined && mapping[f] !== null && mapping[f] !== "").length;
  const filter = state.mappingFilter.toLowerCase();
  const visible = fields.filter(f => !filter || f.toLowerCase().includes(filter)).slice(0,100);
  return `
    <div class="eyebrow">STEP 03 · FIELD MAPPING</div>
    <h2 style="margin-top:10px">Match source fields to marketplace fields</h2>
    <p>Catazo suggests mappings from column names. Review them before export; unmapped fields stay blank rather than being guessed.</p>
    <div class="toolbar" style="margin:0 0 15px;flex-wrap:wrap">
      ${selected.map((t,i) => `<button class="btn ${i === state.mappingMarketIdx ? "btn-dark" : "btn-secondary"}" data-action="mapping-tab" data-index="${i}">${esc(t.marketplace_label)} · ${esc(t.category)}</button>`).join("")}
    </div>
    <div class="mapping-toolbar">
      <div class="mapping-summary"><b>${mapped} / ${fields.length} mapped</b><span>· ${fields.length - mapped} need mapping</span></div>
      <input id="mapping-filter" placeholder="Search marketplace fields…" value="${esc(state.mappingFilter)}" style="width:220px;height:34px;padding:0 10px;border:1px solid #e0e6df;border-radius:7px;font-size:9px">
    </div>
    <div class="mapping-list">
      ${visible.map((field, i) => {
        const selectedSource = mapping[field];
        const isMapped = selectedSource !== undefined && selectedSource !== null && selectedSource !== "";
        return `<div class="mapping-row">
          <div class="mapping-target"><b title="${esc(field)}">${esc(field)}</b><small>Marketplace field</small></div>
          <div class="mapping-arrow">←</div>
          <select data-target-field="${esc(field)}"><option value="">— Leave blank —</option>${state.sourceHeaders.map((h,idx) => `<option value="${idx}" ${String(selectedSource) === String(idx) ? "selected" : ""}>${esc(h || "Column " + (idx+1))}</option>`).join("")}</select>
          <span class="mapping-status ${isMapped ? "ok" : ""}">${isMapped ? "✓ Suggested" : "Unmapped"}</span>
        </div>`;
      }).join("")}
      ${fields.length > visible.length ? `<div style="padding:12px;color:#909b92;font-size:9px;text-align:center">Showing ${visible.length} of ${fields.length} fields. Search above to narrow the list.</div>` : ""}
    </div>
    <div class="form-row" style="margin-top:16px">
      <div class="field"><label>SKU / product identifier column</label><select id="sku-column">${sourceColumnOptions(state.skuColumn)}</select><span class="field-hint">Used to name product image folders.</span></div>
      <div class="field"><label>Image URL columns</label><select id="image-columns" multiple size="3">${state.sourceHeaders.map((h,i) => `<option value="${i}" ${state.imageColumns.includes(i) ? "selected" : ""}>${esc(h || "Column " + (i+1))}</option>`).join("")}</select><span class="field-hint">Select one or more columns containing public image URLs.</span></div>
    </div>
    <div class="alert alert-info">Important: “Suggested” means a header-based match, not a verified marketplace rule. The gold-standard Myntra output and marketplace data definitions will let us improve these mappings and add trusted dropdown/value validation.</div>
    <div class="wizard-footer"><button class="btn btn-secondary" data-action="wizard-back">← Back</button><button class="btn btn-primary" data-action="next-mapping">Review & export →</button></div>
  `;
}
function sourceColumnOptions(selected) {
  return '<option value="">Choose a column</option>' + state.sourceHeaders.map((h,i) => `<option value="${i}" ${String(selected) === String(i) ? "selected" : ""}>${esc(h || "Column " + (i+1))}</option>`).join("");
}
function renderExportStep() {
  const selected = state.selectedTemplateIds.map(id => state.templates.find(t => t.id === id)).filter(Boolean);
  const mappingStats = selected.map(t => {
    const cache = state.templateCache[t.id] || { headers: [] };
    const mapping = state.mappings[t.id] || {};
    const count = cache.headers.filter(h => mapping[h] !== undefined && mapping[h] !== "").length;
    return { t, count, total: cache.headers.length };
  });
  const totalMapped = mappingStats.reduce((n,x) => n+x.count,0);
  const totalFields = mappingStats.reduce((n,x) => n+x.total,0);
  return `
    <div class="eyebrow">STEP 04 · EXPORT PACKAGE</div>
    <h2 style="margin-top:10px">Ready to build your marketplace package</h2>
    <p>We’ll populate each selected workbook using its template, then package the generated workbooks and linked source images into one downloadable ZIP.</p>
    <div class="stats-grid" style="grid-template-columns:repeat(3,minmax(0,1fr));margin:16px 0 20px">
      <div class="stat-card"><div class="stat-top">Source products</div><strong class="stat-value">${state.sourceRows.length.toLocaleString("en-IN")}</strong></div>
      <div class="stat-card"><div class="stat-top">Output templates</div><strong class="stat-value">${selected.length}</strong></div>
      <div class="stat-card"><div class="stat-top">Field matches</div><strong class="stat-value">${totalMapped.toLocaleString("en-IN")}<small class="stat-note">/ ${totalFields.toLocaleString("en-IN")}</small></strong></div>
    </div>
    <div class="panel panel-pad" style="box-shadow:none;margin-bottom:15px">
      <div class="section-head"><div><h3 class="section-title">Your output files</h3><p class="section-caption">The original marketplace workbook structure is used as the output base.</p></div></div>
      ${mappingStats.map(x => `<div class="file-summary">${marketLogo(x.t.marketplace_key)}<div class="file-details"><b>${esc(x.t.marketplace_label)} · ${esc(x.t.template_name)}</b><small>${x.count} of ${x.total} columns have a source mapping</small></div><span class="pill ${x.count ? "pill-ready" : "pill-review"}">${x.count ? Math.round(x.count/Math.max(x.total,1)*100) + "% mapped" : "Map fields"}</span></div>`).join("")}
    </div>
    <div class="panel panel-pad" style="box-shadow:none">
      <label style="display:flex;gap:10px;align-items:flex-start;cursor:pointer">
        <input id="include-images" type="checkbox" ${state.includeImages ? "checked" : ""} style="margin-top:2px;accent-color:#76a85b">
        <span><b style="font-size:10px;color:#405046">Collect and organize product images</b><br><small style="font-size:9px;color:#909c92;line-height:1.6">Fetch up to 500 public HTTPS images and place them in SKU-specific folders inside the export ZIP. Images that fail to download will be listed in the run summary.</small></span>
      </label>
      <div class="field" style="margin-top:14px;max-width:300px"><label>Image download limit</label><select id="image-limit"><option value="100">100 images</option><option value="250" selected>250 images</option><option value="500">500 images</option></select></div>
    </div>
    <div id="export-progress" style="display:none;margin-top:17px">
      <div class="section-head"><div><h3 id="progress-title" class="section-title">Preparing export…</h3><p id="progress-note" class="section-caption">Setting up the batch</p></div><b id="progress-pct" style="font-size:11px;color:#5c8551">0%</b></div>
      <div class="progress-bar"><span id="progress-fill" style="width:0%"></span></div>
    </div>
    <div id="export-result"></div>
    <div class="wizard-footer"><button class="btn btn-secondary" data-action="wizard-back" ${state.exporting ? "disabled" : ""}>← Back to mapping</button><button class="btn btn-primary" id="build-export" data-action="build-export" ${state.exporting ? "disabled" : ""}>Generate marketplace package <span>→</span></button></div>
  `;
}

function detectHeaderRow(grid) {
  const hints = ["sku","product","style","item","title","category","name","price","inventory"];
  let best = 0, score = -1;
  for (let i = 0; i < Math.min(grid.length, 18); i++) {
    const cells = (grid[i] || []).map(v => String(v ?? "").trim()).filter(Boolean);
    const text = cells.join(" ").toLowerCase();
    const candidate = cells.length + hints.reduce((n,h) => n + (text.includes(h) ? 2 : 0), 0);
    if (candidate > score) { score = candidate; best = i; }
  }
  return best;
}
function detectColumns(headers) {
  const sku = headers.findIndex(h => /(^|\b)(sku|style\s*id|product\s*id|item\s*code|product\s*code)(\b|$)/i.test(h));
  const images = headers.map((h,i) => /image|photo|picture|img|main\s*image/i.test(h) ? i : -1).filter(i => i >= 0);
  return { sku: sku >= 0 ? sku : 0, images };
}
async function parseSourceFile(file) {
  if (!window.XLSX) throw new Error("Spreadsheet reader did not load. Refresh the page and try again.");
  if (file.size > 25 * 1024 * 1024) throw new Error("This prototype accepts source files up to 25 MB. Split larger files into batches for now.");
  const name = file.name.toLowerCase();
  let wb;
  if (name.endsWith(".csv")) wb = XLSX.read(await file.text(), { type: "string", raw: false });
  else wb = XLSX.read(await file.arrayBuffer(), { type: "array", cellStyles: true, bookVBA: true });
  const sheetNames = wb.SheetNames || [];
  if (!sheetNames.length) throw new Error("No worksheets were found in this file.");
  const sheetName = sheetNames[0];
  const grid = XLSX.utils.sheet_to_json(wb.Sheets[sheetName], { header: 1, defval: "", raw: false, blankrows: false });
  if (!grid.length) throw new Error("The selected worksheet is empty.");
  const headerIndex = detectHeaderRow(grid);
  const headers = (grid[headerIndex] || []).map((v,i) => String(v ?? "").trim() || "Column " + (i + 1));
  const rows = grid.slice(headerIndex + 1).filter(row => row.some(v => String(v ?? "").trim() !== ""));
  const cols = detectColumns(headers);
  state.sourceFile = file;
  state.sourceWorkbook = wb;
  state.sourceSheet = sheetName;
  state.sourceGrid = grid;
  state.sourceHeaders = headers;
  state.sourceRows = rows;
  state.headerIndex = headerIndex;
  state.sheetNames = sheetNames;
  state.skuColumn = cols.sku;
  state.imageColumns = cols.images;
  state.currentStep = 1;
  renderWizard();
}
function normalise(s) {
  return String(s || "").toLowerCase().replace(/&/g, "and").replace(/[^a-z0-9]/g, "");
}
const ALIASES = [
  ["sku","skuid","stylesku","seller sku","item sku","product code","style code","item code"],
  ["brand","brand name","manufacturer","label"],
  ["item name","product title","product name","listing title","title","style name"],
  ["product description","description","long description","details"],
  ["category","product type","product category","subcategory","class"],
  ["gender","target gender","department","for whom"],
  ["size","size name","size value","size map"],
  ["color","colour","color name","colour name","primary color"],
  ["price","mrp","selling price","list price","standard price"],
  ["inventory","quantity","stock","available quantity","fulfillment quantity"],
  ["material","fabric","fabric type","composition"],
  ["pattern","print","design"],
  ["image","image url","image link","main image url","primary image","photo url"]
];
function aliasMatch(a,b) {
  const na = normalise(a), nb = normalise(b);
  if (!na || !nb) return false;
  if (na === nb) return true;
  for (const group of ALIASES) {
    const items = group.map(normalise);
    if (items.includes(na) && items.includes(nb)) return true;
  }
  return false;
}
function guessSourceIndex(target, sourceHeaders) {
  const exact = sourceHeaders.findIndex(h => normalise(h) === normalise(target));
  if (exact >= 0) return exact;
  return sourceHeaders.findIndex(h => aliasMatch(h, target));
}
async function loadTemplateForMapping(template) {
  if (state.templateCache[template.id]) return state.templateCache[template.id];
  const reqHeaders = {};
  const token = getStoredToken();
  if (token) reqHeaders["Authorization"] = "Bearer " + token;
  if (state.workspace?.id) reqHeaders["X-Workspace-Id"] = state.workspace.id;
  const response = await fetch(API + "/templates/" + template.id, {
    credentials: "same-origin",
    headers: reqHeaders
  });
  if (!response.ok) {
    let msg = "Could not read template workbook.";
    try { const errBody = await response.json(); msg = errBody.detail || errBody.error || msg; } catch (_) {}
    throw new Error(msg);
  }
  const bytes = await response.arrayBuffer();
  const name = String(template.file_name || "").toLowerCase();
  let wb;
  if (name.endsWith(".csv")) wb = XLSX.read(new TextDecoder().decode(bytes), { type: "string" });
  else wb = XLSX.read(bytes, { type: "array", cellStyles: true, bookVBA: true });
  const sheetName = template.sheet_name && wb.SheetNames.includes(template.sheet_name) ? template.sheet_name : wb.SheetNames[0];
  const ws = wb.Sheets[sheetName];
  const grid = XLSX.utils.sheet_to_json(ws, { header: 1, defval: "", raw: false, blankrows: false });
  const rawHeaders = grid[Math.max(0, Number(template.header_row || 1) - 1)] || [];
  const headers = rawHeaders.map((v,i) => String(v ?? "").trim() || "Column " + (i + 1));
  const mappings = {};
  const saved = template.config?.mapping_rules || {};
  headers.forEach(h => {
    if (saved[h] !== undefined) {
      const idx = state.sourceHeaders.findIndex(s => s === saved[h]);
      if (idx >= 0) mappings[h] = idx;
    } else {
      const idx = guessSourceIndex(h, state.sourceHeaders);
      if (idx >= 0) mappings[h] = idx;
    }
  });
  state.mappings[template.id] = { ...(state.mappings[template.id] || {}), ...mappings };
  const cache = { workbook: wb, sheetName, grid, headers, worksheet: ws };
  state.templateCache[template.id] = cache;
  return cache;
}
async function prepareMappingStep() {
  const selected = state.selectedTemplateIds.map(id => state.templates.find(t => t.id === id)).filter(Boolean);
  state.mappingMarketIdx = 0;
  for (const t of selected) {
    await loadTemplateForMapping(t);
  }
  renderWizard();
}
function wireMappingControls() {
  const filter = $("#mapping-filter");
  if (filter) filter.addEventListener("input", () => {
    state.mappingFilter = filter.value;
    const cursor = filter.selectionStart;
    renderWizard();
    const next = $("#mapping-filter");
    if (next) { next.focus(); next.setSelectionRange(cursor, cursor); }
  });
  $$("[data-target-field]").forEach(select => {
    select.addEventListener("change", () => {
      const selected = state.selectedTemplateIds[state.mappingMarketIdx];
      state.mappings[selected] ||= {};
      if (select.value === "") delete state.mappings[selected][select.dataset.targetField];
      else state.mappings[selected][select.dataset.targetField] = Number(select.value);
      const row = select.closest(".mapping-row");
      const status = $(".mapping-status", row);
      status.textContent = select.value === "" ? "Unmapped" : "✓ Matched";
      status.classList.toggle("ok", select.value !== "");
      updateMappingCount();
    });
  });
  const sku = $("#sku-column");
  if (sku) sku.addEventListener("change", () => { state.skuColumn = sku.value === "" ? -1 : Number(sku.value); });
  const images = $("#image-columns");
  if (images) images.addEventListener("change", () => { state.imageColumns = [...images.selectedOptions].map(o => Number(o.value)); });
}
async function persistTemplateMapping(template) {
  const mapping = state.mappings[template.id] || {};
  const mappingRules = {};
  Object.entries(mapping).forEach(([target, sourceIndex]) => {
    const sourceName = state.sourceHeaders[Number(sourceIndex)];
    if (sourceName) mappingRules[target] = sourceName;
  });
  const config = { ...(template.config || {}), mapping_rules: mappingRules };
  const result = await api("/templates/" + template.id, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      template_name: template.template_name,
      category: template.category,
      header_row: template.header_row,
      data_start_row: template.data_start_row,
      sheet_name: template.sheet_name || "",
      config
    })
  });
  const index = state.templates.findIndex(t => t.id === template.id);
  if (index >= 0) state.templates[index] = result.template;
}
function updateMappingCount() {
  const selected = state.selectedTemplateIds[state.mappingMarketIdx];
  const cache = state.templateCache[selected];
  if (!cache) return;
  const mapping = state.mappings[selected] || {};
  const count = cache.headers.filter(h => mapping[h] !== undefined && mapping[h] !== "").length;
  const el = $(".mapping-summary");
  if (el) el.innerHTML = `<b>${count} / ${cache.headers.length} mapped</b><span>· ${cache.headers.length - count} need mapping</span>`;
}
function selectedTemplates() {
  return state.selectedTemplateIds.map(id => state.templates.find(t => t.id === id)).filter(Boolean);
}
function getUrls(value) {
  const text = String(value ?? "");
  const matches = text.match(/https?:\/\/[^\s,;|<>"]+/gi) || [];
  return matches.map(u => u.replace(/[)\]}.,]+$/, "")).filter(Boolean);
}
function rowSku(row, index) {
  const value = state.skuColumn >= 0 ? row[state.skuColumn] : "";
  return String(value || "product-" + (index + 1)).trim().replace(/[^a-zA-Z0-9._-]/g, "_").slice(0,70);
}
function imageUrlsForRow(row) {
  return state.imageColumns.flatMap(i => getUrls(row[i]));
}
function updateProgress(percent, title, note) {
  const box = $("#export-progress");
  if (!box) return;
  box.style.display = "block";
  $("#progress-title").textContent = title;
  $("#progress-note").textContent = note;
  $("#progress-pct").textContent = Math.round(percent) + "%";
  $("#progress-fill").style.width = Math.max(0, Math.min(100, percent)) + "%";
}
function downloadBlob(blob, name) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}
async function uploadRunRecord() {
  const form = new FormData();
  form.append("source_file", state.sourceFile);
  form.append("source_headers", JSON.stringify(state.sourceHeaders));
  form.append("marketplace_keys", JSON.stringify([...new Set(selectedTemplates().map(t => t.marketplace_key))]));
  form.append("source_rows", String(state.sourceRows.length));
  form.append("source_sheet", state.sourceSheet);
  const result = await api("/runs", { method: "POST", body: form });
  return result.run;
}
function buildTargetWorkbook(template, cache) {
  const wb = cache.workbook;
  const ws = cache.worksheet;
  const mapping = state.mappings[template.id] || {};
  const headerRow = Math.max(1, Number(template.header_row || 1));
  const startRow = Math.max(headerRow + 1, Number(template.data_start_row || headerRow + 1));
  const maxCol = Math.max(cache.grid[headerRow - 1]?.length || 0, cache.headers.length);
  const values = state.sourceRows.map(sourceRow => {
    const out = new Array(maxCol).fill("");
    cache.headers.forEach((field, idx) => {
      const sourceIndex = mapping[field];
      if (sourceIndex !== undefined && sourceIndex !== null && sourceIndex !== "") out[idx] = sourceRow[Number(sourceIndex)] ?? "";
    });
    return out;
  });
  const origin = { r: startRow - 1, c: 0 };
  XLSX.utils.sheet_add_aoa(ws, values, { origin });
  // Copy the template's first data-row styles to subsequent generated rows when present.
  const styleRow = startRow - 1;
  if (values.length > 1) {
    for (let r = styleRow + 1; r < styleRow + values.length; r++) {
      for (let c = 0; c < maxCol; c++) {
        const refCell = XLSX.utils.encode_cell({ r: styleRow, c });
        const newCell = XLSX.utils.encode_cell({ r, c });
        if (ws[refCell]?.s && ws[newCell]) ws[newCell].s = ws[refCell].s;
      }
    }
  }
  const ref = XLSX.utils.encode_range({
    s: { r: 0, c: 0 },
    e: { r: Math.max(startRow + values.length - 2, headerRow - 1), c: Math.max(0, maxCol - 1) }
  });
  ws["!ref"] = ref;
  return wb;
}
function extFromType(type, url) {
  const path = (() => { try { return new URL(url).pathname; } catch (_) { return ""; } })();
  const ext = (path.match(/\.([a-z0-9]{2,5})$/i) || [])[1]?.toLowerCase();
  if (["jpg","jpeg","png","webp","gif"].includes(ext)) return ext === "jpeg" ? "jpg" : ext;
  return ({ "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif" }[type] || "jpg");
}
async function fetchImage(url) {
  const headers = {};
  const token = getStoredToken();
  if (token) headers["Authorization"] = "Bearer " + token;
  if (state.workspace?.id) headers["X-Workspace-Id"] = state.workspace.id;
  const response = await fetch(API + "/image-proxy?url=" + encodeURIComponent(url), {
    credentials: "same-origin",
    headers
  });
  if (!response.ok) {
    let message = "Image download failed";
    try { const errBody = await response.json(); message = errBody.detail || errBody.error || message; } catch (_) {}
    throw new Error(message);
  }
  return { blob: await response.blob(), type: response.headers.get("content-type") || "image/jpeg" };
}
async function addImageAssets(zip, limit, progress) {
  const unique = [];
  const seen = new Set();
  state.sourceRows.forEach((row, idx) => {
    const sku = rowSku(row, idx);
    imageUrlsForRow(row).forEach(url => {
      const identity = sku + "::" + url;
      if (!seen.has(identity)) { seen.add(identity); unique.push({ url, sku, rowIndex: idx }); }
    });
  });
  const selected = unique.slice(0, limit);
  let success = 0, failed = 0, completed = 0;
  const failures = [];
  let cursor = 0;
  async function worker() {
    while (cursor < selected.length) {
      const i = cursor++;
      const item = selected[i];
      try {
        const result = await fetchImage(item.url);
        const ext = extFromType(result.type, item.url);
        const folder = "images/" + item.sku + "/";
        const countForSku = (zip.__skuCounts[item.sku] || 0) + 1;
        zip.__skuCounts[item.sku] = countForSku;
        const filename = item.sku + "_" + String(countForSku).padStart(2,"0") + "." + ext;
        zip.file(folder + filename, result.blob);
        success++;
      } catch (error) {
        failed++;
        failures.push({ sku: item.sku, url: item.url, error: error.message });
      }
      completed++;
      if (progress) progress(completed, selected.length, success, failed);
    }
  }
  await Promise.all(Array.from({length: Math.min(4, selected.length)}, () => worker()));
  return { total: selected.length, success, failed, skipped: Math.max(0, unique.length - selected.length), failures };
}
function buildReadme(run, selected, imageResult) {
  const lines = [
    "MERCHLAYER CATALOG EXPORT",
    "=========================",
    "Source: " + state.sourceFile.name,
    "Source rows: " + state.sourceRows.length,
    "Run ID: " + (run?.id || "local"),
    "",
    "MARKETPLACE OUTPUTS",
    ...selected.map(t => "- " + t.marketplace_label + " / " + t.category + " — " + t.template_name),
    "",
    "IMAGE ASSETS",
    "Downloaded: " + (imageResult?.success || 0),
    "Failed: " + (imageResult?.failed || 0),
    "Skipped due to selected limit: " + (imageResult?.skipped || 0),
    "",
    "Folder structure: images/{SKU}/{SKU}_01.jpg",
    "Review output files before uploading them to the marketplace.",
    "Catazo prototype: field values are mapped from the supplied source workbook; unmapped cells remain blank."
  ];
  return lines.join("\n");
}
async function runExport() {
  if (state.exporting) return;
  const selected = selectedTemplates();
  if (!state.sourceFile || !state.sourceRows.length || !selected.length) return toast("Upload a source file and select at least one output template.", true);
  state.exporting = true;
  $("#build-export").disabled = true;
  $("#export-result").innerHTML = "";
  try {
    updateProgress(3, "Creating your run", "Saving the source file and conversion settings.");
    const run = await uploadRunRecord();
    state.createdRun = run;
    const zip = new JSZip();
    zip.__skuCounts = {};
    const manifest = [];
    for (let i = 0; i < selected.length; i++) {
      const template = selected[i];
      const cache = state.templateCache[template.id] || await loadTemplateForMapping(template);
      await persistTemplateMapping(template);
      updateProgress(8 + (i / selected.length) * 42, "Building " + template.marketplace_label + " workbook", "Applying " + Object.keys(state.mappings[template.id] || {}).length + " field mappings to " + state.sourceRows.length + " products.");
      const workbook = buildTargetWorkbook(template, cache);
      const extension = String(template.file_name || "").toLowerCase().endsWith(".xlsm") ? "xlsm" : "xlsx";
      const bookType = extension === "xlsm" ? "xlsm" : "xlsx";
      const output = XLSX.write(workbook, { bookType, type: "array", cellStyles: true, bookVBA: true });
      const folder = "marketplaces/" + template.marketplace_label.replace(/[^a-z0-9_-]/gi,"_") + "/";
      const filename = template.marketplace_key + "_" + String(template.category || "catalog").replace(/[^a-z0-9_-]/gi,"_").toLowerCase() + "_catalog." + extension;
      zip.file(folder + filename, output);
      manifest.push({ marketplace: template.marketplace_label, template_id: template.id, file: folder + filename, products: state.sourceRows.length, mapped_fields: Object.keys(state.mappings[template.id] || {}).length });
    }

    let imageResult = { total: 0, success: 0, failed: 0, skipped: 0, failures: [] };
    if ($("#include-images")?.checked && state.imageColumns.length) {
      const limit = Number($("#image-limit")?.value || 250);
      updateProgress(55, "Collecting product images", "Fetching public image URLs and organizing them by SKU.");
      imageResult = await addImageAssets(zip, limit, (done,total,ok,fail) => {
        updateProgress(55 + 35 * (done / Math.max(total,1)), "Collecting product images", done + " of " + total + " images checked · " + ok + " saved · " + fail + " failed.");
      });
    }

    zip.file("README.txt", buildReadme(run, selected, imageResult));
    if (imageResult.failures.length) zip.file("image-download-errors.csv", "SKU,URL,Error\n" + imageResult.failures.map(x => [x.sku,x.url,x.error].map(v => '"' + String(v).replace(/"/g,'""') + '"').join(",")).join("\n"));

    updateProgress(93, "Packing your export", "Building one ZIP with marketplace files and image folders.");
    const blob = await zip.generateAsync({ type: "blob", compression: "DEFLATE", compressionOptions: { level: 5 } });
    const fileName = "Catazo_Catalog_" + new Date().toISOString().slice(0,10).replace(/-/g,"") + ".zip";
    state.exportBlob = blob;
    state.exportName = fileName;
    await api("/runs/" + run.id, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        status: "completed",
        ready_count: state.sourceRows.length,
        review_count: 0,
        error_count: imageResult.failed,
        output_manifest: [...manifest, { type: "images", ...imageResult }]
      })
    });
    await refreshData();
    let archivedReport = null;
    let archiveError = "";
    try {
      updateProgress(97, "Saving your report", "Adding this ZIP package to the workspace report archive.");
      const reportForm = new FormData();
      reportForm.append("catalog_run_id", run.id);
      reportForm.append("file", blob, fileName);
      const archived = await api("/reports", { method:"POST", body:reportForm });
      archivedReport = archived.report || null;
    } catch (saveError) {
      archiveError = saveError.message || "The report could not be saved to the archive.";
      console.warn("Report archive save failed:", saveError);
    }
    updateProgress(100, "Your export is ready", "All configured marketplace workbooks have been generated.");
    const archiveStatus = archivedReport
      ? '<div class="alert alert-info" style="margin-top:10px">Saved to Report downloads · available until ' + fmtDate(archivedReport.expires_at) + '.</div>'
      : '<div class="alert alert-info" style="margin-top:10px">The ZIP is ready in this browser, but it could not be added to Report downloads. Download it now to keep a copy. ' + esc(archiveError) + '</div>';
    $("#export-result").innerHTML = `<div class="file-summary" style="margin-top:15px"><div class="file-symbol">✓</div><div class="file-details"><b>Marketplace package generated</b><small>${state.sourceRows.length} product rows · ${manifest.length} workbooks · ${imageResult.success} images saved · ${imageResult.failed} image errors</small></div><button class="btn btn-primary" id="download-export">Download ZIP ↓</button></div>` + archiveStatus + '<div class="alert alert-info" style="margin-top:10px">Review the generated workbooks before marketplace upload. Marketplace publishing is not enabled in this release.</div>';
    $("#download-export").addEventListener("click", async () => {
      const button = $("#download-export");
      if (button) button.disabled = true;
      try {
        if (archivedReport?.id && window.CatazoBilling?.downloadReport) {
          await window.CatazoBilling.downloadReport(archivedReport.id);
        } else {
          downloadBlob(state.exportBlob, state.exportName);
        }
      } catch (downloadError) {
        toast(downloadError.message || "The ZIP could not be downloaded.", true);
      } finally {
        if (button) button.disabled = false;
      }
    });
    toast(archivedReport ? "Marketplace export generated and saved to Report downloads." : "Marketplace export generated. Download it now to keep a copy.");
  } catch (error) {
    console.error(error);
    toast(error.message || "Export failed.", true);
    $("#export-result").innerHTML = `<div class="alert" style="margin-top:15px;color:#994b43;background:#fff0ee">${esc(error.message || "Export failed.")}</div>`;
  } finally {
    state.exporting = false;
    if ($("#build-export")) $("#build-export").disabled = false;
  }
}

function openTemplateModal(marketKey = "", marketLabel = "") {
  const root = $("#modal-root");
  root.innerHTML = `
    <div class="modal-backdrop" data-action="close-modal"><div class="modal" role="dialog" aria-modal="true" aria-labelledby="template-modal-title">
      <div class="modal-head"><div><h2 id="template-modal-title">Add marketplace template</h2><p>Upload the latest official blank marketplace workbook.</p></div><button class="modal-close" data-action="close-modal">×</button></div>
      <form id="template-form">
        <div class="form-row">
          <div class="field"><label>Marketplace</label><select name="marketplace_key" id="template-market" required><option value="">Choose marketplace</option>${MARKETS.filter(m => hasMarketAccess(m.key)).map(m => `<option value="${m.key}" ${m.key === marketKey ? "selected" : ""}>${m.label}</option>`).join("")}</select></div>
          <div class="field"><label>Product category</label><input name="category" placeholder="e.g. Dresses, Tops, Footwear" required></div>
        </div>
        <div class="field"><label>Template name</label><input name="template_name" placeholder="e.g. Myntra Women Western Wear" required></div>
        <div class="field" style="margin-top:13px"><label>Official template file</label><input type="file" name="file" accept=".xlsx,.xlsm,.csv" required><span class="field-hint">The current build accepts XLSX, XLSM and CSV templates up to 20 MB.</span></div>
        <div class="modal-footer"><button type="button" class="btn btn-secondary" data-action="close-modal">Cancel</button><button class="btn btn-primary" type="submit" id="save-template">Save template →</button></div>
      </form>
    </div></div>`;
  $("#template-form").addEventListener("submit", saveTemplateForm);
}
async function saveTemplateForm(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const submit = $("#save-template");
  const file = form.querySelector('input[name="file"]').files[0];
  if (!file) return toast("Choose the official marketplace template file.", true);
  const fd = new FormData(form);
  fd.set("file", file);
  submit.disabled = true;
  submit.textContent = "Saving template…";
  try {
    const result = await api("/templates", { method: "POST", body: fd });
    state.templates.unshift(result.template);
    $("#modal-root").innerHTML = "";
    toast("Marketplace template saved to your library.");
    if (state.view === "templates") renderTemplates();
    else if (state.view === "new-run") renderWizard();
    else renderOverview();
  } catch (error) {
    toast(error.message, true);
    submit.disabled = false;
    submit.textContent = "Save template →";
  }
}
async function editTemplate(id) {
  const template = state.templates.find(t => t.id === id);
  if (!template) return;
  const root = $("#modal-root");
  root.innerHTML = `
    <div class="modal-backdrop" data-action="close-modal"><div class="modal" role="dialog" aria-modal="true">
      <div class="modal-head"><div><h2>Edit template settings</h2><p>${esc(template.marketplace_label)} · ${esc(template.file_name)}</p></div><button class="modal-close" data-action="close-modal">×</button></div>
      <form id="edit-template-form">
        <div class="field"><label>Template name</label><input name="template_name" value="${esc(template.template_name)}" required></div>
        <div class="form-row">
          <div class="field"><label>Category</label><input name="category" value="${esc(template.category)}" required></div>
          <div class="field"><label>Worksheet name</label><input name="sheet_name" value="${esc(template.sheet_name || "")}" placeholder="First worksheet if blank"></div>
        </div>
        <div class="form-row">
          <div class="field"><label>Header row number</label><input type="number" name="header_row" min="1" max="100" value="${template.header_row}" required></div>
          <div class="field"><label>First data row</label><input type="number" name="data_start_row" min="2" max="200" value="${template.data_start_row}" required></div>
        </div>
        <div class="modal-footer"><button type="button" class="btn btn-secondary" data-action="close-modal">Cancel</button><button type="submit" class="btn btn-primary" id="update-template">Save settings</button></div>
      </form>
    </div></div>`;
  $("#edit-template-form").addEventListener("submit", async event => {
    event.preventDefault();
    const fd = new FormData(event.currentTarget);
    const body = Object.fromEntries(fd.entries());
    body.config = template.config || {};
    try {
      const result = await api("/templates/" + id, { method:"PUT", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body) });
      const index = state.templates.findIndex(t => t.id === id);
      if (index >= 0) state.templates[index] = result.template;
      delete state.templateCache[id];
      $("#modal-root").innerHTML = "";
      renderTemplates();
      toast("Template settings updated.");
    } catch (error) { toast(error.message, true); }
  });
}
async function deleteTemplate(id) {
  const template = state.templates.find(t => t.id === id);
  if (!template || !confirm("Remove " + template.template_name + " from the template library?")) return;
  try {
    await api("/templates/" + id, { method:"DELETE" });
    state.templates = state.templates.filter(t => t.id !== id);
    state.selectedTemplateIds = state.selectedTemplateIds.filter(x => x !== id);
    delete state.templateCache[id];
    renderTemplates();
    toast("Template removed from the library.");
  } catch (error) { toast(error.message, true); }
}
async function removeSource() {
  state.sourceFile = null;
  state.sourceWorkbook = null;
  state.sourceRows = [];
  state.sourceHeaders = [];
  state.sourceGrid = [];
  state.sheetNames = [];
  state.selectedTemplateIds = [];
  state.templateCache = {};
  state.mappings = {};
  state.currentStep = 1;
  renderWizard();
}
async function handleAction(action, el) {
  if (action === "start-run") {
    state.currentStep = 1;
    state.sourceFile = null; state.sourceRows = []; state.sourceHeaders = []; state.sourceWorkbook = null;
    state.selectedTemplateIds = []; state.templateCache = {}; state.mappings = {}; state.createdRun = null; state.exportBlob = null;
    setView("new-run");
  }
  if (action === "open-templates") setView("templates");
  if (action === "open-history") setView("history");
  if (action === "apply-template-filters") {
    const from = String(state.templateAddedFromDraft || "");
    const to = String(state.templateAddedToDraft || "");
    if (from && to && from > to) return toast("Choose a valid Added on date range. The start date must be on or before the end date.", true);
    state.templateAppliedFilters = {
      search: String(state.templateSearchDraft || "").trim(),
      marketplace: state.templateMarketplaceDraft || "",
      category: state.templateCategoryDraft || "",
      from,
      to
    };
    renderTemplates();
    return;
  }
  if (action === "invite-teammate") openTeamModal();
  if (action === "edit-member") openTeamModal(el.dataset.id);
  if (action === "reinvite-member") { const existing = state.team.find(m => m.id === el.dataset.id); if (existing) openTeamModal("", existing); }
  if (action === "deactivate-member") deactivateTeammate(el.dataset.id);
  if (action === "copy-invite") {
    const field = $("#invite-link");
    if (field) { field.select(); try { await navigator.clipboard.writeText(field.value); toast("Sign-in link copied."); } catch (_) { document.execCommand("copy"); toast("Sign-in link copied."); } }
  }
  if (action === "add-template") openTemplateModal(el.dataset.market || "", el.dataset.label || "");
  if (action === "close-modal") { if (el.classList.contains("modal-backdrop") || el.classList.contains("modal-close") || el.closest(".modal-close")) $("#modal-root").innerHTML = ""; }
  if (action === "edit-template") editTemplate(el.dataset.id);
  if (action === "delete-template") deleteTemplate(el.dataset.id);
  if (action === "remove-source") removeSource();
  if (action === "next-source") { if (!state.sourceFile) return; state.currentStep = 2; renderWizard(); }
  if (action === "wizard-back") { state.currentStep = Math.max(1, state.currentStep - 1); renderWizard(); }
  if (action === "select-market") {
    const key = el.dataset.market;
    const items = templatesFor(key);
    if (!items.length) { toast("Add an official " + marketInfo(key).label + " template under Manage marketplaces first."); return; }
    const currentIds = items.filter(t => state.selectedTemplateIds.includes(t.id)).map(t => t.id);
    if (currentIds.length) state.selectedTemplateIds = state.selectedTemplateIds.filter(id => !items.some(t => t.id === id));
    else state.selectedTemplateIds.push(items[0].id);
    renderWizard();
  }
  if (action === "remove-target") { state.selectedTemplateIds = state.selectedTemplateIds.filter(id => id !== el.dataset.id); renderWizard(); }
  if (action === "next-destinations") {
    if (!state.selectedTemplateIds.length) return toast("Select at least one marketplace template.", true);
    state.currentStep = 3;
    renderWizard();
    try { await prepareMappingStep(); } catch (error) { toast(error.message, true); }
  }
  if (action === "mapping-tab") { state.mappingMarketIdx = Number(el.dataset.index); state.mappingFilter = ""; renderWizard(); }
  if (action === "next-mapping") {
    const sku = $("#sku-column"); if (sku) state.skuColumn = sku.value === "" ? -1 : Number(sku.value);
    const images = $("#image-columns"); if (images) state.imageColumns = [...images.selectedOptions].map(o => Number(o.value));
    state.currentStep = 4; renderWizard();
  }
  if (action === "build-export") runExport();
  if (action === "open-team") setView("team");
  if (action === "open-activity") setView("activity");
}

document.addEventListener("click", event => {
  const nav = event.target.closest(".nav-item[data-view]");
  if (nav) {
    if (nav.dataset.view === "new-run" && state.view !== "new-run") state.currentStep = 1;
    setView(nav.dataset.view);
    return;
  }
  const target = event.target.closest("[data-action]");
  if (!target) return;
  const action = target.dataset.action;
  if (action === "close-modal") {
    if (target.classList.contains("modal-backdrop") && event.target !== target) return;
    $("#modal-root").innerHTML = "";
    return;
  }
  handleAction(action, target);
});
document.addEventListener("input", event => {
  if (event.target.id === "template-search") state.templateSearchDraft = event.target.value;
  if (event.target.id === "platform-admin-search") applyPlatformAdminSearch(event.target.value);
});
document.addEventListener("change", async event => {
  if (event.target.id === "template-market-filter") state.templateMarketplaceDraft = event.target.value;
  if (event.target.id === "template-category-filter") state.templateCategoryDraft = event.target.value;
  if (event.target.id === "template-added-from") state.templateAddedFromDraft = event.target.value;
  if (event.target.id === "template-added-to") state.templateAddedToDraft = event.target.value;
  if (event.target.id === "source-header-row" && state.sourceGrid.length) {
    const nextIndex = Math.max(0, Math.min(99, Number(event.target.value || 1) - 1));
    state.headerIndex = nextIndex;
    state.sourceHeaders = (state.sourceGrid[nextIndex] || []).map((v,i) => String(v ?? "").trim() || "Column " + (i+1));
    state.sourceRows = state.sourceGrid.slice(nextIndex + 1).filter(row => row.some(v => String(v ?? "").trim() !== ""));
    const cols = detectColumns(state.sourceHeaders);
    state.skuColumn = cols.sku; state.imageColumns = cols.images;
    renderWizard();
  }
  if (event.target.id === "source-file-input") {
    const file = event.target.files?.[0];
    if (!file) return;
    try { await parseSourceFile(file); toast("Source catalog loaded and inspected."); }
    catch (error) { toast(error.message, true); }
  }
  if (event.target.id === "source-sheet" && state.sourceWorkbook) {
    const name = event.target.value;
    const ws = state.sourceWorkbook.Sheets[name];
    const grid = XLSX.utils.sheet_to_json(ws, {header:1, defval:"", raw:false, blankrows:false});
    state.sourceSheet = name;
    state.sourceGrid = grid;
    state.headerIndex = detectHeaderRow(grid);
    state.sourceHeaders = (grid[state.headerIndex] || []).map((v,i) => String(v ?? "").trim() || "Column " + (i+1));
    state.sourceRows = grid.slice(state.headerIndex+1).filter(row => row.some(v => String(v ?? "").trim() !== ""));
    const cols = detectColumns(state.sourceHeaders);
    state.skuColumn = cols.sku; state.imageColumns = cols.images;
    renderWizard();
  }
});
document.addEventListener("dragover", event => {
  const zone = event.target.closest("#source-drop");
  if (zone) { event.preventDefault(); zone.classList.add("dragover"); }
});
document.addEventListener("dragleave", event => {
  const zone = event.target.closest("#source-drop");
  if (zone) zone.classList.remove("dragover");
});
document.addEventListener("drop", async event => {
  const zone = event.target.closest("#source-drop");
  if (!zone) return;
  event.preventDefault(); zone.classList.remove("dragover");
  const file = event.dataTransfer?.files?.[0];
  if (file) {
    try { await parseSourceFile(file); toast("Source catalog loaded and inspected."); }
    catch (error) { toast(error.message, true); }
  }
});

function applyPlatformAdminSearch(value = "") {
  const term = String(value || "").trim().toLowerCase();
  const wraps = $$("#platform-admin-content .platform-admin-table-wrap");
  wraps.forEach(wrap => {
    const rows = $$("tr[data-admin-search]", wrap);
    let visible = 0;
    rows.forEach(row => {
      const show = !term || String(row.dataset.adminSearch || "").includes(term);
      row.hidden = !show;
      if (show) visible++;
    });
    const empty = $(".platform-admin-filter-empty", wrap);
    if (empty) empty.hidden = visible > 0;
  });
}

async function renderPlatformAdmin() {
  $("#view").innerHTML = `
    ${setPageHeading("PLATFORM ADMINISTRATION", "Platform Admin", "A platform-wide view of Catazo customer accounts, workspaces and product activity.")}
    <div id="platform-admin-content"><div class="loading-state"><span class="spinner"></span>Loading platform data…</div></div>
  `;

  try {
    const data = await api("/platform/admin/overview");
    if (state.view !== "platform-admin") return;
    state.platformAdminData = data;
    const summary = data.summary || {};
    const number = value => Number(value || 0).toLocaleString("en-IN");
    const workspaces = Array.isArray(data.workspaces) ? data.workspaces : [];
    const users = Array.isArray(data.users) ? data.users : [];

    const workspaceRows = workspaces.length ? workspaces.map(item => {
      const search = [item.name, item.owner_email, item.id, item.plan_name].join(" ").toLowerCase();
      return `<tr data-admin-search="${esc(search)}">
        <td><span class="platform-table-primary">${esc(item.name || "Unnamed workspace")}</span><small class="platform-table-muted">${esc(item.id)}</small></td>
        <td>${esc(item.owner_email || "—")}</td>
        <td>${esc(item.plan_name || "No plan")}</td>
        <td><b>${number(item.active_members)}</b><small class="platform-table-muted">${number(item.pending_invitations)} pending invite(s)</small></td>
        <td>${number(item.catalog_runs)}</td>
        <td>${fmtDate(item.created_at)}</td>
      </tr>`;
    }).join("") : '<tr><td colspan="6" class="platform-table-empty">No customer workspaces yet.</td></tr>';

    const userRows = users.length ? users.map(item => {
      const search = [item.full_name, item.email, item.workspace_names, item.primary_workspace_name, item.plan_name].join(" ").toLowerCase();
      const verified = !!item.email_verified_at;
      const accountStatus = item.account_status || "active";
      const paused = accountStatus !== "active";
      const action = paused ? "resume" : "pause";
      const actionLabel = paused ? "Resume account" : "Pause account";
      const actionTitle = paused ? "Restore this customer's Catazo access" : "Temporarily stop this customer's Catazo access";
      return `<tr data-admin-search="${esc(search)}">
        <td><span class="platform-table-primary">${esc(item.full_name || item.email)}</span><small class="platform-table-muted">${esc(item.id)}</small></td>
        <td><span class="platform-table-primary">${esc(item.email)}</span><small class="platform-table-muted">${number(item.workspace_count)} workspace(s) · ${number(item.active_memberships)} active membership(s)</small></td>
        <td>${esc(item.primary_workspace_name || item.workspace_names || "No active workspace")}</td>
        <td><span class="platform-plan-label">${esc(item.plan_name || "No plan")}</span></td>
        <td>${fmtDate(item.created_at)}</td>
        <td><span class="platform-account-status ${verified ? "verified" : "pending"}">${verified ? "Verified" : "Unverified"}</span></td>
        <td><span class="platform-lifecycle-status ${esc(accountStatus)}">${esc(accountStatus)}</span></td>
        <td><button type="button" class="platform-account-action ${paused ? "resume" : "pause"}" data-customer-account-action="${action}" data-customer-id="${esc(item.id)}" data-customer-email="${esc(item.email)}" title="${actionTitle}">${actionLabel}</button></td>
      </tr>`;
    }).join("") : '<tr><td colspan="8" class="platform-table-empty">No customer accounts yet.</td></tr>';

    $("#platform-admin-content").innerHTML = `
      <div class="platform-admin-toolbar">
        <div><span class="platform-admin-kicker">CUSTOMER DIRECTORY</span><small>Search across workspaces and registered accounts.</small></div>
        <input id="platform-admin-search" type="search" placeholder="Search company, owner or email…" aria-label="Search workspaces and customer accounts">
      </div>
      <div class="platform-admin-stats">
        <article class="platform-admin-stat"><span>Customer accounts</span><strong>${number(summary.total_accounts)}</strong><small>${number(summary.verified_accounts)} verified email(s)</small></article>
        <article class="platform-admin-stat"><span>Workspaces</span><strong>${number(summary.total_workspaces)}</strong><small>Across the Catazo platform</small></article>
        <article class="platform-admin-stat"><span>Active memberships</span><strong>${number(summary.active_memberships)}</strong><small>People with workspace access</small></article>
        <article class="platform-admin-stat"><span>Pending invitations</span><strong>${number(summary.pending_invitations)}</strong><small>Awaiting acceptance</small></article>
        <article class="platform-admin-stat"><span>Catalog runs</span><strong>${number(summary.total_catalog_runs)}</strong><small>Recorded across workspaces</small></article>
      </div>
      <section class="panel platform-admin-panel">
        <div class="platform-admin-panel-head"><div><h2>Customer accounts</h2><p>Registered users, workspace plan, sign-up date and access controls.</p></div><span class="platform-admin-count">${number(summary.total_accounts)} total</span></div>
        <div class="table-wrap platform-admin-table-wrap">
          <table class="data-table platform-admin-table"><thead><tr><th>Name</th><th>Account</th><th>Workspace</th><th>Plan</th><th>Joined</th><th>Email status</th><th>Access</th><th>Actions</th></tr></thead><tbody>${userRows}</tbody></table>
          <div class="platform-admin-filter-empty" hidden>No customer accounts match your search.</div>
        </div>
        <div class="platform-admin-footnote">Showing the latest ${number(users.length)} of up to ${number(data.limits?.users || 100)} accounts. Pause and resume actions are recorded in Platform Admin audit history; customer records are retained.</div>
      </section>
      <section class="panel platform-admin-panel">
        <div class="platform-admin-panel-head"><div><h2>Customer workspaces</h2><p>Workspace ownership, subscribed plan, team size and catalog activity.</p></div><span class="platform-admin-count">${number(summary.total_workspaces)} total</span></div>
        <div class="table-wrap platform-admin-table-wrap">
          <table class="data-table platform-admin-table"><thead><tr><th>Workspace</th><th>Owner</th><th>Plan</th><th>Team</th><th>Catalog runs</th><th>Created</th></tr></thead><tbody>${workspaceRows}</tbody></table>
          <div class="platform-admin-filter-empty" hidden>No workspaces match your search.</div>
        </div>
        <div class="platform-admin-footnote">Showing the latest ${number(workspaces.length)} of up to ${number(data.limits?.workspaces || 100)} workspaces.</div>
      </section>
    `;
    $("#platform-admin-search")?.addEventListener("input", event => applyPlatformAdminSearch(event.target.value));
    $("#platform-admin-content")?.addEventListener("click", async event => {
      const action = event.target.closest("[data-customer-account-action]");
      if (!action) return;
      const operation = action.dataset.customerAccountAction;
      const email = action.dataset.customerEmail || "this customer";
      const message = operation === "pause"
        ? "Pause " + email + "? This will block their access to all Catazo workspaces. Their records and billing history will be preserved."
        : "Resume " + email + "? This will restore their Catazo workspace access.";
      if (!confirm(message)) return;
      action.disabled = true;
      try {
        await api("/platform/admin/users/" + encodeURIComponent(action.dataset.customerId), {
          method:"PUT",
          headers:{"Content-Type":"application/json"},
          body:JSON.stringify({ action:operation, reason:operation === "pause" ? "Paused by Platform Admin" : "Reactivated by Platform Admin" })
        });
        toast(operation === "pause" ? "Customer account paused." : "Customer account resumed.");
        await renderPlatformAdmin();
      } catch(error) {
        toast(error.message || "Could not update this customer account.", true);
        action.disabled = false;
      }
    });
  } catch (error) {
    const content = $("#platform-admin-content");
    if (content) content.innerHTML = '<div class="alert alert-error">' + esc(error.message || "Could not load Platform Admin data.") + '</div>';
  }
}

function renderAccessDenied(message) {
  $("#view").innerHTML = '<section class="access-denied"><div class="access-denied-mark">!</div><div class="eyebrow">WORKSPACE ACCESS</div><h1>Access not available</h1><p>' + esc(message || "This account does not have access to the selected Catazo workspace.") + '</p><p>Ask the workspace Owner or Admin to invite your verified work email, or sign in with a different account.</p><button class="btn btn-secondary" id="sign-out-access">Sign out</button></section>';
  bindSignOutButton($("#sign-out-access"));
}

(async function init() {
  try {
    const authHeaders = { "Accept": "application/json" };
    const token = getStoredToken();
    if (token) authHeaders["Authorization"] = "Bearer " + token;
    const meRes = await fetch("/auth/me", { credentials: "same-origin", headers: authHeaders });
    if (!meRes.ok) {
      const next = location.pathname + location.search;
      location.replace("/login?next=" + encodeURIComponent(next || "/"));
      return;
    }

    // Load all memberships first; the selected id is only a preference.
    // Every API call still verifies membership server-side.
    const membershipList = await api("/account/workspaces");
    state.workspaces = Array.isArray(membershipList.workspaces) ? membershipList.workspaces : [];
    if (!state.workspaces.length) {
      location.replace("/onboarding.html");
      return;
    }

    const preferredId = localStorage.getItem("catazo_workspace_id");
    const selected = state.workspaces.find(item => item.id === preferredId) || state.workspaces[0];
    state.workspace = { id:selected.id, name:selected.name };
    localStorage.setItem("catazo_workspace_id", selected.id);

    const account = await api("/account/me");
    state.member = account.member;
    state.workspace = account.workspace;
    try {
      const platformAccess = await api("/platform/admin/me");
      state.platformAdmin = platformAccess.is_platform_admin === true;
    } catch (platformAccessError) {
      console.warn("Platform Admin access check unavailable:", platformAccessError);
      state.platformAdmin = false;
    }
    updateWorkspaceSwitcher();
    updateNavigationAccess();
    await refreshData();
    // Use the final routed Overview renderer on first load, matching sidebar navigation.
    setView("overview");
  } catch (error) {
    renderAccessDenied(error.message);
  }
})();