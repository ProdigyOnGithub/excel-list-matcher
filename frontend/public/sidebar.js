/* Catazo shared sidebar: the single source of truth for navigation markup. */
(function () {
  const host = document.getElementById("app-sidebar");
  if (!host) return;

  host.innerHTML = `
    <a class="brand" href="/" aria-label="Catazo home">
      <span class="brand-mark" aria-hidden="true"><svg viewBox="0 0 40 40"><path d="M31 9.5A16.5 16.5 0 1 0 31 30.5L24.8 25a8.3 8.3 0 1 1 0-10z" fill="currentColor"/><path d="M25.5 7.5 35 7v9.5l-9.5-9z" fill="#8B9276"/><path d="M8 31.5 17.5 32v-9.5l-9.5 9z" fill="#8B9276"/></svg></span>
      <span class="brand-copy"><strong>Catazo</strong></span>
    </a>

    <div class="nav-label nav-label-top">WORKSPACE</div>
    <nav class="side-nav" aria-label="Workspace navigation">
      <button class="nav-item active" type="button" data-view="overview" aria-current="page"><span class="nav-icon">▦</span>Overview</button>
      <button class="nav-item" type="button" data-view="history"><span class="nav-icon">▧</span>Manage Catalogs</button>
      <button class="nav-item" type="button" data-view="validation"><span class="nav-icon">✓</span>Template Validation</button>

      <div class="nav-label nav-label-spaced">CATALOG OPERATIONS</div>
      <button class="nav-item" type="button" data-view="media-studio"><span class="nav-icon">✧</span>Media Studio</button>
      <button class="nav-item" type="button" data-view="templates"><span class="nav-icon">▤</span>Marketplaces</button>

      <div class="nav-label nav-label-spaced">WORKSPACE ADMIN</div>
      <button class="nav-item" type="button" data-view="billing"><span class="nav-icon">◈</span>Billing &amp; Usage</button>

      <div class="nav-label nav-label-spaced" id="team-label">TEAM</div>
      <button class="nav-item" type="button" data-view="team" id="team-nav"><span class="nav-icon">♧</span>Team &amp; Access</button>
      <button class="nav-item" type="button" data-view="activity" id="activity-nav"><span class="nav-icon">☷</span>Activity log</button>
    </nav>

    <div class="sidebar-platform" id="platform-admin-group" hidden>
      <div class="nav-label" id="platform-admin-label">PLATFORM</div>
      <button class="nav-item" type="button" data-view="platform-admin" id="platform-admin-nav"><span class="nav-icon">◈</span>Platform Admin</button>
      <button class="nav-item" type="button" data-view="platform-plans" id="platform-plans-nav"><span class="nav-icon">▤</span>Plans &amp; Billing</button>
    </div>

    <div class="sidebar-bottom">
      <div class="version-line"><span class="status-dot" aria-hidden="true"></span><span class="version-copy">Catazo workspace</span><span>v2.0</span></div>
    </div>
  `;

  function setAccess(access = {}) {
    const teamAdmin = access.teamAdmin === true;
    const platformAdmin = access.platformAdmin === true;
    const teamLabel = host.querySelector("#team-label");
    const teamNav = host.querySelector("#team-nav");
    const activityNav = host.querySelector("#activity-nav");
    const platformGroup = host.querySelector("#platform-admin-group");
    const platformLabel = host.querySelector("#platform-admin-label");
    const platformNav = host.querySelector("#platform-admin-nav");
    const platformPlansNav = host.querySelector("#platform-plans-nav");

    if (teamLabel) teamLabel.hidden = !teamAdmin;
    if (teamNav) teamNav.hidden = !teamAdmin;
    if (activityNav) activityNav.hidden = !teamAdmin;
    if (platformGroup) platformGroup.hidden = !platformAdmin;
    if (platformLabel) platformLabel.hidden = !platformAdmin;
    if (platformNav) platformNav.hidden = !platformAdmin;
    if (platformPlansNav) platformPlansNav.hidden = !platformAdmin;
  }

  function setActive(view) {
    host.querySelectorAll(".nav-item[data-view]").forEach(button => {
      const active = button.dataset.view === view;
      button.classList.toggle("active", active);
      if (active) button.setAttribute("aria-current", "page");
      else button.removeAttribute("aria-current");
    });
  }

  window.CatazoSidebar = { setAccess, setActive };
})();
