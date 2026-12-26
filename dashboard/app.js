let activeScanId = null;
let pollHandle = null;
let refreshInProgress = false;
let lastGraphSignature = "";
let allNodes = [];

const $ = (id) => document.getElementById(id);
const fmt = (value) => Number(value || 0).toLocaleString();
const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
}[ch]));

function toast(message) {
  const el = $("toast");
  if (!el) return;
  el.textContent = message;
  el.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => el.classList.remove("show"), 2800);
}

async function api(url, options = {}) {
  const response = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || `Request failed (${response.status})`);
  return data;
}

function setView(view) {
  document.querySelectorAll(".content-view").forEach((el) => {
    el.classList.toggle("hidden", el.id !== view);
  });
  document.querySelectorAll(".nav-item").forEach((el) => {
    el.classList.toggle("active", el.dataset.view === view);
  });
  if (view === "graph-view" && activeScanId) loadGraph(true);
}

document.querySelectorAll("[data-view]").forEach((el) => {
  el.addEventListener("click", () => setView(el.dataset.view));
});
document.querySelectorAll("[data-view-target]").forEach((el) => {
  el.addEventListener("click", () => setView(el.dataset.viewTarget));
});
$("open-graph").addEventListener("click", () => setView("graph-view"));
$("refresh-btn").addEventListener("click", () => refreshAll(true));
$("pause-btn").addEventListener("click", () => control("pause"));
$("resume-btn").addEventListener("click", () => control("resume"));
$("cancel-btn").addEventListener("click", () => control("cancel"));
$("resource-filter").addEventListener("change", renderResources);
$("resource-search").addEventListener("input", renderResources);

$("scan-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = $("start-btn");
  button.disabled = true;
  try {
    const subdomains = $("subdomains").value.split(",").map((value) => value.trim()).filter(Boolean);
    const result = await api("/api/scans", {
      method: "POST",
      body: JSON.stringify({
        domain: $("domain").value.trim(),
        allowed_subdomains: subdomains,
        max_pages: Number($("max-pages").value),
        max_depth: Number($("max-depth").value),
        render_javascript: $("render-js").checked
      })
    });
    activeScanId = result.scan_id;
    lastGraphSignature = "";
    $("active-scan").classList.remove("hidden");
    toast("Discovery scan started");
    await refreshAll(true);
    startPolling();
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
  }
});

async function control(action) {
  if (!activeScanId) return;
  try {
    await api(`/api/scans/${encodeURIComponent(activeScanId)}/${action}`, { method: "POST" });
    toast(`Scan ${action} requested`);
    await refreshAll(true);
  } catch (error) {
    toast(error.message);
  }
}

function startPolling() {
  if (pollHandle) clearInterval(pollHandle);
  pollHandle = setInterval(() => refreshAll(false), 2200);
}

async function refreshAll(force = false) {
  if (refreshInProgress) return;
  refreshInProgress = true;
  try {
    const scans = await api("/api/scans");
    renderHistory(scans);
    if (!activeScanId && scans.length) {
      activeScanId = scans[0].id;
      lastGraphSignature = "";
    }
    if (!activeScanId) {
      renderNoScan();
      return;
    }

    const scan = await api(`/api/scans/${encodeURIComponent(activeScanId)}`);
    renderScan(scan);
    await Promise.all([loadNodes(), loadEndpoints()]);
    await loadGraph(force);

    if (["completed", "cancelled", "failed", "limit_reached"].includes(scan.status) && pollHandle) {
      clearInterval(pollHandle);
      pollHandle = null;
    } else if (scan.status === "running" || scan.status === "queued") {
      startPollingIfNeeded();
    }
  } catch (error) {
    console.error("Dashboard refresh failed:", error);
  } finally {
    refreshInProgress = false;
  }
}

function startPollingIfNeeded() {
  if (!pollHandle) startPolling();
}

function renderNoScan() {
  ["stat-pages", "stat-resources", "stat-endpoints", "stat-edges"].forEach((id) => {
    $(id).textContent = "—";
  });
  $("active-scan").classList.add("hidden");
  $("graph-hint").textContent = "Waiting for a discovery scan";
  $("export-links").innerHTML = '<span class="export-empty">Available after the first scan</span>';
}

function scanLabel(scan) {
  try {
    return new URL(scan.seed_url).hostname;
  } catch {
    return scan.seed_url || "Website scan";
  }
}

