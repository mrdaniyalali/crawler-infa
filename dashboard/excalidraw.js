const $ = (id) => document.getElementById(id);
const COLORS = {
  page: { backgroundColor: "#173a35", strokeColor: "#69d8c1" },
  javascript: { backgroundColor: "#1b3048", strokeColor: "#83b6ff" },
  css: { backgroundColor: "#302b4a", strokeColor: "#b3a4ff" },
  image: { backgroundColor: "#403321", strokeColor: "#edb16e" },
  font: { backgroundColor: "#403321", strokeColor: "#edb16e" },
  document: { backgroundColor: "#403321", strokeColor: "#edb16e" },
  media: { backgroundColor: "#403321", strokeColor: "#edb16e" },
  api_reference: { backgroundColor: "#432b34", strokeColor: "#e58b91" },
  external_dependency: { backgroundColor: "#253441", strokeColor: "#9aabb7" },
  other: { backgroundColor: "#253441", strokeColor: "#9aabb7" }
};
const NODE_WIDTH = 270;
const NODE_HEIGHT = 108;
const COLUMN_GAP = 350;
const ROW_GAP = 154;
const MAX_NODES = 140;
const MAX_EDGES = 220;

let React;
let ReactDOM;
let ExcalidrawLib;
let root;
let editor = null;
let pendingEditorScene = null;
let activeScanId = null;
let lastGraph = null;
let lastGraphSignature = "";
let sceneInitialized = false;
let hasCustomEdits = false;
let suppressChanges = false;
let nodeMetadata = new Map();
let saveTimer = null;

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[ch]));
}

function notify(message) {
  if (window.SiteGraphDashboard?.toast) window.SiteGraphDashboard.toast(message);
}

function setCanvasStatus(message) {
  const status = $("canvas-status");
  if (status) status.textContent = message;
}

function sceneStorageKey(scanId = activeScanId) {
  return `sitegraph:excalidraw:${scanId || "unsaved"}`;
}

function currentScene() {
  if (!editor) return null;
  return {
    type: "excalidraw",
    version: 2,
    source: "SiteGraph Intelligence",
    elements: editor.getSceneElements(),
    appState: editor.getAppState(),
    files: editor.getFiles()
  };
}

function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

function setDetailsEmpty(message = "Select a discovered node to inspect its details.") {
  $("node-details").innerHTML = `<span class="details-kicker">SELECTION</span><strong>Nothing selected</strong><span>${escapeHtml(message)}</span>`;
}

function rebuildNodeMetadata(elements) {
  nodeMetadata = new Map();
  (elements || []).forEach((element) => {
    const node = element.customData?.siteGraphNode;
    if (node && element.id) nodeMetadata.set(element.id, { data: node });
  });
}

function showNodeDetails(elements, appState) {
  const selectedIds = Object.keys(appState?.selectedElementIds || {}).filter((id) => appState.selectedElementIds[id]);
  if (!selectedIds.length) {
    setDetailsEmpty();
    return;
  }
  const selectedNode = selectedIds.map((id) => nodeMetadata.get(id)).find(Boolean);
  if (!selectedNode) {
    setDetailsEmpty("This is a drawing element or annotation, not a crawler resource.");
    return;
  }
  const data = selectedNode.data || {};
  const url = data.id || "";
  const incoming = (lastGraph?.edges || []).filter((edge) => edge.data?.target === url).length;
  const outgoing = (lastGraph?.edges || []).filter((edge) => edge.data?.source === url).length;
  $("node-details").innerHTML = `
    <span class="details-kicker">SELECTED NODE</span>
    <strong title="${escapeHtml(data.title || url)}">${escapeHtml(data.title || url)}</strong>
    <span>${escapeHtml(data.type || "resource")} · ${escapeHtml(data.hostname || "")} · ${incoming} incoming · ${outgoing} outgoing · ${escapeHtml(data.status_code || "status unknown")}</span>`;
}

function persistScene(showMessage = false) {
  const scene = currentScene();
  if (!scene || !activeScanId) return;
  try {
    localStorage.setItem(sceneStorageKey(), JSON.stringify({
      ...scene,
      siteGraphMeta: {
        scanId: activeScanId,
        savedAt: new Date().toISOString(),
        graphSignature: lastGraphSignature
      }
    }));
    if (showMessage) notify("Diagram saved in this browser");
  } catch (error) {
    console.warn("Could not save the diagram locally:", error);
    if (showMessage) notify("Browser storage is full; export the scene file instead");
  }
}

function scheduleSave() {
  if (suppressChanges || !sceneInitialized || !activeScanId) return;
  hasCustomEdits = true;
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => persistScene(false), 650);
}

