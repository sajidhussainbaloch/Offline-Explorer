(function () {
  "use strict";

  /* ── DOM refs ────────────────────────────────────────────────── */
  const form = document.getElementById("archive-form");
  const urlInput = document.getElementById("url-input");
  const depthInput = document.getElementById("depth-input");
  const pagesInput = document.getElementById("pages-input");
  const assetsInput = document.getElementById("assets-input");
  const fileTypesInput = document.getElementById("file-types-input");
  const excludeInput = document.getElementById("exclude-input");
  const unlimitedPages = document.getElementById("unlimited-pages");
  const unlimitedAssets = document.getElementById("unlimited-assets");
  const submitBtn = document.getElementById("submit-btn");
  const stopBtn = document.getElementById("stop-btn");
  const jobCard = document.getElementById("active-job");
  const jobTitle = document.getElementById("job-title");
  const jobUrl = document.getElementById("job-url");
  const pagesFill = document.getElementById("pages-fill");
  const assetsFill = document.getElementById("assets-fill");
  const pagesCount = document.getElementById("pages-count");
  const assetsCount = document.getElementById("assets-count");
  const jobSpeed = document.getElementById("job-speed");
  const jobEta = document.getElementById("job-eta");
  const jobDepth = document.getElementById("job-depth");
  const jobErrors = document.getElementById("job-errors");
  const jobStatusBadge = document.getElementById("job-status-badge");
  const statArchives = document.getElementById("stat-archives");
  const statPages = document.getElementById("stat-pages");
  const statSize = document.getElementById("stat-size");
  const archivesGrid = document.getElementById("archives-grid");
  const emptyState = document.getElementById("empty-state");
  const detailModal = document.getElementById("detail-modal");
  const modalTitle = document.getElementById("modal-title");
  const modalStats = document.getElementById("modal-stats");
  const modalPages = document.getElementById("modal-pages");
  const modalAssets = document.getElementById("modal-assets");
  const modalErrors = document.getElementById("modal-errors");
  const modalClose = document.getElementById("modal-close");
  const settingsBtn = document.getElementById("settings-btn");
  const settingsModal = document.getElementById("settings-modal");
  const settingsClose = document.getElementById("settings-close");
  const settingsCancel = document.getElementById("settings-cancel");
  const settingsSave = document.getElementById("settings-save");
  const setDepth = document.getElementById("set-depth");
  const setPages = document.getElementById("set-pages");
  const setAssets = document.getElementById("set-assets");
  const setConcurrency = document.getElementById("set-concurrency");
  const setExclude = document.getElementById("set-exclude");
  const toastContainer = document.getElementById("toast-container");

  let activeJob = null; // { archive_id, event_source }

  /* ── Unlimited toggles ───────────────────────────────────────── */
  unlimitedPages.addEventListener("change", function () {
    pagesInput.disabled = this.checked;
    pagesInput.value = this.checked ? "" : 50;
    pagesInput.placeholder = this.checked ? "Unlimited" : "";
  });
  unlimitedAssets.addEventListener("change", function () {
    assetsInput.disabled = this.checked;
    assetsInput.value = this.checked ? "" : 200;
    assetsInput.placeholder = this.checked ? "Unlimited" : "";
  });

  /* ── Toast ───────────────────────────────────────────────────── */
  function toast(message, type) {
    const el = document.createElement("div");
    el.className = "toast" + (type ? " " + type : "");
    el.textContent = message;
    toastContainer.appendChild(el);
    setTimeout(() => { el.remove(); }, 4000);
  }

  /* ── Formatting ──────────────────────────────────────────────── */
  function formatSize(bytes) {
    if (!bytes || bytes === 0) return "0 B";
    const units = ["B", "KB", "MB", "GB"];
    const i = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
    return (bytes / Math.pow(1024, i)).toFixed(i === 0 ? 0 : 1) + " " + units[i];
  }

  function timeAgo(ts) {
    if (!ts) return "";
    const sec = Math.floor((Date.now() / 1000) - ts);
    if (sec < 10) return "just now";
    if (sec < 60) return sec + "s ago";
    if (sec < 3600) return Math.floor(sec / 60) + "m ago";
    if (sec < 86400) return Math.floor(sec / 3600) + "h ago";
    return Math.floor(sec / 86400) + "d ago";
  }

  function escapeHtml(str) {
    const d = document.createElement("div");
    d.textContent = str;
    return d.innerHTML;
  }

  function faviconUrl(domain) {
    return "https://www.google.com/s2/favicons?domain=" + encodeURIComponent(domain) + "&sz=32";
  }

  /* ── Stats bar ───────────────────────────────────────────────── */
  function updateStats(archives) {
    const totalArchives = archives.length;
    const totalPages = archives.reduce((s, a) => s + (a.stats ? a.stats.pages_downloaded || 0 : 0), 0);
    const totalSize = archives.reduce((s, a) => s + (a.size || 0), 0);
    statArchives.textContent = totalArchives;
    statPages.textContent = totalPages;
    statSize.textContent = formatSize(totalSize);
  }

  /* ── Archives list ───────────────────────────────────────────── */
  async function loadArchives() {
    try {
      const res = await fetch("/api/archives");
      if (!res.ok) return;
      const items = await res.json();
      renderArchives(items);
      updateStats(items);
    } catch (e) {
      // silent
    }
  }

  function renderArchives(items) {
    if (!items.length) {
      archivesGrid.innerHTML = "";
      emptyState.classList.remove("hidden");
      return;
    }
    emptyState.classList.add("hidden");

    let html = "";
    for (const item of items) {
      let domain = item.domain;
      if (!domain) {
        try { domain = new URL(item.url).hostname; } catch { domain = item.id || "Unknown"; }
      }
      const stats = item.stats || {};
      const pages = stats.pages_downloaded || 0;
      const assets = stats.assets_downloaded || 0;
      const size = item.size || 0;
      const badge = statusBadge(item.status);

      html += `
        <div class="archive-card" data-id="${item.id}">
          <div class="archive-card-top">
            <img class="archive-favicon" src="${faviconUrl(domain)}" alt="" loading="lazy" onerror="this.style.display='none'">
            <span class="archive-domain">${escapeHtml(domain)}</span>
            ${badge}
          </div>
          <div class="archive-stats">
            <span>📄 ${pages} pages</span>
            <span>📎 ${assets} assets</span>
            <span>💾 ${formatSize(size)}</span>
          </div>
          <div class="archive-time">${timeAgo(item.created_at)}</div>
          <div class="archive-actions">
            <a href="/browse/${item.id}/" target="_blank" class="btn btn-browse">Browse</a>
            <button class="btn btn-outline details-btn" data-id="${item.id}">Details</button>
            <button class="btn btn-outline recrawl-btn" data-id="${item.id}">Re-crawl</button>
            <button class="btn btn-outline delete-btn" data-id="${item.id}" style="color:var(--danger);">Delete</button>
          </div>
        </div>`;
    }
    archivesGrid.innerHTML = html;

    // Wire buttons
    archivesGrid.querySelectorAll(".details-btn").forEach((b) => {
      b.addEventListener("click", () => showDetails(b.dataset.id));
    });
    archivesGrid.querySelectorAll(".recrawl-btn").forEach((b) => {
      b.addEventListener("click", () => recrawlArchive(b.dataset.id));
    });
    archivesGrid.querySelectorAll(".delete-btn").forEach((b) => {
      b.addEventListener("click", async () => {
        if (!confirm("Delete this archive?")) return;
        try {
          await fetch("/api/archive/" + b.dataset.id, { method: "DELETE" });
          toast("Archive deleted", "success");
          loadArchives();
        } catch {}
      });
    });
  }

  function statusBadge(status) {
    const labels = {
      complete: "Complete", running: "Running", error: "Error",
      stopped: "Stopped", stopping: "Stopping…", starting: "Starting",
    };
    return `<span class="status-badge status-${status}">${labels[status] || status}</span>`;
  }

  /* ── Detail modal ────────────────────────────────────────────── */
  async function showDetails(archiveId) {
    try {
      const res = await fetch("/api/archive/" + archiveId);
      if (!res.ok) return;
      const meta = await res.json();
      modalTitle.textContent = meta.domain || archiveId;

      const s = meta.stats || {};
      modalStats.innerHTML = `
        <div>Status: <strong>${meta.status}</strong></div>
        <div>Pages: <strong>${s.pages_downloaded || 0} / ${s.pages_found || 0}</strong></div>
        <div>Assets: <strong>${s.assets_downloaded || 0} / ${s.assets_found || 0}</strong></div>
        <div>Size: <strong>${formatSize(s.size_bytes || 0)}</strong></div>
        <div>Errors: <strong>${s.errors || 0}</strong></div>
        <div>Duration: <strong>${meta.crawl_duration_sec ? Math.round(meta.crawl_duration_sec) + 's' : '—'}</strong></div>
      `;

      const pages = meta.pages || [];
      modalPages.innerHTML = pages.length
        ? pages.slice(0, 100).map(p =>
            `<div style="padding:2px 0;display:flex;justify-content:space-between;gap:0.5rem;">
              <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(p.url)}</span>
              <span style="flex-shrink:0;color:var(--text-muted)">${formatSize(p.size || 0)}</span>
            </div>`
          ).join("") + (pages.length > 100 ? `<div class="text-muted mt-1">… and ${pages.length - 100} more</div>` : "")
        : '<span class="text-muted">No pages recorded</span>';

      const abt = meta.assets_by_type || {};
      modalAssets.innerHTML = Object.keys(abt).length
        ? Object.entries(abt).map(([k, v]) =>
            `<div style="display:flex;justify-content:space-between;padding:2px 0;">
              <span>${k}</span><span>${v}</span>
            </div>`
          ).join("")
        : '<span class="text-muted">No assets recorded</span>';

      const errs = meta.errors || [];
      modalErrors.innerHTML = errs.length
        ? errs.slice(0, 50).map(e =>
            `<div style="padding:2px 0;color:var(--danger);font-size:0.8rem;">
              ${escapeHtml(e.reason)} — ${escapeHtml(e.url)}
            </div>`
          ).join("") + (errs.length > 50 ? `<div class="text-muted mt-1">… and ${errs.length - 50} more</div>` : "")
        : '<span class="text-muted">No errors</span>';

      detailModal.classList.remove("hidden");
    } catch {}
  }

  /* ── Re-crawl ────────────────────────────────────────────────── */
  async function recrawlArchive(archiveId) {
    try {
      const res = await fetch("/api/archive/" + archiveId + "/recrawl", { method: "POST" });
      if (!res.ok) { toast("Failed to re-crawl", "error"); return; }
      const data = await res.json();
      toast("Re-crawl started: " + data.archive_id, "success");
      loadArchives();
    } catch { toast("Failed to re-crawl", "error"); }
  }

  /* ── Modal close ─────────────────────────────────────────────── */
  function closeDetail() { detailModal.classList.add("hidden"); }
  modalClose.addEventListener("click", closeDetail);
  detailModal.addEventListener("click", (e) => { if (e.target === detailModal) closeDetail(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDetail(); });

  /* ── Settings ────────────────────────────────────────────────── */
  async function openSettings() {
    try {
      const res = await fetch("/api/settings");
      const s = await res.json();
      setDepth.value = s.max_depth || 2;
      setPages.value = s.max_pages || 50;
      setAssets.value = s.max_assets || 200;
      setConcurrency.value = s.concurrency || 4;
      setExclude.value = (s.exclude_patterns || []).join(", ");
      settingsModal.classList.remove("hidden");
    } catch { toast("Failed to load settings", "error"); }
  }

  function closeSettings() { settingsModal.classList.add("hidden"); }
  settingsBtn.addEventListener("click", openSettings);
  settingsClose.addEventListener("click", closeSettings);
  settingsCancel.addEventListener("click", closeSettings);
  settingsModal.addEventListener("click", (e) => { if (e.target === settingsModal) closeSettings(); });

  settingsSave.addEventListener("click", async () => {
    const s = {
      max_depth: parseInt(setDepth.value) || 2,
      max_pages: parseInt(setPages.value) || 50,
      max_assets: parseInt(setAssets.value) || 200,
      concurrency: parseInt(setConcurrency.value) || 4,
      exclude_patterns: setExclude.value.split(",").map(x => x.trim()).filter(Boolean),
    };
    try {
      await fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(s),
      });
      toast("Settings saved", "success");
      closeSettings();
    } catch { toast("Failed to save settings", "error"); }
  });

  /* ── SSE progress ────────────────────────────────────────────── */
  function startProgressListener(archiveId) {
    showProgress({ status: "starting", pages_found: 0, pages_downloaded: 0, assets_found: 0, assets_downloaded: 0, current_url: "", current_depth: 0, depth_limit: "?", eta_seconds: null, speed_pages_per_min: null, errors_so_far: 0 });

    const source = new EventSource("/api/archive/" + archiveId + "/status");
    activeJob = { archive_id: archiveId, event_source: source };

    source.onmessage = function (e) {
      let data;
      try { data = JSON.parse(e.data); } catch { return; }
      showProgress(data);

      if (data.status === "complete" || data.status === "error" || data.status === "stopped") {
        source.close();
        activeJob = null;
        enableForm(true);
        loadArchives();
        if (data.status === "complete") toast("Archive complete!", "success");
        else if (data.status === "error") toast("Archive error: " + (data.message || ""), "error");
        else if (data.status === "stopped") toast("Archive stopped", "");
      }
    };

    source.onerror = function () {
      source.close();
      activeJob = null;
      enableForm(true);
      loadArchives();
    };
  }

  function showProgress(data) {
    jobCard.classList.remove("hidden");

    const statusLabels = {
      starting: "Starting…", running: "Archiving…", stopping: "Stopping…",
      stopped: "Stopped", complete: "Complete", error: "Error",
    };
    jobTitle.textContent = statusLabels[data.status] || data.status;
    jobUrl.textContent = data.current_url || "";

    const dl = data.pages_downloaded || 0;
    const df = data.pages_found || 0;
    const al = data.assets_downloaded || 0;
    const af = data.assets_found || 0;

    const pPct = df > 0 ? Math.min(100, Math.round((dl / df) * 100)) : 0;
    const aPct = af > 0 ? Math.min(100, Math.round((al / af) * 100)) : 0;
    pagesFill.style.width = pPct + "%";
    assetsFill.style.width = aPct + "%";
    pagesCount.textContent = dl + " / " + df;
    assetsCount.textContent = al + " / " + af;

    jobSpeed.textContent = "⚡ " + (data.speed_pages_per_min != null ? data.speed_pages_per_min + " pg/min" : "— pg/min");
    jobEta.textContent = "⏱ " + (data.eta_seconds != null ? Math.round(data.eta_seconds) + "s" : "—");
    jobDepth.textContent = "📏 Depth: " + (data.current_depth != null ? data.current_depth + "/" + data.depth_limit : "—");
    jobErrors.textContent = "⚠️ Errors: " + (data.errors_so_far || 0);

    // Update badge
    const s = data.status;
    jobStatusBadge.className = "status-badge status-" + (s === "running" || s === "starting" ? "running" : s);
    jobStatusBadge.textContent = statusLabels[s] || s;

    // Stop button visibility
    stopBtn.classList.toggle("hidden", s !== "running" && s !== "starting" && s !== "stopping");
    stopBtn.disabled = s === "stopping";
  }

  /* ── Stop button ─────────────────────────────────────────────── */
  stopBtn.addEventListener("click", async function () {
    if (!activeJob) return;
    try {
      const res = await fetch("/api/archive/" + activeJob.archive_id + "/stop", { method: "POST" });
      if (res.ok) {
        jobTitle.textContent = "Stopping…";
        stopBtn.disabled = true;
      } else {
        const err = await res.json().catch(() => ({}));
        toast(err.error || "Failed to stop", "error");
      }
    } catch { toast("Failed to send stop request", "error"); }
  });

  /* ── Form helpers ────────────────────────────────────────────── */
  function enableForm(enabled) {
    submitBtn.disabled = !enabled;
    urlInput.disabled = !enabled;
    depthInput.disabled = !enabled;
    pagesInput.disabled = !enabled || unlimitedPages.checked;
    assetsInput.disabled = !enabled || unlimitedAssets.checked;
    fileTypesInput.disabled = !enabled;
    excludeInput.disabled = !enabled;
    stopBtn.classList.toggle("hidden", enabled);
  }

  function readFormValues() {
    const url = urlInput.value.trim();
    const max_depth = parseInt(depthInput.value) || 2;
    let max_pages = unlimitedPages.checked ? -1 : (parseInt(pagesInput.value) || 50);
    let max_assets = unlimitedAssets.checked ? -1 : (parseInt(assetsInput.value) || 200);
    const file_types = fileTypesInput.value;
    const exclude = excludeInput.value.split(",").map(x => x.trim()).filter(Boolean);
    return { url, max_depth, max_pages, max_assets, file_types, exclude_patterns: exclude };
  }

  /* ── Form submit ─────────────────────────────────────────────── */
  form.addEventListener("submit", async function (e) {
    e.preventDefault();
    const values = readFormValues();
    if (!values.url) return;

    enableForm(false);
    jobCard.classList.add("hidden");

    if (activeJob) {
      activeJob.event_source.close();
      activeJob = null;
    }

    try {
      const res = await fetch("/api/archive", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(values),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || "Server error " + res.status);
      }
      const data = await res.json();
      toast("Archive started: " + data.archive_id, "success");
      startProgressListener(data.archive_id);
      urlInput.value = "";
    } catch (err) {
      toast(err.message, "error");
      enableForm(true);
    }
  });

  /* ── Init ────────────────────────────────────────────────────── */
  loadArchives();
})();