function renderHistory(scans) {
  $("history-count").textContent = fmt(scans.length);
  $("scan-history").innerHTML = scans.length ? scans.map((scan) => {
    const label = escapeHtml(scanLabel(scan));
    const status = escapeHtml(String(scan.status || "unknown").replaceAll("_", " "));
    const selected = scan.id === activeScanId ? "selected" : "";
    return `<button class="history-item ${selected}" data-scan="${escapeHtml(scan.id)}" type="button"><strong>${label}</strong><small>${status}</small></button>`;
  }).join("") : '<div class="empty-small">Your scans will appear here.</div>';

  document.querySelectorAll("[data-scan]").forEach((button) => {
    button.addEventListener("click", async () => {
      const nextId = button.dataset.scan;
      if (nextId !== activeScanId) {
        activeScanId = nextId;
        lastGraphSignature = "";
        if (window.SiteGraphDiagram) window.SiteGraphDiagram.selectScan(nextId);
      }
      await refreshAll(true);
      const selected = await api(`/api/scans/${encodeURIComponent(nextId)}`).catch(() => null);
      if (selected && ["running", "queued"].includes(selected.status)) startPolling();
      else if (pollHandle) { clearInterval(pollHandle); pollHandle = null; }
    });
  });
}

function renderScan(scan) {
  $("active-scan").classList.remove("hidden");
  $("active-status").textContent = String(scan.status || "unknown").replaceAll("_", " ");
  $("active-domain").textContent = scan.seed_url || "";
  const queue = scan.queue || {};
  const done = Number(queue.done || 0) + Number(queue.error || 0);
  const total = done + Number(queue.pending || 0) + Number(queue.processing || 0);
  const percent = total ? Math.min(100, Math.round((done / total) * 100)) : 0;
  $("progress-bar").style.width = percent + "%";
  $("progress-text").textContent = `${fmt(done)} queue items processed · ${fmt(scan.errors)} errors`;
  $("progress-count").textContent = `${fmt(scan.pages)} pages`;

  $("stat-pages").textContent = fmt(scan.pages);
  $("stat-resources").textContent = fmt(scan.resources);
  $("stat-endpoints").textContent = fmt(scan.endpoints);
  $("stat-edges").textContent = fmt(scan.edges);

  const running = scan.status === "running" || scan.status === "queued";
  $("pause-btn").classList.toggle("hidden", !running);
  $("cancel-btn").classList.toggle("hidden", !running && scan.status !== "paused");
  $("resume-btn").classList.toggle("hidden", !["paused", "queued", "limit_reached"].includes(scan.status));

  $("graph-hint").textContent = `${fmt(scan.nodes)} nodes · ${fmt(scan.edges)} relationships`;
  $("export-links").innerHTML = ["json", "csv", "txt", "html", "markdown", "graphml"].map((format) =>
    `<a class="export-link" href="/api/export/${encodeURIComponent(activeScanId)}/${format}" download>${format.toUpperCase()}</a>`
  ).join("");

  $("summary-list").innerHTML = [
    ["Scan status", String(scan.status || "").replaceAll("_", " ")],
    ["Total nodes", scan.nodes],
    ["Pages", scan.pages],
    ["Resources", scan.resources],
    ["API references", scan.endpoints],
    ["HTML forms", scan.forms],
    ["Relationships", scan.edges],
    ["Errors", scan.errors]
  ].map(([label, value]) =>
    `<div class="summary-item"><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong></div>`
  ).join("");
}

async function loadNodes() {
  if (!activeScanId) return;
  allNodes = await api(`/api/nodes/${encodeURIComponent(activeScanId)}`);
  renderResources();
  const pages = allNodes.filter((node) => node.node_type === "page").slice(0, 8);
  $("recent-pages").innerHTML = pages.length ? table(["TITLE", "URL", "STATUS"], pages.map((node) => [
    escapeHtml(node.title || "Untitled page"),
    `<a href="${escapeHtml(node.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(node.url)}</a>`,
    escapeHtml(node.status_code || "—")
  ])) : '<div class="empty-state">No pages discovered yet.</div>';
}