function onEditorChange(elements, appState) {
  if (suppressChanges) return;
  showNodeDetails(elements, appState);
  scheduleSave();
}

function getColumn(type) {
  if (type === "page") return 0;
  if (type === "javascript") return 1;
  if (type === "css") return 2;
  if (["image", "font", "document", "media"].includes(type)) return 3;
  if (["api_reference", "external_dependency"].includes(type)) return 4;
  return 5;
}

function nodeTitle(data) {
  const title = String(data.title || "").trim();
  if (title) return title.length > 54 ? title.slice(0, 51) + "…" : title;
  try {
    const parsed = new URL(data.id);
    const path = parsed.pathname === "/" ? "" : parsed.pathname;
    const label = parsed.hostname + path;
    return label.length > 54 ? label.slice(0, 51) + "…" : label;
  } catch {
    return String(data.id || "Resource").slice(0, 54);
  }
}

function buildScene(graph) {
  const sourceNodes = (graph.nodes || []).slice(0, MAX_NODES);
  const sourceIds = new Set(sourceNodes.map((node) => node.data?.id));
  const byColumn = new Map();
  sourceNodes.forEach((node) => {
    const column = getColumn(node.data?.type || "other");
    if (!byColumn.has(column)) byColumn.set(column, []);
    byColumn.get(column).push(node);
  });

  const columnTitles = ["PAGES", "JAVASCRIPT", "STYLESHEETS", "ASSETS", "INTERFACES", "OTHER"];
  const skeletons = [{
    type: "text", x: 55, y: 18,
    text: "SITEGRAPH  /  WEBSITE ARCHITECTURE",
    fontSize: 22, strokeColor: "#dce8ed"
  }, {
    type: "text", x: 57, y: 52,
    text: `${sourceNodes.length} nodes shown · ${(graph.edges || []).length} observed relationships · generated from crawl data`,
    fontSize: 12, strokeColor: "#8fa2ad"
  }];

  nodeMetadata = new Map();
  const positionByUrl = new Map();
  const skeletonIdByUrl = new Map();

  for (let column = 0; column < columnTitles.length; column += 1) {
    const x = 55 + column * COLUMN_GAP;
    skeletons.push({
      type: "text", x, y: 84,
      text: columnTitles[column],
      fontSize: 13, strokeColor: "#91a9b5"
    });

    const items = byColumn.get(column) || [];
    items.sort((a, b) => {
      const hostCompare = String(a.data?.hostname || "").localeCompare(String(b.data?.hostname || ""));
      return hostCompare || String(a.data?.id || "").localeCompare(String(b.data?.id || ""));
    });

    items.forEach((node, row) => {
      const data = node.data || {};
      const url = data.id;
      const elementId = `sg-node-${sourceNodes.indexOf(node)}`;
      const xPos = x;
      const yPos = 112 + row * ROW_GAP;
      const palette = COLORS[data.type] || COLORS.other;
      const caption = `${nodeTitle(data)}\n${String(data.type || "resource").replaceAll("_", " ")} · ${data.hostname || "unknown host"}`;
      skeletonIdByUrl.set(url, elementId);
      positionByUrl.set(url, { x: xPos, y: yPos });
      skeletons.push({
        type: "rectangle",
        id: elementId,
        x: xPos,
        y: yPos,
        width: NODE_WIDTH,
        height: NODE_HEIGHT,
        backgroundColor: palette.backgroundColor,
        strokeColor: palette.strokeColor,
        strokeWidth: 1.6,
        fillStyle: "solid",
        roughness: 1,
        customData: {
          siteGraphNode: {
            id: data.id,
            type: data.type,
            title: data.title,
            hostname: data.hostname,
            status_code: data.status_code
          }
        },
        label: {
          text: caption,
          fontSize: 14,
          strokeColor: "#e5eef2",
          textAlign: "center",
          verticalAlign: "middle"
        }
      });
      nodeMetadata.set(elementId, node);
    });
  }

  const edges = (graph.edges || []).filter((edge) => {
    const data = edge.data || {};
    return sourceIds.has(data.source) && sourceIds.has(data.target);
  }).slice(0, MAX_EDGES);

  edges.forEach((edge) => {
    const data = edge.data || {};
    const sourceId = skeletonIdByUrl.get(data.source);
    const targetId = skeletonIdByUrl.get(data.target);
    if (!sourceId || !targetId) return;
    const source = positionByUrl.get(data.source);
    const target = positionByUrl.get(data.target);
    const dx = target.x - source.x;
    const dy = target.y - source.y;
    skeletons.push({
      type: "arrow",
      x: source.x + NODE_WIDTH / 2,
      y: source.y + NODE_HEIGHT / 2,
      width: dx || 1,
      height: dy || 1,
      strokeColor: "#728896",
      strokeWidth: 1,
      roughness: 1,
      endArrowhead: "triangle",
      start: { id: sourceId },
      end: { id: targetId }
    });
  });

  if ((graph.nodes || []).length > MAX_NODES || (graph.edges || []).length > MAX_EDGES) {
    const maxRows = Math.max(1, ...Array.from(byColumn.values()).map((items) => items.length));
    skeletons.push({
      type: "text",
      x: 58,
      y: 130 + maxRows * ROW_GAP,
      text: `Canvas limit reached. Showing up to ${MAX_NODES} nodes and ${MAX_EDGES} relationships. Full data remains available in the resource inventory and exports.`,
      fontSize: 12,
      strokeColor: "#e8b77a"
    });
  }

  return ExcalidrawLib.convertToExcalidrawElements(skeletons, { regenerateIds: false });
}

