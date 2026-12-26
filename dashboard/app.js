let activeScanId = null;
let pollHandle = null;
let miniCy = null;
let fullCy = null;
let allNodes = [];

const $ = (id) => document.getElementById(id);
const fmt = (value) => Number(value || 0).toLocaleString();
const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
}[ch]));
function toast(message) {
  const el = $("toast"); el.textContent = message; el.classList.add("show");
  setTimeout(() => el.classList.remove("show"), 2800);
}
async function api(url, options = {}) {
  const response = await fetch(url, {headers: {"Content-Type":"application/json"}, ...options});
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || "Request failed");
  return data;
}
function setView(view) {
  document.querySelectorAll(".content-view").forEach(el => el.classList.toggle("hidden", el.id !== view));
  document.querySelectorAll(".nav-item").forEach(el => el.classList.toggle("active", el.dataset.view === view));
  if (view === "graph-view" && activeScanId) loadGraph(true);
}
document.querySelectorAll("[data-view]").forEach(el => el.addEventListener("click", () => setView(el.dataset.view)));
document.querySelectorAll("[data-view-target]").forEach(el => el.addEventListener("click", () => setView(el.dataset.viewTarget)));
$("open-graph").addEventListener("click", () => setView("graph-view"));

$("scan-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const btn = $("start-btn"); btn.disabled = true;
  try {
    const subdomains = $("subdomains").value.split(",").map(x => x.trim()).filter(Boolean);
    const result = await api("/api/scans", {method:"POST", body:JSON.stringify({
      domain:$("domain").value.trim(), allowed_subdomains:subdomains,
      max_pages:Number($("max-pages").value), max_depth:Number($("max-depth").value),
      render_javascript:$("render-js").checked
    })});
    activeScanId = result.scan_id;
    $("active-scan").classList.remove("hidden");
    $("active-domain").textContent = $("domain").value;
    toast("Discovery scan started");
    await refreshAll();
    startPolling();
  } catch (error) { toast(error.message); }
  finally { btn.disabled = false; }
});
$("refresh-btn").addEventListener("click", refreshAll);
$("pause-btn").addEventListener("click", () => control("pause"));
$("resume-btn").addEventListener("click", () => control("resume"));
$("cancel-btn").addEventListener("click", () => control("cancel"));
$("fit-graph").addEventListener("click", () => { if (fullCy) fullCy.fit(undefined, 35); });
$("graph-filter").addEventListener("change", applyGraphFilter);
$("resource-filter").addEventListener("change", renderResources);
$("resource-search").addEventListener("input", renderResources);

