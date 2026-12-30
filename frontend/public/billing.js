(function () {
  const stateRef = state;
  const money = paise => paise === null || paise === undefined ? "Pricing to be configured" : "₹" + (Number(paise) / 100).toLocaleString("en-IN", { maximumFractionDigits: 2 }) + " / month";
  const parseEntitlements = value => {
    if (value && typeof value === "object") return value;
    if (typeof value === "string") { try { return JSON.parse(value); } catch (_) {} }
    return {};
  };
  const safeNumber = value => value === "" || value === null || value === undefined ? null : Math.max(0, Number(value) || 0);
  const labelDays = value => Number(value) === 365 ? "12 months" : Number(value) + " days";
  const monthsLabel = value => Number(value) + (Number(value) === 1 ? " month" : " months");
  const fmtDate = value => value ? new Date(value).toLocaleDateString("en-IN", { day:"2-digit", month:"short", year:"numeric" }) : "—";

  function renderBillingWorkspace() {
    const root = document.querySelector("#view");
    root.innerHTML = setPageHeading("WORKSPACE ADMIN", "Billing & Usage", "Manage your workspace plan, company billing details and retained report downloads.") +
      '<div class="billing-shell"><div id="billing-tabs" class="billing-tabs" role="tablist">' +
      ["overview","plans","company","reports"].map((tab,i) => '<button type="button" role="tab" data-billing-tab="' + tab + '" class="' + ((stateRef.billingTab || "overview") === tab ? "active" : "") + '">' + ["Overview","Plans","Company & Billing","Report downloads"][i] + '</button>').join("") +
      '</div><div id="billing-content"><div class="loading-state"><span class="spinner"></span>Loading billing details…</div></div></div>';
    loadBillingWorkspace();
  }

  async function loadBillingWorkspace() {
    const host = document.querySelector("#billing-content");
    if (!host) return;
    try {
      const data = await api("/billing");
      stateRef.billingData = data;
      const tabHost = document.querySelector("#billing-tabs");
      if (data.plan?.code === "free" && stateRef.billingTab === "invoices") stateRef.billingTab = "overview";
      const tabs = [["overview","Overview"],["plans","Plans"],["company","Company & Billing"],["reports","Report downloads"]];
      if (data.plan?.code !== "free") tabs.push(["invoices","Invoices"]);
      if (tabHost) tabHost.innerHTML = tabs.map(([key,label]) => '<button type="button" role="tab" data-billing-tab="' + key + '">' + label + '</button>').join("");
      renderBillingTab();
    } catch (error) {
      host.innerHTML = '<div class="alert alert-error">' + esc(error.message) + '</div>';
    }
  }

  function renderBillingTab() {
    const data = stateRef.billingData;
    const host = document.querySelector("#billing-content");
    if (!data || !host) return;
    document.querySelectorAll("[data-billing-tab]").forEach(button => {
      const active = button.dataset.billingTab === (stateRef.billingTab || "overview");
      button.classList.toggle("active", active);
      button.setAttribute("aria-selected", active ? "true" : "false");
    });
    if (stateRef.billingTab === "company") return renderCompanyBilling(data, host);
    if (stateRef.billingTab === "reports") return renderReportArchive(host);
    if (stateRef.billingTab === "plans") return renderPlanChoices(data, host);
    if (stateRef.billingTab === "invoices" && data.plan?.code !== "free") return renderInvoices(host);
    renderBillingOverview(data, host);
  }

  function renderBillingOverview(data, host) {
    const ent = data.entitlements || {};
    
    const extension = Number(data.report_archive_extension_months || 0);
    const retention = Math.max(1, Number(ent.report_retention_months) || 1) + extension;
    const activityDays = Math.max(1, Number(ent.activity_history_days) || 15);
    const requests = data.pending_requests || [];
    const storage = data.report_storage || {};
    const currentPeriodEnd = data.subscription?.current_period_end;
    const addon = (data.addons || []).find(a => a.addon_code === "extended_report_archive");
    const usage = data.usage || [];
    const usageValue = code => Number(usage.find(item => item.meter_code === code)?.quantity || 0).toLocaleString("en-IN", { maximumFractionDigits:2 });
    host.innerHTML =
      '<section class="billing-plan-summary">' +
        '<div class="billing-plan-summary-top"><div><div class="billing-card-kicker">CURRENT PLAN OVERVIEW</div><div class="billing-plan-name">' + esc(data.plan?.name || "Freemium") + '</div><div class="billing-plan-price">' + money(data.plan?.price_paise) + '</div></div><span class="billing-summary-status">' + (data.subscription?.subscription_status === "active" ? "Active" : esc(data.subscription?.subscription_status || "Active")) + '</span></div>' +
        '<div class="billing-plan-summary-metrics"><article><span>REPORT ARCHIVE</span><b>' + monthsLabel(retention) + '</b><small>' + Number(storage.report_count || 0).toLocaleString("en-IN") + ' active reports · ' + fmtBytes(Number(storage.stored_bytes || 0)) + ' stored</small><button class="small-link" type="button" data-billing-tab="reports">View report downloads →</button></article><article><span>ACTIVITY HISTORY</span><b>' + esc(labelDays(activityDays)) + '</b><small>Workspace activity visible to Owners and Admins</small><button class="small-link" type="button" data-open-activity>Open activity log →</button></article></div>' +
        '<div class="billing-plan-summary-foot"><span>Calendar-month billing · Period ends ' + fmtDate(currentPeriodEnd) + '</span><button class="btn btn-secondary" type="button" data-billing-tab="plans">Explore plans</button></div>' +
      '</section>' +
      '<section class="billing-section"><div class="billing-section-head"><div><h2>Usage this month</h2><p>Recorded consumption for the current calendar month (India Standard Time).</p></div></div><div class="billing-usage-grid"><article><b>' + usageValue("conversion_credit") + '</b><span>Product × marketplace conversion credits</span></article><article><b>' + usageValue("ai_image_generation") + '</b><span>AI images generated</span></article></div><p class="billing-usage-hint">Usage is being recorded in the ledger. Numeric quotas and overage billing will be activated after the plan allowances and prices are finalized.</p></section>' +
      '<section class="billing-section"><div class="billing-section-head"><div><h2>Available add-ons</h2><p>Extend report storage beyond the period included in your plan.</p></div></div>' +
        '<div class="billing-addon-row"><div class="billing-addon-mark">↗</div><div class="billing-addon-copy"><b>Extended report archive</b><span>' + (addon ? "Adds " + monthsLabel(addon.extension_months) + " of report retention." : "Adds extra report retention.") + ' Existing report expiry dates are preserved.</span></div><div class="billing-addon-price">' + (addon?.price_paise == null ? "Pricing to be configured" : "₹" + (Number(addon.price_paise) / 100).toLocaleString("en-IN", { maximumFractionDigits:2 })) + '</div><button class="btn btn-secondary" type="button" data-billing-addon="extended_report_archive" ' + ((addon?.enabled === false || !data.is_owner) ? "disabled" : "") + '>Request add-on</button></div>' +
      '</section>' +
      (requests.length ? '<section class="billing-section"><div class="billing-section-head"><div><h2>Pending requests</h2><p>Requests submitted by this workspace.</p></div></div><div class="billing-request-list">' + requests.map(r => '<div><b>' + esc(r.request_type === "plan_change" ? "Plan change · " : "Add-on · ") + esc(r.target_code) + '</b><small>' + fmtDate(r.created_at) + ' · Awaiting Catazo review</small></div>').join("") + '</div></section>' : '');
  }

  function renderPlanChoices(data, host) {
    const current = data.plan?.code;
    const plans = (data.plans || []).map(plan => {
      const ent = parseEntitlements(plan.entitlements);
      const isCurrent = plan.plan_code === current;
      const canRequest = data.is_owner && plan.is_public && plan.is_active && !isCurrent;
      const quota = (value, unit) => value == null ? unit + " limit to be configured" : Number(value).toLocaleString("en-IN") + " " + unit;
      const features = [
        monthsLabel(ent.report_retention_months || 1) + " report retention",
        labelDays(ent.activity_history_days || 15) + " activity history",
        quota(ent.conversion_credits, "conversion credits / month"),
        quota(ent.ai_image_credits, "AI image credits / month"),
        quota(ent.marketplaces, "marketplace connections"),
        quota(ent.team_seats, "team seats"),
        quota(ent.storage_gb, "GB storage"),
        quota(ent.workspaces, "workspace")
      ];
      return '<article class="billing-plan-choice ' + (isCurrent ? "is-current" : "") + '"><div class="billing-plan-choice-top"><b>' + esc(plan.name) + '</b>' + (isCurrent ? '<span class="billing-current-tag">Current plan</span>' : '') + '</div><div class="billing-plan-choice-price">' + money(plan.monthly_price_paise) + '</div><p>' + esc(plan.description || "") + '</p><ul>' + features.map(x => '<li>' + esc(x) + '</li>').join("") + '</ul>' +
        (isCurrent ? '<button class="btn btn-secondary" type="button" disabled>Current plan</button>' : canRequest ? '<button class="btn btn-primary" type="button" data-plan-request="' + esc(plan.plan_code) + '">Request this plan</button>' : '<button class="btn btn-secondary" type="button" disabled>Not yet available</button>') +
      '</article>';
    }).join("");
    host.innerHTML = '<section class="billing-section"><div class="billing-section-head"><div><h2>Choose a plan</h2><p>Each workspace has one subscription and one company billing profile. Paid plan changes are reviewed before activation.</p></div></div><div class="billing-plan-grid">' + plans + '</div></section>' +
      '<div class="billing-note"><b>Calendar-month billing</b><p>Paid plan activation part-way through a month is designed to be prorated for the remaining days. Renewals are aligned to the first day of each month. Upgrades are intended to take effect immediately with a prorated adjustment; downgrades take effect in the next billing month. Payment collection is not enabled yet.</p></div>';
  }

  function field(label, name, value, type = "text", placeholder = "") {
    return '<label class="billing-field"><span>' + label + '</span><input type="' + type + '" name="' + name + '" value="' + esc(value || "") + '" placeholder="' + esc(placeholder) + '"></label>';
  }

  function renderCompanyBilling(data, host) {
    const p = data.billing_profile || {};
    host.innerHTML = '<section class="billing-section"><div class="billing-section-head"><div><h2>Company & billing profile</h2><p>This is the legal and invoice identity for this workspace. It is separate from your personal sign-in profile.</p><p class="billing-primary-admin">Primary workspace admin: <b>' + esc(data.primary_admin?.full_name || "Workspace Owner") + '</b> · ' + esc(data.primary_admin?.email || "Not available") + '</p></div></div>' +
      '<form id="billing-profile-form" class="billing-profile-form">' +
        '<div class="billing-form-grid">' +
          field("Legal company name *","legal_name",p.legal_name,"text","Name as registered") +
          field("Trade name","trade_name",p.trade_name) +
          '<label class="billing-field"><span>GST registered</span><select name="gst_registered"><option value="false" ' + (!p.gst_registered ? "selected" : "") + '>No</option><option value="true" ' + (p.gst_registered ? "selected" : "") + '>Yes</option></select></label>' +
          field("GSTIN","gstin",p.gstin,"text","15-character GSTIN") +
          field("Billing address line 1","address_line1",p.address_line1) +
          field("Billing address line 2","address_line2",p.address_line2) +
          field("City","city",p.city) +
          field("State / Union Territory","state",p.state) +
          field("PIN / postal code","postal_code",p.postal_code) +
          field("GST state code","state_code",p.state_code) +
          field("Billing contact name","billing_contact_name",p.billing_contact_name) +
          field("Billing contact email","billing_contact_email",p.billing_contact_email,"email") +
          field("Billing contact phone","billing_contact_phone",p.billing_contact_phone,"tel") +
          field("Accounts-payable email","accounts_payable_email",p.accounts_payable_email,"email") +
          field("Purchase order number","purchase_order_number",p.purchase_order_number) +
        '</div>' +
        (data.is_owner ? '<div class="billing-form-actions"><span>Only the Workspace Owner can change this profile.</span><button class="btn btn-primary" type="submit">Save company profile</button></div>' : '<div class="billing-note">Only the Workspace Owner can edit company billing details.</div>') +
      '</form></section><div class="billing-note"><b>Invoice data is snapshotted</b><p>When invoicing is enabled, each invoice will preserve the billing details used at issue time. Updating this profile later will not rewrite earlier invoices. Please have your CA verify GST details and tax treatment before the first paid invoice is issued.</p></div>';
    const form = document.querySelector("#billing-profile-form");
    if (form && !data.is_owner) [...form.elements].forEach(el => el.disabled = true);
  }

  async function renderInvoices(host) {
    host.innerHTML = '<section class="billing-section"><div class="billing-section-head"><div><h2>Invoices</h2><p>Monthly subscription invoices and tax documents for this workspace.</p></div><button class="btn btn-secondary" type="button" data-refresh-invoices>Refresh</button></div><div id="billing-invoice-list"><div class="loading-state">Loading invoices…</div></div></section>';
    try {
      const data = await api("/invoices");
      const list = document.querySelector("#billing-invoice-list");
      if (!list) return;
      const rows = data.invoices || [];
      list.innerHTML = rows.length ? '<div class="billing-invoice-list">' + rows.map(invoice => {
        const total = "₹" + (Number(invoice.total_paise || 0) / 100).toLocaleString("en-IN", { minimumFractionDigits:2, maximumFractionDigits:2 });
        const period = invoice.period_start && invoice.period_end ? fmtDate(invoice.period_start) + " – " + fmtDate(invoice.period_end) : "—";
        const status = String(invoice.status || "draft").toLowerCase();
        return '<article class="billing-invoice-row"><div class="billing-invoice-symbol">INV</div><div class="billing-invoice-copy"><b>' + esc(invoice.invoice_number || "Invoice pending number") + '</b><span>' + esc(invoice.invoice_kind || "subscription").replace(/_/g," ") + ' · ' + period + '</span><small>Issued ' + fmtDate(invoice.invoice_date) + (invoice.due_date ? ' · Due ' + fmtDate(invoice.due_date) : '') + '</small></div><div class="billing-invoice-total"><b>' + total + '</b><span class="billing-invoice-status ' + esc(status) + '">' + esc(status.replace(/_/g," ")) + '</span></div>' + (invoice.pdf_available ? '<button type="button" class="small-link" data-invoice-download="' + esc(invoice.id) + '">Download PDF ↓</button>' : '<span class="billing-invoice-pending">PDF pending</span>') + '</article>';
      }).join("") + '</div>' : '<div class="empty-state"><div class="empty-icon">▤</div><h3>No invoices yet</h3><p>Your monthly subscription invoices will appear here once your paid plan and payment collection are activated. Each invoice will remain available for your accounting and tax records.</p></div>';
    } catch (error) {
      const list = document.querySelector("#billing-invoice-list");
      if (list) list.innerHTML = '<div class="alert alert-error">' + esc(error.message) + '</div>';
    }
  }

  async function downloadInvoicePdf(id) {
    const result = await api("/invoices/" + encodeURIComponent(id));
    if (!result.pdf_url) throw new Error("The invoice PDF has not been generated yet.");
    const response = await fetch(result.pdf_url);
    if (!response.ok) throw new Error("The invoice PDF could not be downloaded.");
    downloadBlob(await response.blob(), (result.invoice?.invoice_number || "Catazo_Invoice") + ".pdf");
  }

  async function renderReportArchive(host) {
    host.innerHTML = '<section class="billing-section"><div class="billing-section-head"><div><h2>Report downloads</h2><p>Generated marketplace ZIP packages stored for this workspace. Each report has its own expiry date.</p></div><button class="btn btn-secondary" type="button" data-refresh-reports>Refresh</button></div><div id="billing-report-list"><div class="loading-state">Loading archived reports…</div></div></section>';
    try {
      const data = await api("/reports");
      const rows = data.reports || [];
      const list = document.querySelector("#billing-report-list");
      if (!list) return;
      list.innerHTML = rows.length ? '<div class="billing-report-list">' + rows.map(r => {
        const days = Math.max(0, Math.ceil((new Date(r.expires_at).getTime() - Date.now()) / 86400000));
        return '<article class="billing-report-row"><div class="billing-report-icon">ZIP</div><div class="billing-report-copy"><b>' + esc(r.file_name) + '</b><span>' + esc(r.catalog_name || "Catalogue export") + ' · ' + fmtBytes(r.file_bytes) + ' · Generated ' + fmtDate(r.created_at) + '</span><small>Available until ' + fmtDate(r.expires_at) + ' · ' + days + ' day(s) remaining</small></div><div class="billing-report-actions"><button type="button" class="small-link" data-report-download="' + esc(r.id) + '">Download ↓</button>' + (stateRef.billingData?.is_owner ? '<button type="button" class="small-link billing-danger" data-report-delete="' + esc(r.id) + '">Delete</button>' : '') + '</div></article>';
      }).join("") + '</div>' : '<div class="empty-state"><div class="empty-icon">⇩</div><h3>No saved reports</h3><p>When you generate a marketplace ZIP package, it will appear here with its retention period.</p></div>';
    } catch (error) {
      const list = document.querySelector("#billing-report-list");
      if (list) list.innerHTML = '<div class="alert alert-error">' + esc(error.message) + '</div>';
    }
  }

  async function downloadArchivedReport(id) {
    const result = await api("/reports/" + encodeURIComponent(id));
    const headers = {};
    const token = typeof getStoredToken === "function" ? getStoredToken() : "";
    if (token) headers["Authorization"] = "Bearer " + token;
    if (stateRef.workspace?.id) headers["X-Workspace-Id"] = stateRef.workspace.id;
    const response = await fetch(result.url, { credentials: "same-origin", headers });
    if (!response.ok) throw new Error("The archived report could not be downloaded.");
    const blob = await response.blob();
    downloadBlob(blob, result.file_name || "Catazo_Report.zip");
  }

  async function renderPlatformPlans() {
    const root = document.querySelector("#view");
    root.innerHTML = setPageHeading("PLATFORM ADMINISTRATION", "Plans & Billing", "Configure plan entitlements, report retention, activity history and add-on pricing across Catazo.") +
      '<div class="billing-admin-note"><b>Commercial configuration only</b><span>Saving prices or publishing plans does not collect payments. Checkout and GST invoice issuance remain disabled until a payment provider and tax setup are connected.</span></div>' +
      '<div id="platform-plans-content"><div class="loading-state"><span class="spinner"></span>Loading plans and requests…</div></div>';
    try {
      const data = await api("/platform/admin/plans");
      const plans = (data.plans || []).map(plan => {
        const e = parseEntitlements(plan.entitlements);
        const price = plan.monthly_price_paise == null ? "" : (Number(plan.monthly_price_paise) / 100).toFixed(2).replace(/\.00$/,"");
        const input = (label,key,value) => '<label class="billing-admin-field"><span>' + label + '</span><input type="number" min="0" step="1" data-entitlement="' + key + '" value="' + (value == null ? "" : esc(value)) + '" placeholder="Not set"></label>';
        return '<form class="billing-admin-plan" data-admin-plan-form="' + esc(plan.plan_code) + '"><div class="billing-admin-plan-head"><div><b>' + esc(plan.name) + '</b><small>' + esc(plan.plan_code.toUpperCase()) + ' · ' + Number(plan.workspace_count || 0) + ' workspace(s) assigned</small></div><label class="billing-admin-publish"><input type="checkbox" name="is_public" ' + (plan.is_public ? "checked" : "") + '> Visible to customers</label></div>' +
          '<div class="billing-admin-field-grid"><label class="billing-admin-field"><span>Monthly price (₹)</span><input name="price" type="number" min="0" step="0.01" value="' + esc(price) + '" placeholder="' + (plan.plan_code === "free" ? "0" : "Not configured") + '"></label>' +
          input("Report retention (months)","report_retention_months",e.report_retention_months) +
          input("Activity history (days)","activity_history_days",e.activity_history_days) +
          input("Conversion credits","conversion_credits",e.conversion_credits) +
          input("AI image credits","ai_image_credits",e.ai_image_credits) +
          input("Marketplace accounts","marketplaces",e.marketplaces) +
          input("Team seats","team_seats",e.team_seats) +
          input("Storage (GB)","storage_gb",e.storage_gb) +
          input("Workspaces","workspaces",e.workspaces) + '</div><div class="billing-admin-plan-foot"><span>Blank quotas remain unconfigured and are not enforced as numeric limits.</span><button class="btn btn-primary" type="submit">Save ' + esc(plan.name) + '</button></div></form>';
      }).join("");
      const addon = (data.addons || []).find(a => a.addon_code === "extended_report_archive");
      const addonPrice = addon?.price_paise == null ? "" : (Number(addon.price_paise) / 100).toFixed(2).replace(/\.00$/,"");
      const requests = (data.requests || []).map(r => '<tr><td><b>' + esc(r.workspace_name) + '</b><small>' + esc(r.requested_by_email) + '</small></td><td>' + esc(r.request_type.replace("_"," ")) + '</td><td>' + esc(r.target_code) + '</td><td>' + fmtDate(r.created_at) + '</td><td><button type="button" class="small-link" data-billing-request-update="' + esc(r.id) + '" data-request-status="in_review">Mark in review</button> <button type="button" class="small-link" data-billing-request-update="' + esc(r.id) + '" data-request-status="closed">Close</button></td></tr>').join("");
      document.querySelector("#platform-plans-content").innerHTML =
        '<section class="billing-admin-section"><div class="billing-section-head"><div><h2>Four-plan catalogue</h2><p>Freemium, Starter, Growth and Business. Retention values shown here are initial defaults and remain editable.</p></div></div>' + plans + '</section>' +
        '<section class="billing-admin-section"><div class="billing-section-head"><div><h2>Report archive add-on</h2><p>Extends stored ZIP report retention on top of the workspace plan.</p></div></div><form id="billing-admin-addon-form" class="billing-admin-plan"><div class="billing-admin-field-grid"><label class="billing-admin-field"><span>Additional retention (months)</span><input name="months" type="number" min="1" max="60" value="' + esc(addon?.extension_months ?? 12) + '"></label><label class="billing-admin-field"><span>Price (₹)</span><input name="price" type="number" min="0" step="0.01" value="' + esc(addonPrice) + '" placeholder="Not configured"></label><label class="billing-admin-publish"><input name="enabled" type="checkbox" ' + (addon?.enabled ? "checked" : "") + '> Available for requests</label></div><div class="billing-admin-plan-foot"><span>Price is required before the add-on configuration can be saved.</span><button class="btn btn-primary" type="submit">Save add-on</button></div></form></section>' +
        '<section class="billing-admin-section"><div class="billing-section-head"><div><h2>Customer billing requests</h2><p>Plan-change and add-on requests submitted by workspace Owners.</p></div><span class="billing-admin-count">' + (data.requests || []).length + ' pending</span></div>' +
        (requests ? '<div class="table-wrap"><table class="data-table billing-admin-requests"><thead><tr><th>Workspace / requester</th><th>Request</th><th>Item</th><th>Received</th><th></th></tr></thead><tbody>' + requests + '</tbody></table></div>' : '<div class="empty-state"><h3>No pending billing requests</h3><p>New requests from customer workspaces will appear here.</p></div>') + '</section>';
    } catch (error) {
      const host = document.querySelector("#platform-plans-content");
      if (host) host.innerHTML = '<div class="alert alert-error">' + esc(error.message) + '</div>';
    }
  }

  async function saveBillingProfile(form) {
    const body = Object.fromEntries(new FormData(form).entries());
    body.gst_registered = body.gst_registered === "true";
    const result = await api("/billing", { method:"PUT", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body) });
    stateRef.billingData.billing_profile = result.billing_profile;
    toast("Company billing profile saved.");
    renderBillingTab();
  }

  async function requestPlan(code) {
    await api("/billing", { method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({ request_type:"plan_change", target_code:code }) });
    toast("Plan change request sent to Catazo.");
    await loadBillingWorkspace();
  }

  async function requestAddon(code) {
    await api("/billing", { method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({ request_type:"addon", target_code:code }) });
    toast("Add-on request sent to Catazo.");
    await loadBillingWorkspace();
  }

  async function saveAdminPlan(form) {
    const code = form.dataset.adminPlanForm;
    const entitlements = {};
    form.querySelectorAll("[data-entitlement]").forEach(input => entitlements[input.dataset.entitlement] = safeNumber(input.value));
    const priceRaw = form.elements.price.value;
    const price = priceRaw === "" ? null : Math.round(Number(priceRaw) * 100);
    await api("/platform/admin/plans", {
      method:"PUT", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({ type:"plan", plan_code:code, monthly_price_paise:price, is_public:form.elements.is_public.checked, entitlements })
    });
    toast(esc(code) + " plan settings saved.");
    await renderPlatformPlans();
  }

  async function saveAdminAddon(form) {
    const priceRaw = form.elements.price.value;
    if (priceRaw === "") return toast("Enter an add-on price before saving.", true);
    await api("/platform/admin/plans", {
      method:"PUT", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({ type:"addon", addon_code:"extended_report_archive", price_paise:Math.round(Number(priceRaw)*100), extension_months:Number(form.elements.months.value), enabled:form.elements.enabled.checked })
    });
    toast("Report archive add-on saved.");
    await renderPlatformPlans();
  }

  document.addEventListener("click", async event => {
    const tab = event.target.closest("[data-billing-tab]");
    if (tab) { stateRef.billingTab = tab.dataset.billingTab; if (document.querySelector("#billing-content")) renderBillingTab(); return; }
    const openActivity = event.target.closest("[data-open-activity]");
    if (openActivity) { setView("activity"); return; }
    const plan = event.target.closest("[data-plan-request]");
    if (plan) { plan.disabled = true; try { await requestPlan(plan.dataset.planRequest); } catch (e) { toast(e.message, true); plan.disabled = false; } return; }
    const addon = event.target.closest("[data-billing-addon]");
    if (addon) { addon.disabled = true; try { await requestAddon(addon.dataset.billingAddon); } catch (e) { toast(e.message, true); addon.disabled = false; } return; }
    const refresh = event.target.closest("[data-refresh-reports]");
    if (refresh) { renderReportArchive(document.querySelector("#billing-content")); return; }
    const refreshInvoices = event.target.closest("[data-refresh-invoices]");
    if (refreshInvoices) { renderInvoices(document.querySelector("#billing-content")); return; }
    const invoiceDownload = event.target.closest("[data-invoice-download]");
    if (invoiceDownload) { invoiceDownload.disabled = true; try { await downloadInvoicePdf(invoiceDownload.dataset.invoiceDownload); } catch(e) { toast(e.message, true); } finally { invoiceDownload.disabled = false; } return; }
    const reportDownload = event.target.closest("[data-report-download]");
    if (reportDownload) { reportDownload.disabled = true; try { await downloadArchivedReport(reportDownload.dataset.reportDownload); } catch(e) { toast(e.message, true); } finally { reportDownload.disabled = false; } return; }
    const reportDelete = event.target.closest("[data-report-delete]");
    if (reportDelete) {
      if (!confirm("Delete this archived report? This cannot be undone.")) return;
      reportDelete.disabled = true;
      try { await api("/reports/" + encodeURIComponent(reportDelete.dataset.reportDelete), {method:"DELETE"}); toast("Archived report deleted."); renderReportArchive(document.querySelector("#billing-content")); }
      catch(e) { toast(e.message, true); reportDelete.disabled = false; }
      return;
    }
    const updateRequest = event.target.closest("[data-billing-request-update]");
    if (updateRequest) {
      updateRequest.disabled = true;
      try {
        await api("/platform/admin/plans", {method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify({type:"request",id:updateRequest.dataset.billingRequestUpdate,status:updateRequest.dataset.requestStatus})});
        toast("Billing request updated.");
        await renderPlatformPlans();
      } catch(e) { toast(e.message, true); updateRequest.disabled = false; }
    }
  });

  document.addEventListener("submit", async event => {
    const profile = event.target.closest("#billing-profile-form");
    if (profile) {
      event.preventDefault();
      const button = profile.querySelector('[type="submit"]');
      if (button) button.disabled = true;
      try { await saveBillingProfile(profile); } catch(e) { toast(e.message, true); } finally { if (button) button.disabled = false; }
      return;
    }
    const plan = event.target.closest("[data-admin-plan-form]");
    if (plan) {
      event.preventDefault();
      const button = plan.querySelector('[type="submit"]');
      if (button) button.disabled = true;
      try { await saveAdminPlan(plan); } catch(e) { toast(e.message, true); if (button) button.disabled = false; }
      return;
    }
    const addon = event.target.closest("#billing-admin-addon-form");
    if (addon) {
      event.preventDefault();
      const button = addon.querySelector('[type="submit"]');
      if (button) button.disabled = true;
      try { await saveAdminAddon(addon); } catch(e) { toast(e.message, true); if (button) button.disabled = false; }
    }
  });

  window.renderBillingWorkspace = renderBillingWorkspace;
  window.renderPlatformPlans = renderPlatformPlans;
  window.renderActivityEnhanced = renderActivityEnhanced;
  window.CatazoBilling = { downloadReport: downloadArchivedReport, downloadInvoice: downloadInvoicePdf };
  
  async function renderActivityEnhanced() {
    stateRef.activityPage = 1;
    stateRef.activityFilters = stateRef.activityFilters || { q:"", from:"", to:"" };
    const root = document.querySelector("#view");
    root.innerHTML = setPageHeading("WORKSPACE ADMINISTRATION", "Activity log", "A chronological record of teammate and catalogue activity.") +
      '<section class="billing-section"><div class="activity-toolbar"><div><b id="activity-history-label">Loading your activity allowance…</b><span>Older events outside your plan history window are not shown in this view.</span></div><div class="activity-filter-grid"><input id="activity-search" type="search" placeholder="Search action or teammate…" value="' + esc(stateRef.activityFilters.q) + '"><input id="activity-from" type="date" value="' + esc(stateRef.activityFilters.from) + '"><input id="activity-to" type="date" value="' + esc(stateRef.activityFilters.to) + '"><button class="btn btn-secondary" type="button" data-activity-search>Filter</button></div></div><div id="activity-feed"><div class="loading-state">Loading activity…</div></div><div id="activity-pagination"></div></section>';
    await loadActivityPage(1);
  }

  async function loadActivityPage(page) {
    stateRef.activityPage = page;
    const filters = stateRef.activityFilters || { q:"", from:"", to:"" };
    const params = new URLSearchParams({ page:String(page), page_size:"25" });
    if (filters.q) params.set("q", filters.q);
    if (filters.from) params.set("from", filters.from);
    if (filters.to) params.set("to", filters.to);
    try {
      const data = await api("/activity?" + params.toString());
      stateRef.activityResult = data;
      const label = document.querySelector("#activity-history-label");
      if (label) label.textContent = data.plan_name + " plan · " + data.history_days + " days of activity history";
      const fromInput = document.querySelector("#activity-from"), toInput = document.querySelector("#activity-to");
      if (fromInput) {
        const min = new Date(Date.now() - data.history_days * 86400000).toISOString().slice(0,10);
        fromInput.min = min; fromInput.max = new Date().toISOString().slice(0,10);
      }
      if (toInput) {
        const min = new Date(Date.now() - data.history_days * 86400000).toISOString().slice(0,10);
        toInput.min = min; toInput.max = new Date().toISOString().slice(0,10);
      }
      const descriptions = {
        workspace_initialized:"Workspace created", teammate_invited:"Teammate invited", teammate_joined:"Teammate joined the workspace",
        teammate_permissions_updated:"Teammate permissions updated", teammate_deactivated:"Teammate deactivated", teammate_invite_cancelled:"Teammate invitation cancelled",
        catalog_uploaded:"Catalogue uploaded", catalog_run_updated:"Catalogue updated", catalog_export_completed:"Catalogue export completed",
        catalog_export_downloaded:"Catalogue ZIP downloaded", report_generated:"Report archived", report_downloaded:"Report downloaded",
        report_deleted:"Archived report deleted", billing_profile_updated:"Company billing profile updated", plan_change_requested:"Plan change requested",
        billing_addon_requested:"Billing add-on requested", products_imported:"Products imported", marketplace_template_added:"Marketplace template added",
        marketplace_template_updated:"Marketplace template updated", marketplace_template_removed:"Marketplace template removed", marketplace_template_downloaded:"Marketplace template downloaded"
      };
      const rows = (data.activities || []).map(item => {
        const d = item.details || {};
        const summary = d.file_name || d.catalog_name || d.source_filename || d.legal_name || d.email || item.entity_type || "Workspace";
        return '<article class="activity-row"><span class="activity-dot"></span><div class="activity-main"><b>' + esc(descriptions[item.action] || item.action.replace(/_/g," ")) + '</b><span>' + esc(summary) + '</span><small>' + esc(item.actor_name || item.actor_email || "System") + ' · ' + esc(item.actor_email || "") + '</small></div><time>' + esc(fmtDate(item.created_at)) + '</time></article>';
      }).join("");
      const feed = document.querySelector("#activity-feed");
      if (feed) feed.innerHTML = rows ? '<div class="activity-feed">' + rows + '</div>' : '<div class="empty-state"><div class="empty-icon">☷</div><h3>No matching activity</h3><p>Try a different search or date range.</p></div>';
      const pager = document.querySelector("#activity-pagination");
      if (pager) pager.innerHTML = '<div class="activity-pager"><span>' + Number(data.total || 0).toLocaleString("en-IN") + ' event(s) · Page ' + data.page + ' of ' + data.pages + '</span><div><button type="button" class="btn btn-secondary" data-activity-page="' + Math.max(1,data.page-1) + '" ' + (data.page <= 1 ? "disabled" : "") + '>Previous</button><button type="button" class="btn btn-secondary" data-activity-page="' + Math.min(data.pages,data.page+1) + '" ' + (data.page >= data.pages ? "disabled" : "") + '>Next</button></div></div>';
    } catch(error) {
      const feed = document.querySelector("#activity-feed");
      if (feed) feed.innerHTML = '<div class="alert alert-error">' + esc(error.message) + '</div>';
    }
  }

  document.addEventListener("click", event => {
    const filter = event.target.closest("[data-activity-search]");
    if (filter) {
      stateRef.activityFilters = { q:document.querySelector("#activity-search")?.value.trim() || "", from:document.querySelector("#activity-from")?.value || "", to:document.querySelector("#activity-to")?.value || "" };
      loadActivityPage(1);
      return;
    }
    const page = event.target.closest("[data-activity-page]");
    if (page) loadActivityPage(Number(page.dataset.activityPage) || 1);
  });
  document.addEventListener("keydown", event => {
    if (event.target?.id === "activity-search" && event.key === "Enter") {
      stateRef.activityFilters = { q:event.target.value.trim(), from:document.querySelector("#activity-from")?.value || "", to:document.querySelector("#activity-to")?.value || "" };
      loadActivityPage(1);
    }
  });
})();