function updateScene(elements, { custom = false, appState = null, files = {} } = {}) {
  if (!editor) {
    pendingEditorScene = { elements, custom, appState, files };
    return;
  }
  suppressChanges = true;
  rebuildNodeMetadata(elements);
  editor.updateScene({
    elements,
    appState: {
      viewBackgroundColor: "#101820",
      ...(appState || {})
    },
    files
  });
  if (elements.length && typeof editor.scrollToContent === "function") {
    editor.scrollToContent(elements);
  }
  setTimeout(() => {
    suppressChanges = false;
    sceneInitialized = true;
    hasCustomEdits = custom;
    setCanvasStatus(custom
      ? "Saved scene loaded · edits are preserved"
      : `Generated from scan · ${elements.length} drawing elements`);
  }, 180);
}

function loadSavedScene(scanId) {
  try {
    const raw = localStorage.getItem(sceneStorageKey(scanId));
    if (!raw) return false;
    const scene = JSON.parse(raw);
    if (!Array.isArray(scene.elements)) return false;
    updateScene(scene.elements, {
      custom: true,
      appState: scene.appState || {},
      files: scene.files || {}
    });
    return true;
  } catch (error) {
    console.warn("Saved diagram could not be restored:", error);
    return false;
  }
}

function rebuildDiagram() {
  if (!lastGraph || !editor) {
    notify("Run a scan before building the architecture diagram");
    return;
  }
  if (hasCustomEdits && !window.confirm("Rebuild the canvas from scan data? Your current diagram edits will be replaced.")) {
    return;
  }
  const elements = buildScene(lastGraph);
  sceneInitialized = false;
  hasCustomEdits = false;
  if (activeScanId) localStorage.removeItem(sceneStorageKey());
  updateScene(elements, { custom: false });
  notify("Architecture diagram rebuilt from scan data");
}

function renderGraph(graph, scanId) {
  if (!graph || !scanId) return;
  const changedScan = activeScanId !== scanId;
  if (changedScan) {
    activeScanId = scanId;
    lastGraphSignature = "";
    sceneInitialized = false;
    hasCustomEdits = false;
  }
  lastGraph = graph;
  const signature = JSON.stringify(graph);
  if (signature === lastGraphSignature && sceneInitialized) return;
  lastGraphSignature = signature;

  if (!editor) {
    pendingEditorScene = { graph, scanId };
    return;
  }

  if (!sceneInitialized) {
    if (!loadSavedScene(scanId)) {
      updateScene(buildScene(graph), { custom: false });
    }
    return;
  }

  if (hasCustomEdits) {
    setCanvasStatus(`Scan updated · ${graph.nodes?.length || 0} nodes available · rebuild to refresh the canvas`);
    return;
  }
  updateScene(buildScene(graph), { custom: false });
}

function selectScan(scanId) {
  activeScanId = scanId;
  lastGraphSignature = "";
  sceneInitialized = false;
  hasCustomEdits = false;
  nodeMetadata = new Map();
  suppressChanges = true;
  if (editor) {
    editor.updateScene({ elements: [], appState: { viewBackgroundColor: "#101820" }, files: {} });
  }
  setTimeout(() => { suppressChanges = false; }, 180);
  setDetailsEmpty();
  setCanvasStatus("Loading saved diagram for selected scan…");
}

function saveScene() {
  if (!editor || !activeScanId) {
    notify("There is no active scan to save");
    return;
  }
  persistScene(true);
}