async function control(action) {
  if (!activeScanId) return;
  try {
    await api(`/api/scans/${activeScanId}/${action}`, {method:"POST"});
    toast(`Scan ${action} requested`);
    await refreshAll();
  } catch (error) { toast(error.message); }
}
function startPolling() {
  if (pollHandle) clearInterval(pollHandle);
  pollHandle = setInterval(refreshAll, 1800);
}
async function refreshAll() {
  try {
    const scans = await api("/api/scans");
    renderHistory(scans);
    if (!activeScanId && scans.length) activeScanId = scans[0].id;
    if (activeScanId) {
      const scan = await api(`/api/scans/${activeScanId}`);
      renderScan(scan);
      await loadNodes();
      await loadEndpoints();
      await loadGraph(false);
      if (["completed","cancelled","failed","limit_reached"].includes(scan.status) && pollHandle) {
        clearInterval(pollHandle); pollHandle = null;
      }
    }
  } catch (error) { console.error(error); }
}
function renderHistory(scans) {
  $("scan-history").innerHTML = scans.length ? scans.map(scan =>
    `<button class="history-item ${scan.id === activeScanId ? "selected" : ""}" data-scan="${escapeHtml(scan.id)}">${escapeHtml(scan.seed_url)}<br><small>${escapeHtml(scan.status)}</small></button>`
  ).join("") : '<div class="empty-small">No scans yet</div>';
  document.querySelectorAll("[data-scan]").forEach(el => el.addEventListener("click", async () => {
    activeScanId = el.dataset.scan; $("active-scan").classList.remove("hidden"); startPolling(); await refreshAll();
  }));
}
function renderScan(scan) {
  $("active-scan").classList.toggle("hidden", !scan);
  $("active-status").textContent = scan.status.replaceAll("_"," ");
  $("active-domain").textContent = scan.seed_url;
  const queue = scan.queue || {};
  const done = Number(queue.done || 0) + Number(queue.error || 0);
  const total = done + Number(queue.pending || 0) + Number(queue.processing || 0);
  const percent = total ? Math.min(100, Math.round(done / total * 100)) : 0;
  $("progress-bar").style.width = percent + "%";
  $("progress-text").textContent = `${done} queue items processed · ${fmt(scan.errors)} errors`;
  $("progress-count").textContent = `${fmt(scan.pages)} pages`;
  $("stat-pages").textContent = fmt(scan.pages);
  $("stat-resources").textContent = fmt(scan.resources);
  $("stat-endpoints").textContent = fmt(scan.endpoints);
  $("stat-edges").textContent = fmt(scan.edges);
  const running = scan.status === "running" || scan.status === "queued";
  $("pause-btn").classList.toggle("hidden", !running);
  $("cancel-btn").classList.toggle("hidden", !running && scan.status !== "paused");
  $("resume-btn").classList.toggle("hidden", !["paused","queued","limit_reached"].includes(scan.status));
  $("graph-hint").textContent = `${fmt(scan.nodes)} nodes · ${fmt(scan.edges)} relationships`;
  $("export-links").innerHTML = ["json","csv","txt","html","markdown","graphml"].map(fmt =>
    `<a class="export-link" href="/api/export/${encodeURIComponent(activeScanId)}/${fmt}" download>${fmt.toUpperCase()}</a>`
  ).join("");
  $("summary-list").innerHTML = [
    ["Scan status",scan.status.replaceAll("_"," ")],["Total nodes",scan.nodes],["Pages",scan.pages],
    ["Resources",scan.resources],["API references",scan.endpoints],["HTML forms",scan.forms],
    ["Relationships",scan.edges],["Errors",scan.errors]
  ].map(([label,value]) => `<div class="summary-item"><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong></div>`).join("");
}
async function loadNodes() {
  if (!activeScanId) return;
  allNodes = await api(`/api/nodes/${activeScanId}`);
  renderResources();
  const pages = allNodes.filter(n => n.node_type === "page").slice(0,8);
  $("recent-pages").innerHTML = pages.length ? table(["TITLE","URL","STATUS"],pages.map(n =>
    [escapeHtml(n.title || "Untitled page"),`<a href="${escapeHtml(n.url)}" target="_blank" rel="noopener">${escapeHtml(n.url)}</a>`,escapeHtml(n.status_code || "—")]
  )) : '<div class="empty-state">No pages discovered yet.</div>';
}
function table(headers, rows) {
  return `<table class="data-table"><thead><tr>${headers.map(h=>`<th>${h}</th>`).join("")}</tr></thead><tbody>${rows.map(row=>`<tr>${row.map(cell=>`<td>${cell}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
}
function renderResources() {
  const kind = $("resource-filter").value;
  const query = $("resource-search").value.toLowerCase();
  const rows = allNodes.filter(n => (!kind || n.node_type === kind) &&
    (!query || n.url.toLowerCase().includes(query) || String(n.title || "").toLowerCase().includes(query))).slice(0,500);
  $("resource-table").innerHTML = rows.length ? table(["TYPE","RESOURCE","HOST","STATUS","SIZE"],rows.map(n=>[
    `<span class="type-pill">${escapeHtml(n.node_type)}</span>`,
    `<a href="${escapeHtml(n.url)}" target="_blank" rel="noopener">${escapeHtml(n.title || n.url)}</a>`,
    escapeHtml(n.hostname),escapeHtml(n.status_code || "—"),escapeHtml(n.size_bytes ? fmt(n.size_bytes)+" B" : "—")
  ])) : '<div class="empty-state">No matching resources.</div>';
}
async function loadEndpoints() {
  if (!activeScanId) return;
  const [endpoints, forms] = await Promise.all([
    api(`/api/endpoints/${activeScanId}`), api(`/api/forms/${activeScanId}`)
  ]);
  $("endpoint-table").innerHTML = endpoints.length ? table(["TYPE","REFERENCE","FOUND ON"],endpoints.map(row=>[
    `<span class="type-pill">${escapeHtml(row.endpoint_type)}</span>`,
    `<a href="${escapeHtml(row.url)}" target="_blank" rel="noopener">${escapeHtml(row.url)}</a>`,
    escapeHtml(row.source_url)
  ])) : '<div class="empty-state">No API references found.</div>';
  $("form-table").innerHTML = forms.length ? table(["METHOD","ACTION","SOURCE"],forms.map(row=>[
    escapeHtml(row.method),escapeHtml(row.action_url),escapeHtml(row.page_url)
  ])) : '<div class="empty-state">No HTML forms found.</div>';
}
async function loadGraph(full) {
  if (!activeScanId) return;
  try {
    const graph = await api(`/api/graph/${activeScanId}`);
    renderGraph(graph, false);
    if (full || document.getElementById("graph-view").classList.contains("hidden") === false) renderGraph(graph, true);
  } catch (error) { console.error(error); }
}
function renderGraph(graph, full) {
  const target = full ? $("full-graph") : $("mini-graph");
  if (!graph.nodes.length) return;
  if (!window.cytoscape) {
    target.innerHTML = '<div class="graph-empty"><strong>Graph renderer unavailable</strong><span>Check your internet connection to load the visualization library.</span></div>'; return;
  }
  target.innerHTML = "";
  const elements = [...graph.nodes,...graph.edges];
  const options = {
    container:target,elements,
    style:[
      {selector:"node",style:{"background-color":"#e4a768","label":full?"data(title)":"","font-size":9,"color":"#dce6ed","text-wrap":"ellipsis","text-max-width":120,"width":full?16:10,"height":full?16:10,"border-width":1,"border-color":"#0b1017"}},
      {selector:'node[type="page"]',style:{"background-color":"#5ed9c0"}},
      {selector:'node[type="javascript"]',style:{"background-color":"#6ca7ff"}},
      {selector:'node[type="css"]',style:{"background-color":"#9a91e8"}},
      {selector:'node[type="external_dependency"]',style:{"background-color":"#778694"}},
      {selector:'node[type="api_reference"]',style:{"background-color":"#e58c83"}},
      {selector:"edge",style:{"width":1,"line-color":"#3d5260","target-arrow-color":"#3d5260","target-arrow-shape":"triangle","curve-style":"bezier","arrow-scale":.7}},
      {selector:":selected",style:{"border-width":3,"border-color":"#f2f5f7"}}
    ],
    layout:{name:"cose",animate:false,idealEdgeLength:full?95:70,nodeRepulsion:full?4500:2200,fit:true,padding:30},
    userZoomingEnabled:true,userPanningEnabled:true
  };
  const cy = cytoscape(options);
  if (full) {
    if (fullCy) fullCy.destroy(); fullCy=cy;
    cy.on("tap","node",event=>{
      const n=event.target.data();
      const incoming=cy.incomers("edge").filter(e=>e.data("target")===n.id).length;
      const outgoing=cy.outgoers("edge").filter(e=>e.data("source")===n.id).length;
      $("node-details").innerHTML=`<strong>${escapeHtml(n.title || n.id)}</strong><br>${escapeHtml(n.type)} · ${escapeHtml(n.hostname)} · ${incoming} incoming · ${outgoing} outgoing connections`;
    });
    applyGraphFilter();
  } else { if(miniCy) miniCy.destroy(); miniCy=cy; }
}
function applyGraphFilter() {
  if (!fullCy) return;
  const type=$("graph-filter").value;
  fullCy.nodes().forEach(n=>n.style("display",!type || n.data("type")===type ? "element":"none"));
  fullCy.edges().forEach(e=>e.style("display",e.source().style("display")==="none" || e.target().style("display")==="none" ? "none":"element"));
}
refreshAll();
