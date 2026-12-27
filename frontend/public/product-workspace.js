/* Product-first Catazo workflow: products, marketplace listings and governed media review. */
(function () {
  const legacySetView = setView;
  const legacyHandleAction = handleAction;
  const legacyRenderWizard = renderWizard;
  const legacyUploadRunRecord = uploadRunRecord;
  const legacyRunExport = runExport;
  const legacyBuildTargetWorkbook = buildTargetWorkbook;

  Object.assign(state, {
    products: [],
    productMedia: [],
    approvedMedia: [],
    productWorkflow: false,
    productMediaPage: 0,
    productSearch: "",
    productMarketFilter: "",
    productStatusFilter: "",
    productDateFilter: "",
    productSortKey: "created_desc"
  });

  const PRODUCT_PAGE_SIZE = 12;
  const viewLabels = { products: "Manage Products", validation: "Template Validation", "media-studio": "Media Studio" };

  function setActiveNavigation(view) {
    $$(".nav-item").forEach(button => button.classList.toggle("active", button.dataset.view === view));
    const label = $("#crumb-current");
    if (label) label.textContent = viewLabels[view] || view;
  }

  async function loadProducts() {
    const result = await api("/products");
    state.products = result.products || [];
    return state.products;
  }

  async function loadMedia(params = "") {
    const result = await api("/media" + params);
    state.productMedia = result.assets || [];
    return state.productMedia;
  }

  function safeStatusClass(value) {
    const status = String(value || "").toLowerCase();
    if (status.includes("ready") || status.includes("approved") || status.includes("live")) return "pill-ready";
    if (status.includes("attention") || status.includes("reject")) return "pill-error";
    if (status.includes("review") || status.includes("submitt")) return "pill-review";
    return "pill-draft";
  }

  function listingStatusLabel(value) {
    const labels = {
      "In Catazo": "In Catazo",
      "Image Review": "Image Review",
      "Needs Images": "Needs Images",
      "Needs Attention": "Needs Attention",
      "Ready to Submit": "Ready to Submit",
      "Submitting to Seller Account": "Submitting",
      "Submitted to Seller Account": "Submitted to seller",
      "Seller Review": "Seller review",
      "Seller Approved": "Seller approved",
      "Live on Marketplace": "Live"
    };
    return labels[value] || value || "In Catazo";
  }

  function productFilters() {
    const rows = state.products || [];
    const markets = [...new Set(rows.map(row => row.marketplace_key))].sort();
    const statuses = [...new Set(rows.map(row => row.listing_status))].sort();
    return '<div class="product-filterbar">' +
      '<input id="product-search" placeholder="Search product name or SKU…" value="' + esc(state.productSearch) + '">' +
      '<select id="product-market-filter"><option value="">All marketplaces</option>' + markets.map(key => '<option value="' + esc(key) + '" ' + (state.productMarketFilter === key ? "selected" : "") + '>' + esc(marketInfo(key).label) + '</option>').join("") + '</select>' +
      '<select id="product-status-filter"><option value="">All statuses</option>' + statuses.map(status => '<option value="' + esc(status) + '" ' + (state.productStatusFilter === status ? "selected" : "") + '>' + esc(listingStatusLabel(status)) + '</option>').join("") + '</select>' +
      '<select id="product-date-filter"><option value="">Any time</option><option value="7" ' + (state.productDateFilter === "7" ? "selected" : "") + '>Last 7 days</option><option value="30" ' + (state.productDateFilter === "30" ? "selected" : "") + '>Last 30 days</option><option value="90" ' + (state.productDateFilter === "90" ? "selected" : "") + '>Last 90 days</option></select>' +
      '<select id="product-sort-filter"><option value="created_desc" ' + (state.productSortKey === "created_desc" ? "selected" : "") + '>Sort: Newest first</option><option value="created_asc" ' + (state.productSortKey === "created_asc" ? "selected" : "") + '>Oldest first</option><option value="product_asc" ' + (state.productSortKey === "product_asc" ? "selected" : "") + '>Product: A–Z</option><option value="product_desc" ' + (state.productSortKey === "product_desc" ? "selected" : "") + '>Product: Z–A</option><option value="market_asc" ' + (state.productSortKey === "market_asc" ? "selected" : "") + '>Marketplace: A–Z</option><option value="status_asc" ' + (state.productSortKey === "status_asc" ? "selected" : "") + '>Status: A–Z</option></select>' +
      '</div>';
  }

  function filteredProducts() {
    const query = state.productSearch.trim().toLowerCase();
    const days = Number(state.productDateFilter || 0);
    const cutoff = days ? Date.now() - days * 86400000 : 0;
    const rows = (state.products || []).filter(row => {
      if (state.productMarketFilter && row.marketplace_key !== state.productMarketFilter) return false;
      if (state.productStatusFilter && row.listing_status !== state.productStatusFilter) return false;
      if (cutoff && new Date(row.created_at).getTime() < cutoff) return false;
      if (query && ![row.title, row.product_key, row.brand, row.sku_list].some(value => String(value || "").toLowerCase().includes(query))) return false;
      return true;
    });
    const sort = state.productSortKey || "created_desc";
    return rows.sort((a,b) => {
      if (sort === "created_asc") return new Date(a.created_at) - new Date(b.created_at);
      if (sort === "product_asc" || sort === "product_desc") { const value = String(a.title || a.product_key).localeCompare(String(b.title || b.product_key)); return sort === "product_desc" ? -value : value; }
      if (sort === "market_asc") return String(a.marketplace_label || a.marketplace_key).localeCompare(String(b.marketplace_label || b.marketplace_key));
      if (sort === "status_asc") return String(a.listing_status).localeCompare(String(b.listing_status));
      return new Date(b.created_at) - new Date(a.created_at);
    });
  }

  function renderManageProducts() {
    const rows = filteredProducts();
    const all = state.products || [];
    const pending = all.filter(row => Number(row.pending_image_count || 0) > 0).length;
    const ready = all.filter(row => row.listing_status === "Ready to Submit").length;
    const table = rows.map(row => '<tr>' +
      '<td><button class="product-name-link" data-action="open-product" data-id="' + esc(row.product_id) + '" data-listing="' + esc(row.listing_id) + '">' + esc(row.title || row.product_key) + '</button><small class="table-muted product-key">' + esc(row.product_key) + (row.brand ? ' · ' + esc(row.brand) : '') + '</small></td>' +
      '<td><span class="market-inline">' + marketLogo(row.marketplace_key) + '<b>' + esc(row.marketplace_label || marketInfo(row.marketplace_key).label) + '</b></span><small class="table-muted">' + esc(row.template_category || row.category || "Category not set") + '</small></td>' +
      '<td><b>' + Number(row.sku_count || 0).toLocaleString("en-IN") + '</b><small class="table-muted">' + Number(row.approved_image_count || 0) + ' approved images</small></td>' +
      '<td><span class="account-state"><i></i>' + esc(row.seller_account_label || "Not connected") + '</span></td>' +
      '<td><span class="pill ' + safeStatusClass(row.listing_status) + '">' + esc(listingStatusLabel(row.listing_status)) + '</span></td>' +
      '<td>' + fmtDate(row.created_at) + '</td>' +
      '<td><button class="small-link" data-action="open-product" data-id="' + esc(row.product_id) + '" data-listing="' + esc(row.listing_id) + '">View →</button></td>' +
      '</tr>').join("");

    const empty = all.length
      ? '<div class="empty-state"><div class="empty-icon">⌕</div><h3>No products match these filters</h3><p>Change the search or filters to see more product listings.</p><button class="btn btn-secondary" data-action="reset-product-filters">Clear filters</button></div>'
      : '<div class="empty-state product-empty"><div class="empty-icon">▧</div><h3>Your product workspace is ready</h3><p>Upload a source workbook to create product records, marketplace-specific listings and image review tasks. Your previous catalog batches are preserved, but they are not converted into guessed product records.</p>' + (canProcess() ? '<button class="btn btn-primary" data-action="add-products">＋ Add your first products</button>' : '') + '</div>';

    $("#view").innerHTML = setPageHeading("PRODUCT OPERATIONS", "Manage Products", "Manage each product across its marketplace listings, image approvals and submission readiness.", canProcess() ? '<button class="btn btn-primary" data-action="add-products">＋ Add Products</button>' : "") +
      '<div class="product-summary"><div><b>' + all.length.toLocaleString("en-IN") + '</b><small>Marketplace listings</small></div><div><b>' + ready.toLocaleString("en-IN") + '</b><small>Ready to submit</small></div><div><b>' + pending.toLocaleString("en-IN") + '</b><small>Need image review</small></div></div>' +
      productFilters() +
      '<section class="panel products-panel"><div class="table-wrap">' + (table ? '<table class="data-table product-table"><thead><tr><th>Product</th><th>Marketplace</th><th>SKUs / images</th><th>Seller account</th><th>Listing status</th><th>Created</th><th></th></tr></thead><tbody>' + table + '</tbody></table>' : empty) + '</div></section>' +
      '<p class="product-footnote">A listing marked <b>Ready to Submit</b> has passed Catazo’s configured data and required-image checks. Seller account submission and marketplace publication are separate steps and are not connected yet.</p>';
    wireProductFilters();
  }

  function wireProductFilters() {
    const search = $("#product-search");
    if (search) search.addEventListener("input", () => {
      state.productSearch = search.value;
      const cursor = search.selectionStart;
      renderManageProducts();
      const next = $("#product-search");
      if (next) { next.focus(); next.setSelectionRange(cursor, cursor); }
    });
    [["product-market-filter","productMarketFilter"],["product-status-filter","productStatusFilter"],["product-date-filter","productDateFilter"],["product-sort-filter","productSortKey"]].forEach(([id,key]) => {
      const element = $("#" + id);
      if (element) element.addEventListener("change", () => { state[key] = element.value; renderManageProducts(); });
    });
  }

  function renderMediaCard(asset) {
    const viewLabel = String(asset.view_key || "main").replace(/_/g," ");
    const statusLabel = asset.review_status === "pending_review" ? "Needs review" : asset.review_status === "approved" ? "Approved" : "Rejected";
    return '<article class="media-review-card" data-asset-id="' + esc(asset.id) + '">' +
      '<div class="media-review-image">' + (asset.asset_url ? '<img src="' + esc(asset.asset_url) + '" alt="' + esc(asset.title || asset.sku || "Product image") + '" loading="lazy">' : '<div class="media-image-missing">Image unavailable</div>') + '</div>' +
      '<div class="media-review-copy"><div class="media-card-top"><b>' + esc(asset.sku || asset.product_key || "Product") + '</b><span class="pill ' + safeStatusClass(asset.review_status) + '">' + statusLabel + '</span></div>' +
      '<small>' + esc(asset.title || asset.product_key || "") + ' · ' + esc(viewLabel) + '</small><small class="media-type">' + (asset.asset_type === "ai_generated" ? "AI-generated draft" : "Original source image") + '</small></div>' +
      (asset.review_status === "pending_review" && state.member && ["owner","admin","marketplace_manager","reviewer"].includes(state.member.role) ? '<div class="media-card-actions"><button class="btn btn-secondary" data-action="reject-media" data-id="' + esc(asset.id) + '">Reject</button><button class="btn btn-primary" data-action="approve-media" data-id="' + esc(asset.id) + '">Approve</button></div>' : '<div class="media-card-actions"><button class="small-link" data-action="open-product" data-id="' + esc(asset.product_id) + '">Open product →</button></div>') +
      (canProcess() ? '<div class="media-generate-row"><select class="media-view-choice" aria-label="Generate image view"><option value="main">Main image</option><option value="side">Side view</option><option value="back">Back view</option><option value="detail">Detail close-up</option><option value="lifestyle">Lifestyle view</option><option value="closeup">Material close-up</option></select><button class="small-link" data-action="generate-view" data-id="' + esc(asset.id) + '">＋ Generate version</button></div>' : '') +
      '</article>';
  }

  function renderImageReviewWizard() {
    const assets = state.productMedia || [];
    const pendingOriginals = assets.filter(asset => asset.asset_type === "original" && asset.review_status === "pending_review");
    const approved = assets.filter(asset => asset.review_status === "approved").length;
    const pending = assets.filter(asset => asset.review_status === "pending_review").length;
    const rejected = assets.filter(asset => asset.review_status === "rejected").length;
    const start = state.productMediaPage * PRODUCT_PAGE_SIZE;
    const page = assets.slice(start, start + PRODUCT_PAGE_SIZE);
    return '<div class="eyebrow">STEP 04 · IMAGE PREPARATION & APPROVAL</div><h2 style="margin-top:10px">Review product images</h2>' +
      '<p>Original images are captured from the workbook. Approve the source image or generate additional suggested views, then review each generated version individually.</p>' +
      '<div class="image-review-stats"><div><b>' + assets.length + '</b><small>Total images</small></div><div><b>' + approved + '</b><small>Approved</small></div><div><b>' + pending + '</b><small>Awaiting review</small></div><div><b>' + rejected + '</b><small>Rejected</small></div></div>' +
      '<div class="image-review-toolbar"><span class="field-hint">Approve only images that accurately show the product. AI-created views may infer unseen details.</span>' +
      (pendingOriginals.length ? '<button class="btn btn-secondary" data-action="approve-originals">Approve all ' + pendingOriginals.length + ' original images</button>' : '') + '</div>' +
      (assets.length ? '<div class="media-review-grid">' + page.map(renderMediaCard).join("") + '</div>' : '<div class="empty-state"><div class="empty-icon">▧</div><h3>No image links were found</h3><p>Go back to field mapping and select the source columns that contain product image URLs. Products without required approved images will remain marked Needs Images.</p></div>') +
      (assets.length > PRODUCT_PAGE_SIZE ? '<div class="media-pagination"><button class="btn btn-secondary" data-action="media-page-prev" ' + (!start ? "disabled" : "") + '>← Previous</button><span>Showing ' + (start + 1) + '–' + Math.min(start + PRODUCT_PAGE_SIZE, assets.length) + ' of ' + assets.length + '</span><button class="btn btn-secondary" data-action="media-page-next" ' + (start + PRODUCT_PAGE_SIZE >= assets.length ? "disabled" : "") + '>Next →</button></div>' : '') +
      '<div class="alert alert-info" style="margin-top:16px"><b>Image accuracy check:</b> generating a back, side or sole view from one photograph can introduce details that are not visible in the source. Catazo marks every generated image as a draft and requires individual approval. No pending or rejected image can be used as an approved listing asset.</div>' +
      '<div class="wizard-footer"><button class="btn btn-secondary" data-action="wizard-back">← Back to field mapping</button><button class="btn btn-primary" data-action="image-next">Continue to listing preparation →</button></div>';
  }

  function renderMediaStudio() {
    const assets = state.productMedia || [];
    const pending = assets.filter(asset => asset.review_status === "pending_review");
    $("#view").innerHTML = setPageHeading("PRODUCT CONTENT", "Media Studio", "Review original and generated product images before they are used in marketplace listings.", '') +
      '<div class="image-review-stats"><div><b>' + assets.length + '</b><small>Images in workspace</small></div><div><b>' + pending.length + '</b><small>Awaiting review</small></div><div><b>' + assets.filter(a => a.review_status === "approved").length + '</b><small>Approved</small></div><div><b>' + assets.filter(a => a.asset_type === "ai_generated").length + '</b><small>AI drafts</small></div></div>' +
      '<div class="alert alert-info" style="margin:16px 0">Only approved images are eligible for the listing export. Marketplace submission still requires a connected seller account; none is connected in this release.</div>' +
      (assets.length ? '<div class="media-review-grid">' + assets.slice(0,60).map(renderMediaCard).join("") + '</div>' : '<section class="panel"><div class="empty-state"><div class="empty-icon">✧</div><h3>Your media library is empty</h3><p>Upload products with image URLs to begin preparing and reviewing product imagery.</p><button class="btn btn-primary" data-action="add-products">＋ Add Products</button></div></section>');
  }

  async function openProductDetail(productId, listingId) {
    const listing = (state.products || []).find(row => row.product_id === productId && (!listingId || row.listing_id === listingId));
    if (!listing) return toast("Product listing not found. Refresh the page and try again.", true);
    const assets = await loadMedia("?product_id=" + encodeURIComponent(productId));
    const selected = assets.filter(asset => !listingId || asset.source_run_id === listing.source_run_id);
    const gallery = selected.length ? '<div class="product-detail-media">' + selected.slice(0,24).map(asset => '<div><img src="' + esc(asset.asset_url || "") + '" alt="' + esc(asset.view_key) + '"><small>' + esc(asset.sku) + ' · ' + esc(asset.view_key.replace(/_/g," ")) + ' · ' + esc(asset.review_status.replace(/_/g," ")) + '</small></div>').join("") + '</div>' : '<div class="empty-state" style="padding:20px"><h3>No image assets yet</h3><p>Images will appear after importing product image URLs.</p></div>';
    $("#modal-root").innerHTML = '<div class="modal-backdrop" data-action="close-modal"><div class="modal product-detail-modal" role="dialog" aria-modal="true">' +
      '<div class="modal-head"><div><div class="eyebrow">PRODUCT & LISTING</div><h2>' + esc(listing.title || listing.product_key) + '</h2><p>' + esc(listing.product_key) + ' · ' + esc(listing.marketplace_label || marketInfo(listing.marketplace_key).label) + '</p></div><button class="modal-close" data-action="close-modal">×</button></div>' +
      '<div class="product-detail-stats"><div><b>' + Number(listing.sku_count || 0) + '</b><small>SKUs / variants</small></div><div><b>' + Number(listing.approved_image_count || 0) + '</b><small>Approved images</small></div><div><b>' + Number(listing.pending_image_count || 0) + '</b><small>Pending review</small></div></div>' +
      '<div class="product-detail-row"><span>Listing status</span><span class="pill ' + safeStatusClass(listing.listing_status) + '">' + esc(listingStatusLabel(listing.listing_status)) + '</span></div>' +
      '<div class="product-detail-row"><span>Seller account</span><b>' + esc(listing.seller_account_label || "Not connected") + '</b></div>' +
      '<h3 class="section-title" style="margin:18px 0 10px">Product media</h3>' + gallery +
      '<div class="alert alert-info" style="margin-top:16px">Catazo keeps product-level image approval separate from seller-side acceptance and live publication.</div>' +
      '<div class="modal-footer"><button class="btn btn-secondary" data-action="close-modal">Close</button><button class="btn btn-primary" data-action="open-media-studio">Open Media Studio →</button></div></div></div>';
  }

  function findColumn(patterns) {
    return state.sourceHeaders.findIndex(header => patterns.some(pattern => pattern.test(String(header || ""))));
  }

  async function importProductRows() {
    if (state.productImportDone) return;
    if (!state.sourceFile || !state.sourceRows.length) throw new Error("Upload a workbook with product rows first.");
    if (!state.selectedTemplateIds.length) throw new Error("Select at least one marketplace category template.");
    toast("Saving product, SKU and image records…");
    const run = state.createdRun?.id ? state.createdRun : await legacyUploadRunRecord();
    state.createdRun = run;
    const nameCol = findColumn([/product.*name/i,/item.*name/i,/style.*name/i,/product.*title/i,/^title$/i,/^name$/i]);
    const brandCol = findColumn([/^brand$/i,/brand name/i,/manufacturer/i]);
    const categoryCol = findColumn([/category/i,/product type/i,/subcategory/i]);
    const descCol = findColumn([/description/i,/product details/i]);
    const parentCol = findColumn([/style id/i,/parent.*sku/i,/product id/i,/product code/i,/style code/i,/item code/i,/parent.*style/i]);
    const skuCol = state.skuColumn >= 0 ? state.skuColumn : findColumn([/^sku$/i,/seller sku/i,/item sku/i,/product code/i]);
    const imageCols = state.imageColumns.length ? state.imageColumns : state.sourceHeaders.map((header,index) => /image|photo|picture|img|image link|image url/i.test(header) ? index : -1).filter(index => index >= 0);
    const headerCount = Math.min(state.sourceHeaders.length, 100);
    const rows = state.sourceRows.map((row,index) => {
      const sku = String(skuCol >= 0 ? row[skuCol] || "" : "").trim() || "row-" + (index + 1);
      const title = String(nameCol >= 0 ? row[nameCol] || "" : "").trim() || sku;
      const productKey = String(parentCol >= 0 ? row[parentCol] || "" : "").trim() || (nameCol >= 0 ? title : sku);
      const sourceData = {}, variantData = {};
      for (let col=0; col<headerCount; col++) {
        const key = String(state.sourceHeaders[col] || "Column " + (col+1)).slice(0,100);
        const value = String(row[col] ?? "").slice(0,1200);
        sourceData[key] = value;
        variantData[key] = value;
      }
      const imageUrls = [...new Set(imageCols.flatMap(col => typeof getUrls === "function" ? getUrls(row[col]) : (String(row[col] || "").match(/https:\/\/[^\s,;]+/g) || [])))].slice(0,8);
      return {
        product_key: productKey,
        sku,
        title,
        brand: brandCol >= 0 ? row[brandCol] : "",
        category: categoryCol >= 0 ? row[categoryCol] : "",
        description: descCol >= 0 ? row[descCol] : "",
        source_row_index: index,
        source_data: sourceData,
        variant_data: variantData,
        image_urls: imageUrls
      };
    });
    for (let start=0; start<rows.length; start+=100) {
      await api("/products/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ run_id: run.id, template_ids: state.selectedTemplateIds, rows: rows.slice(start,start+100) })
      });
    }
    state.productImportDone = true;
    await loadMedia("?run_id=" + encodeURIComponent(run.id));
    state.productMediaPage = 0;
  }

  async function refreshImageReview() {
    if (!state.createdRun?.id) return loadMedia();
    await loadMedia("?run_id=" + encodeURIComponent(state.createdRun.id));
  }

  async function reviewAssets(ids, status) {
    const result = await api("/media/review", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ asset_ids: ids, review_status: status })
    });
    await refreshImageReview();
    if (state.view === "media-studio") renderMediaStudio();
    else if (state.productWorkflow && state.currentStep === 4) renderWizard();
    else if (state.view === "products") await refreshProductList();
    toast(result.updated + " image" + (result.updated === 1 ? "" : "s") + " " + (status === "approved" ? "approved." : "rejected."));
  }

  async function refreshProductList() {
    await loadProducts();
    if (state.view === "products") renderManageProducts();
  }

  async function generateView(el) {
    const card = el.closest(".media-review-card");
    const choice = card?.querySelector(".media-view-choice")?.value || "side";
    el.disabled = true;
    el.textContent = "Generating…";
    try {
      const result = await api("/media/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ asset_id: el.dataset.id, view_key: choice })
      });
      state.productMedia.unshift(result.asset);
      if (state.view === "media-studio") renderMediaStudio();
      else renderWizard();
      toast("New " + choice + " draft created. Review it before use.");
    } catch (error) {
      toast(error.message || "Could not generate the image.", true);
      el.disabled = false;
      el.textContent = "＋ Generate version";
    }
  }

  function renderWizard() {
    if (!state.productWorkflow) return legacyRenderWizard();
    const step = state.currentStep || 1;
    const steps = [["01","Upload file"],["02","Marketplaces"],["03","Product mapping"],["04","Image review"],["05","Prepare listing"]];
    const body = step === 1
      ? renderSourceStep().replaceAll("Add a catalog", "Add products").replaceAll("catalog file", "product file").replaceAll("catalog name", "product batch name")
      : step === 2 ? renderDestinationStep()
      : step === 3 ? renderMappingStep()
      : step === 4 ? renderImageReviewWizard()
      : renderExportStep();
    const topTitle = step === 1 ? "Add products" : step === 2 ? "Choose destinations" : step === 3 ? "Map product fields" : step === 4 ? "Review product images" : "Prepare marketplace listings";
    $("#view").innerHTML = '<div class="wizard-head">' + setPageHeading("ADD PRODUCTS", topTitle, "From source workbook to reviewed marketplace-ready product listings.") + '</div>' +
      '<div class="wizard-steps product-wizard-steps">' + steps.map((item,index) => '<div class="step ' + (step === index+1 ? "active" : step > index+1 ? "done" : "") + '"><span class="step-num">' + (step > index+1 ? "✓" : item[0]) + '</span><span>' + item[1] + '</span></div>').join("") + '</div>' +
      '<section class="wizard-card">' + body + (step === 5 ? '<div class="alert alert-info" style="margin-top:14px"><b>Seller connection:</b> this build prepares the marketplace workbook and approved image URLs. It does not yet submit to a seller merchant account or confirm marketplace publication.</div>' : '') + '</section>';
    if (step === 3 && state.inputType === "raw_catalog" && typeof wireMappingControls === "function") wireMappingControls();
  }

  async function loadApprovedMedia() {
    await refreshImageReview();
    state.approvedMedia = (state.productMedia || []).filter(asset => asset.review_status === "approved" && asset.asset_url);
  }

  buildTargetWorkbook = function (template, cache) {
    const workbook = legacyBuildTargetWorkbook(template, cache);
    const headers = cache.headers || [];
    const requirements = Array.isArray(template.config?.media_requirements) ? template.config.media_requirements : [];
    const mediaColumns = new Set(headers.map((header,index) => /image|photo|picture|img|media/i.test(String(header || "")) ? index : -1).filter(index => index >= 0));
    requirements.forEach(requirement => {
      const columnIndex = headers.indexOf(String(requirement.column || "").trim());
      if (columnIndex >= 0) mediaColumns.add(columnIndex);
    });
    const startRow = Math.max(Number(template.data_start_row || 2), Number(template.header_row || 1) + 1);
    state.sourceRows.forEach((row,index) => {
      const rowNumber = startRow - 1 + index;
      // Clear any source-mapped image URLs first. Only approved media is reinserted below.
      mediaColumns.forEach(columnIndex => {
        const cell = XLSX.utils.encode_cell({ r: rowNumber, c: columnIndex });
        cache.worksheet[cell] = { t: "s", v: "" };
      });
      const sku = rowSku(row,index);
      requirements.forEach(requirement => {
        const column = String(requirement.column || "").trim();
        const viewKey = String(requirement.key || "main");
        const columnIndex = headers.indexOf(column);
        if (!column || columnIndex < 0) return;
        const asset = (state.approvedMedia || []).find(item => item.sku === sku && item.view_key === viewKey && item.review_status === "approved");
        if (!asset?.asset_url) return;
        const cell = XLSX.utils.encode_cell({ r: rowNumber, c: columnIndex });
        cache.worksheet[cell] = { t: "s", v: asset.asset_url };
      });
    });
    return workbook;
  };

  uploadRunRecord = async function () {
    if (state.createdRun?.id) return state.createdRun;
    return legacyUploadRunRecord();
  };

  runExport = async function () {
    if (!state.productWorkflow) return legacyRunExport();
    state.createdRun = state.createdRun || await legacyUploadRunRecord();
    try {
      await loadApprovedMedia();
    } catch (error) { console.warn("Approved image lookup failed", error); }
    await legacyRunExport();
    try { await loadProducts(); } catch (error) { console.warn("Product list refresh failed", error); }
  };

  setView = function (view) {
    if (view === "products") {
      state.view = view;
      setActiveNavigation(view);
      $("#view").innerHTML = '<div class="loading-state"><span class="spinner"></span> Loading product listings…</div>';
      loadProducts().then(renderManageProducts).catch(error => { $("#view").innerHTML = '<div class="alert alert-error">' + esc(error.message) + '</div>'; });
      return;
    }
    if (view === "validation") {
      state.productWorkflow = false;
      state.catalogTab = "validation";
      legacySetView("history");
      state.view = "validation";
      setActiveNavigation(view);
      $$(".catalog-tabs").forEach(element => element.remove());
      const intro = $("#view .catalog-tab-intro");
      if (intro) intro.querySelector(".page-subtitle").textContent = "Run a standalone check against a configured marketplace category template. This utility validates workbook structure; it does not submit listings.";
      return;
    }
    if (view === "media-studio") {
      state.view = view;
      setActiveNavigation(view);
      $("#view").innerHTML = '<div class="loading-state"><span class="spinner"></span> Loading media library…</div>';
      loadMedia().then(renderMediaStudio).catch(error => { $("#view").innerHTML = '<div class="alert alert-error">' + esc(error.message) + '</div>'; });
      return;
    }
    if (view === "new-run" && state.productWorkflow) {
      state.view = view;
      setActiveNavigation(view);
      renderWizard();
      return;
    }
    legacySetView(view);
  };

  handleAction = async function (action, el) {
    if (action === "add-products" || action === "start-run") {
      state.productWorkflow = true;
      state.productImportDone = false;
      state.catalogName = "";
      state.inputType = "raw_catalog";
      state.autoDetectedType = "raw_catalog";
      state.inputTypeOverride = false;
      state.matchAnalysis = [];
      state.createdRun = null;
      state.productMedia = [];
      state.approvedMedia = [];
      state.currentStep = 1;
      state.sourceFile = null;
      state.sourceWorkbook = null;
      state.sourceRows = [];
      state.sourceHeaders = [];
      state.selectedTemplateIds = [];
      state.templateCache = {};
      state.mappings = {};
      state.exportBlob = null;
      return legacyHandleAction("start-run", el);
    }
    if (action === "next-destinations" && state.productWorkflow) {
      await legacyHandleAction(action, el);
      state.inputType = "raw_catalog";
      state.autoDetectedType = "raw_catalog";
      state.inputTypeOverride = true;
      renderWizard();
      return;
    }
    if (action === "next-mapping" && state.productWorkflow) {
      const sku = $("#sku-column");
      if (sku) state.skuColumn = sku.value === "" ? -1 : Number(sku.value);
      const images = $("#image-columns");
      if (images) state.imageColumns = [...images.selectedOptions].map(option => Number(option.value));
      const button = el;
      button.disabled = true;
      button.textContent = "Saving product records…";
      try {
        await importProductRows();
        state.currentStep = 4;
        state.productMediaPage = 0;
        renderWizard();
      } catch (error) {
        toast(error.message || "Product import failed.", true);
        button.disabled = false;
        button.textContent = "Review & export →";
      }
      return;
    }
    if (action === "image-next" && state.productWorkflow) {
      state.currentStep = 5;
      await loadApprovedMedia();
      renderWizard();
      return;
    }
    if (action === "approve-media") return reviewAssets([el.dataset.id], "approved");
    if (action === "reject-media") return reviewAssets([el.dataset.id], "rejected");
    if (action === "approve-originals") {
      const originals = (state.productMedia || []).filter(asset => asset.asset_type === "original" && asset.review_status === "pending_review");
      if (!originals.length) return;
      if (!confirm("Approve all " + originals.length + " original source images? This does not approve AI-generated versions.")) return;
      return reviewAssets(originals.map(asset => asset.id), "approved");
    }
    if (action === "generate-view") return generateView(el);
    if (action === "media-page-prev") { state.productMediaPage = Math.max(0,state.productMediaPage-1); renderWizard(); return; }
    if (action === "media-page-next") { state.productMediaPage += 1; renderWizard(); return; }
    if (action === "show-products") return setView("products");
    if (action === "open-product") return openProductDetail(el.dataset.id, el.dataset.listing);
    if (action === "open-media-studio") { $("#modal-root").innerHTML = ""; return setView("media-studio"); }
    if (action === "reset-product-filters") {
      state.productSearch = ""; state.productMarketFilter = ""; state.productStatusFilter = ""; state.productDateFilter = ""; state.productSortKey = "created_desc";
      return renderManageProducts();
    }
    return legacyHandleAction(action, el);
  };

  // The listing export can only insert approved media into columns deliberately configured on the template.
  const originalEditTemplate = editTemplate;
  editTemplate = function (id) {
    const template = state.templates.find(item => item.id === id);
    if (!template) return;
    const requirements = Array.isArray(template.config?.media_requirements) && template.config.media_requirements.length
      ? template.config.media_requirements : [{ key: "main", label: "Main image", column: "", required: true }];
    $("#modal-root").innerHTML = '<div class="modal-backdrop" data-action="close-modal"><div class="modal template-media-modal" role="dialog" aria-modal="true">' +
      '<div class="modal-head"><div><h2>Template & image slots</h2><p>' + esc(template.marketplace_label) + ' · ' + esc(template.category) + '</p></div><button class="modal-close" data-action="close-modal">×</button></div>' +
      '<form id="template-media-form"><div class="field"><label>Template name</label><input name="template_name" value="' + esc(template.template_name) + '" required></div>' +
      '<div class="form-row"><div class="field"><label>Category</label><input name="category" value="' + esc(template.category) + '" required></div><div class="field"><label>Worksheet</label><input name="sheet_name" value="' + esc(template.sheet_name || "") + '"></div></div>' +
      '<div class="form-row"><div class="field"><label>Header row</label><input name="header_row" type="number" min="1" max="100" value="' + Number(template.header_row || 1) + '"></div><div class="field"><label>First data row</label><input name="data_start_row" type="number" min="2" max="200" value="' + Number(template.data_start_row || 2) + '"></div></div>' +
      '<h3 class="section-title" style="margin:17px 0 8px">Image slot mapping</h3><p class="section-caption">Map each approved image view to the exact column name in this uploaded template. Required slots must be approved for every SKU before Catazo marks a listing ready to submit.</p>' +
      '<div class="field"><label>One slot per line: view key | label | template column | required (yes/no)</label><textarea name="media_requirements" rows="6">' + esc(requirements.map(item => [item.key || "main", item.label || item.key || "Main image", item.column || "", item.required === false ? "no" : "yes"].join(" | ")).join("\n")) + '</textarea><span class="field-hint">Example: main | Main image | Image URL 1 | yes</span></div>' +
      '<div class="alert alert-info">These slots are configured from your uploaded template and team rules. Catazo does not assume these are official marketplace rules until you verify them against the current marketplace specification.</div>' +
      '<div class="modal-footer"><button type="button" class="btn btn-secondary" data-action="close-modal">Cancel</button><button type="submit" class="btn btn-primary">Save template settings</button></div></form></div></div>';
    $("#template-media-form").addEventListener("submit", async event => {
      event.preventDefault();
      const form = new FormData(event.currentTarget);
      const rawSlots = String(form.get("media_requirements") || "").split(/\r?\n/).map(line => line.trim()).filter(Boolean);
      const slots = [];
      for (const line of rawSlots) {
        const parts = line.split("|").map(part => part.trim());
        if (!parts[0] || !parts[1] || !parts[2]) return toast("Each image slot needs a key, label and exact template column.", true);
        slots.push({ key: parts[0].toLowerCase().replace(/[^a-z0-9_-]/g,"_"), label: parts[1].slice(0,100), column: parts[2].slice(0,160), required: !/^no|false|0$/i.test(parts[3] || "yes") });
      }
      const config = { ...(template.config || {}), media_requirements: slots };
      try {
        const result = await api("/templates/" + id, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ template_name: form.get("template_name"), category: form.get("category"), sheet_name: form.get("sheet_name"), header_row: Number(form.get("header_row")), data_start_row: Number(form.get("data_start_row")), config })
        });
        const index = state.templates.findIndex(item => item.id === id);
        if (index >= 0) state.templates[index] = result.template;
        delete state.templateCache[id];
        $("#modal-root").innerHTML = "";
        renderTemplates();
        toast("Template settings and image slots saved.");
      } catch (error) { toast(error.message, true); }
    });
  };

  const legacyRenderTemplates = renderTemplates;
  renderTemplates = function () {
    legacyRenderTemplates();
  };

  renderOverview = function () {
    setActiveNavigation("overview");
    $("#view").innerHTML = '<div class="loading-state"><span class="spinner"></span> Loading workspace overview…</div>';
    loadProducts().then(rows => {
      const listings = rows || [];
      const totalProducts = new Set(listings.map(row => row.product_id)).size;
      const ready = listings.filter(row => row.listing_status === "Ready to Submit").length;
      const review = listings.filter(row => row.listing_status === "Image Review").length;
      const recent = listings.slice(0,8).map(row => '<tr><td><button class="product-name-link" data-action="open-product" data-id="' + esc(row.product_id) + '" data-listing="' + esc(row.listing_id) + '">' + esc(row.title || row.product_key) + '</button><small class="table-muted product-key">' + esc(row.product_key) + '</small></td><td>' + esc(row.marketplace_label || marketInfo(row.marketplace_key).label) + '</td><td><span class="pill ' + safeStatusClass(row.listing_status) + '">' + esc(listingStatusLabel(row.listing_status)) + '</span></td><td>' + fmtDate(row.updated_at) + '</td></tr>').join("");
      const configured = (state.templates || []).filter(item => item.active !== false).length;
      $("#view").innerHTML = '<div class="product-overview-head"><div><div class="eyebrow">PRODUCT OPERATIONS</div><h1 class="page-title">Overview</h1><p class="page-subtitle">A live view of product listings, image review and marketplace preparation.</p></div>' + (canProcess() ? '<button class="btn btn-primary" data-action="add-products">＋ Add Products</button>' : '') + '</div>' +
        '<div class="product-summary"><div><b>' + totalProducts.toLocaleString("en-IN") + '</b><small>Products</small></div><div><b>' + listings.length.toLocaleString("en-IN") + '</b><small>Marketplace listings</small></div><div><b>' + ready.toLocaleString("en-IN") + '</b><small>Ready to submit</small></div><div><b>' + review.toLocaleString("en-IN") + '</b><small>Image review</small></div></div>' +
        '<div class="overview-product-grid"><section class="panel products-panel"><div class="panel-pad"><div class="section-head"><div><h2 class="section-title">Recent product listings</h2><p class="section-caption">Product-level work across your configured marketplaces.</p></div><button class="small-link" data-action="show-products">Manage Products →</button></div>' +
        (recent ? '<div class="table-wrap"><table class="data-table product-table"><thead><tr><th>Product</th><th>Marketplace</th><th>Status</th><th>Updated</th></tr></thead><tbody>' + recent + '</tbody></table></div>' : '<div class="empty-state"><div class="empty-icon">▧</div><h3>No product listings yet</h3><p>Your existing catalog batches are preserved. Add a new product workbook to create product-level listings and image-review tasks.</p>' + (canProcess() ? '<button class="btn btn-primary" data-action="add-products">＋ Add your first products</button>' : '') + '</div>') +
        '</div></section><section class="panel panel-pad"><div class="section-head"><div><h2 class="section-title">Marketplace setup</h2><p class="section-caption">Templates configured for product preparation.</p></div></div><div class="profile-list">' + MARKETS.filter(m => hasMarketAccess(m.key)).map(m => { const count=(state.templates||[]).filter(t=>t.marketplace_key===m.key && t.active!==false).length; return '<div class="profile-row">' + marketLogo(m) + '<span class="profile-name"><b>' + esc(m.label) + '</b><small>' + (count ? count + ' category template(s)' : 'Add official template') + '</small></span><span class="profile-status ' + (count ? 'ready' : '') + '">' + (count ? 'Configured' : 'Setup needed') + '</span></div>'; }).join("") + '</div><div class="profile-foot">' + configured + ' active category templates · seller-account submission is not connected in this release.</div></section></div>';
    }).catch(error => { $("#view").innerHTML = '<div class="alert alert-error">' + esc(error.message) + '</div>'; });
  };

  // Standalone template validation remains available as a separate navigation utility.
  const navLabel = $('[data-view="templates"]');
  if (navLabel) navLabel.innerHTML = '<span class="nav-icon">▤</span>Marketplaces';
  document.addEventListener("change", function (event) {
    if (state.productWorkflow && event.target?.name === "catazo-input-type" && event.target.value === "marketplace_ready") {
      state.inputType = "raw_catalog";
      state.autoDetectedType = "raw_catalog";
      state.inputTypeOverride = true;
      toast("Add Products uses source-to-template conversion. Use Template Validation for an already formatted marketplace workbook.");
      renderWizard();
    }
  });
  document.addEventListener("input", function (event) {
    if (event.target?.id === "product-search") {
      state.productSearch = event.target.value;
    }
  });
})();