function exportScene() {
  const scene = currentScene();
  if (!scene) return;
  const blob = new Blob([JSON.stringify(scene, null, 2)], { type: "application/json" });
  downloadBlob(blob, `sitegraph-${activeScanId || "diagram"}.excalidraw`);
}

async function exportSvg() {
  if (!editor) return;
  try {
    const scene = currentScene();
    const svg = await ExcalidrawLib.exportToSvg({
      elements: scene.elements,
      appState: { ...scene.appState, exportBackground: true, viewBackgroundColor: "#101820" },
      files: scene.files,
      metadata: "SiteGraph Intelligence architecture"
    });
    const source = new XMLSerializer().serializeToString(svg);
    downloadBlob(new Blob([source], { type: "image/svg+xml;charset=utf-8" }), `sitegraph-${activeScanId || "diagram"}.svg`);
  } catch (error) {
    console.error("SVG export failed:", error);
    notify("SVG export failed. Try exporting the scene file.");
  }
}

async function exportPng() {
  if (!editor) return;
  try {
    const scene = currentScene();
    const blob = await ExcalidrawLib.exportToBlob({
      elements: scene.elements,
      appState: { ...scene.appState, exportBackground: true, viewBackgroundColor: "#101820" },
      files: scene.files,
      mimeType: "image/png",
      exportPadding: 28
    });
    downloadBlob(blob, `sitegraph-${activeScanId || "diagram"}.png`);
  } catch (error) {
    console.error("PNG export failed:", error);
    notify("PNG export failed. Try exporting the scene file.");
  }
}

function openSceneFile(file) {
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => {
    try {
      const scene = JSON.parse(String(reader.result || "{}"));
      if (!Array.isArray(scene.elements)) throw new Error("This file does not contain an Excalidraw scene.");
      updateScene(scene.elements, {
        custom: true,
        appState: scene.appState || {},
        files: scene.files || {}
      });
      persistScene(false);
      notify("Diagram opened");
    } catch (error) {
      notify(error.message || "Could not open this scene file");
    } finally {
      $("diagram-file").value = "";
    }
  };
  reader.onerror = () => notify("Could not read this file");
  reader.readAsText(file);
}

function mountEditor() {
  const component = React.createElement(ExcalidrawLib.Excalidraw, {
    theme: "dark",
    initialData: {
      elements: [],
      appState: { viewBackgroundColor: "#101820", gridSize: 20 }
    },
    excalidrawAPI: (api) => {
      editor = api;
      if (pendingEditorScene) {
        const pending = pendingEditorScene;
        pendingEditorScene = null;
        if (pending.graph) {
          renderGraph(pending.graph, pending.scanId);
        } else {
          updateScene(pending.elements, {
            custom: pending.custom,
            appState: pending.appState,
            files: pending.files
          });
        }
      } else {
        sceneInitialized = true;
      }
    },
    onChange: onEditorChange
  });
  root.render(component);
}

$("rebuild-diagram").addEventListener("click", rebuildDiagram);
$("save-diagram").addEventListener("click", saveScene);
$("open-diagram").addEventListener("click", () => $("diagram-file").click());
$("diagram-file").addEventListener("change", (event) => openSceneFile(event.target.files?.[0]));
$("export-scene").addEventListener("click", exportScene);
$("export-svg").addEventListener("click", exportSvg);
$("export-png").addEventListener("click", exportPng);

(async function bootExcalidraw() {
  try {
    const [reactModule, reactDomModule, library] = await Promise.all([
      import("react"),
      import("react-dom"),
      import("https://esm.sh/@excalidraw/excalidraw@0.18.0/dist/dev/index.js?external=react,react-dom")
    ]);
    React = reactModule.default || reactModule;
    ReactDOM = reactDomModule.default || reactDomModule;
    ExcalidrawLib = library;
    root = ReactDOM.createRoot($("excalidraw-root"));
    mountEditor();
    window.SiteGraphDiagram = { render: renderGraph, selectScan, rebuild: rebuildDiagram };
    if (window.siteGraphPendingGraph) {
      const pending = window.siteGraphPendingGraph;
      renderGraph(pending.graph, pending.scanId);
    }
  } catch (error) {
    console.error("Excalidraw failed to initialize:", error);
    $("excalidraw-root").innerHTML = `
      <div class="canvas-fallback">
        <strong>Could not load the Excalidraw editor</strong>
        <p>The editor is delivered from the Excalidraw CDN. Check that this browser can reach esm.sh, then refresh the page. The scan, resource inventory and report exports remain available.</p>
      </div>`;
    setCanvasStatus("Editor unavailable · check browser internet access");
  }
})();