function table(headers, rows) {
  return `<table class="data-table"><thead><tr>${headers.map((header) => `<th>${header}</th>`).join("")}</tr></thead><tbody>${rows.map((row) => `<tr>${row.map((cell) => `<td>${cell}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
}

function renderResources() {
  const kind = $("resource-filter").value;
  const query = $("resource-search").value.toLowerCase();
  const rows = allNodes.filter((node) =>
    (!kind || node.node_type === kind) &&
    (!query || String(node.url || "").toLowerCase().includes(query) ||
      String(node.title || "").toLowerCase().includes(query))
  ).slice(0, 500);

  $("resource-table").innerHTML = rows.length ? table(["TYPE", "RESOURCE", "HOST", "STATUS", "SIZE"], rows.map((node) => [
    `<span class="type-pill">${escapeHtml(node.node_type)}</span>`,
    `<a href="${escapeHtml(node.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(node.title || node.url)}</a>`,
    escapeHtml(node.hostname),
    escapeHtml(node.status_code || "—"),
    escapeHtml(node.size_bytes ? `${fmt(node.size_bytes)} B` : "—")
  ])) : '<div class="empty-state">No matching resources.</div>';
}

async function loadEndpoints() {
  if (!activeScanId) return;
  const scanId = encodeURIComponent(activeScanId);
  const [endpoints, forms] = await Promise.all([
    api(`/api/endpoints/${scanId}`),
    api(`/api/forms/${scanId}`)
  ]);
  $("endpoint-table").innerHTML = endpoints.length ? table(["TYPE", "REFERENCE", "FOUND ON"], endpoints.map((row) => [
    `<span class="type-pill">${escapeHtml(row.endpoint_type)}</span>`,
    `<a href="${escapeHtml(row.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(row.url)}</a>`,
    escapeHtml(row.source_url)
  ])) : '<div class="empty-state">No API references found.</div>';

  $("form-table").innerHTML = forms.length ? table(["METHOD", "ACTION", "SOURCE"], forms.map((row) => [
    escapeHtml(row.method),
    escapeHtml(row.action_url),
    escapeHtml(row.page_url)
  ])) : '<div class="empty-state">No HTML forms found.</div>';
}

async function loadGraph(force = false) {
  if (!activeScanId) return;
  try {
    const graph = await api(`/api/graph/${encodeURIComponent(activeScanId)}`);
    const signature = JSON.stringify(graph);
    renderMiniGraph(graph);

    if (force || signature !== lastGraphSignature) {
      lastGraphSignature = signature;
      if (window.SiteGraphDiagram) {
        window.SiteGraphDiagram.render(graph, activeScanId);
      } else {
        window.siteGraphPendingGraph = { graph, scanId: activeScanId };
      }
    }
  } catch (error) {
    console.error("Could not load architecture data:", error);
  }
}

function shortNodeLabel(node) {
  const data = node.data || {};
  const title = data.title || data.id || "Resource";
  try {
    const url = new URL(data.id);
    return title.length > 32 ? `${url.hostname}${url.pathname.slice(0, 18)}…` : title;
  } catch {
    return String(title).slice(0, 34);
  }
}

function renderMiniGraph(graph) {
  const nodes = graph.nodes || [];
  if (!nodes.length) {
    $("mini-graph").innerHTML = '<div class="graph-empty"><div class="empty-orbit">◎</div><strong>No resources discovered yet</strong><span>As the crawl finds pages and assets, the architecture preview will appear here.</span></div>';
    return;
  }

  const columns = [
    { title: "Pages", types: ["page"], cls: "page", color: "var(--teal)" },
    { title: "Code", types: ["javascript"], cls: "javascript", color: "var(--blue)" },
    { title: "Styles", types: ["css"], cls: "css", color: "var(--violet)" },
    { title: "Assets & external", types: ["image", "font", "document", "media", "external_dependency", "api_reference"], cls: "asset", color: "var(--orange)" }
  ];
  const groups = columns.map((column) => {
    const matches = nodes.filter((node) => column.types.includes(node.data?.type));
    return `<div class="mini-preview-column"><div class="mini-column-title"><i style="background:${column.color}"></i>${column.title}<span>${matches.length}</span></div>${matches.slice(0, 3).map((node) => `<div class="mini-node ${column.cls}" title="${escapeHtml(node.data?.id)}">${escapeHtml(shortNodeLabel(node))}</div>`).join("")}${matches.length > 3 ? `<div class="mini-more">+${matches.length - 3} more</div>` : ""}</div>`;
  });
  $("mini-graph").innerHTML = `<div class="mini-preview">${groups.join("")}</div>`;
}

window.SiteGraphDashboard = { toast, getActiveScanId: () => activeScanId };
refreshAll();
