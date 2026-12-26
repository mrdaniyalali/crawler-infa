from __future__ import annotations

import argparse
import logging
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from sitegraph.config import Settings
from sitegraph.graphing import build_graph
from sitegraph.service import SiteGraphService

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
settings = Settings.load()
service = SiteGraphService(settings)
app = FastAPI(title="SiteGraph Intelligence", version="1.0.0")
dashboard_dir = Path(__file__).parent / "dashboard"
if dashboard_dir.exists():
    app.mount("/static", StaticFiles(directory=dashboard_dir), name="static")


class ScanRequest(BaseModel):
    domain: str = Field(min_length=4, max_length=2048)
    allowed_subdomains: list[str] = Field(default_factory=list)
    max_pages: int = Field(default=500, ge=1, le=10000)
    max_depth: int = Field(default=8, ge=0, le=30)
    render_javascript: bool = False


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    file = dashboard_dir / "index.html"
    if not file.exists():
        return "<h1>SiteGraph dashboard files are missing</h1>"
    return file.read_text(encoding="utf-8")


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "application": "SiteGraph Intelligence"}


@app.get("/api/scans")
def scans() -> list[dict[str, Any]]:
    return service.db.list_scans()


@app.post("/api/scans")
def create_scan(payload: ScanRequest) -> dict[str, str]:
    try:
        scan_id = service.start_scan(
            payload.domain, payload.allowed_subdomains, payload.max_pages, payload.max_depth,
            payload.render_javascript,
        )
        return {"scan_id": scan_id, "status": "queued"}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/scans/{scan_id}")
def scan_status(scan_id: str) -> dict[str, Any]:
    result = service.db.get_scan(scan_id)
    if not result:
        raise HTTPException(status_code=404, detail="Scan not found")
    return result


@app.post("/api/scans/{scan_id}/{action}")
def control_scan(scan_id: str, action: str) -> dict[str, str]:
    if action == "resume":
        if service.resume_scan(scan_id):
            return {"status": "resumed"}
        raise HTTPException(status_code=409, detail="Scan cannot be resumed in its current state")
    if action not in {"pause", "cancel"}:
        raise HTTPException(status_code=404, detail="Unknown scan action")
    if not service.control_scan(scan_id, action):
        raise HTTPException(status_code=404, detail="Scan not found")
    return {"status": action + " requested"}


@app.get("/api/graph/{scan_id}")
def graph(scan_id: str) -> dict[str, Any]:
    if not service.db.get_scan(scan_id):
        raise HTTPException(status_code=404, detail="Scan not found")
    data = build_graph(service.db, scan_id)
    return {
        "nodes": [{"data": {"id": key, **attrs}} for key, attrs in data.nodes(data=True)],
        "edges": [{"data": {"id": f"e{i}", "source": source, "target": target, **attrs}}
                  for i, (source, target, attrs) in enumerate(data.edges(data=True))],
    }


@app.get("/api/nodes/{scan_id}")
def nodes(scan_id: str, kind: str | None = None, q: str | None = None) -> list[dict[str, Any]]:
    if not service.db.get_scan(scan_id):
        raise HTTPException(status_code=404, detail="Scan not found")
    query = "SELECT url,node_type,hostname,title,status_code,content_type,size_bytes,depth FROM nodes WHERE scan_id=?"
    params: list[Any] = [scan_id]
    if kind:
        query += " AND node_type=?"
        params.append(kind)
    if q:
        query += " AND (url LIKE ? OR title LIKE ? OR hostname LIKE ?)"
        params.extend([f"%{q}%"] * 3)
    query += " ORDER BY node_type,url LIMIT 2000"
    with service.db.connect() as db:
        return [dict(row) for row in db.execute(query, params)]


@app.get("/api/endpoints/{scan_id}")
def endpoints(scan_id: str) -> list[dict[str, Any]]:
    if not service.db.get_scan(scan_id):
        raise HTTPException(status_code=404, detail="Scan not found")
    with service.db.connect() as db:
        return [dict(row) for row in db.execute(
            "SELECT url,endpoint_type,source_url,discovery_source,observed_at FROM endpoints WHERE scan_id=?",
            (scan_id,),
        )]


@app.get("/api/forms/{scan_id}")
def forms(scan_id: str) -> list[dict[str, Any]]:
    if not service.db.get_scan(scan_id):
        raise HTTPException(status_code=404, detail="Scan not found")
    with service.db.connect() as db:
        return [dict(row) for row in db.execute(
            "SELECT page_url,action_url,method,fields_json,observed_at FROM forms WHERE scan_id=?",
            (scan_id,),
        )]


@app.get("/api/export/{scan_id}/{fmt}")
def export(scan_id: str, fmt: str):
    if fmt not in {"json", "csv", "txt", "html", "markdown", "graphml"}:
        raise HTTPException(status_code=400, detail="Unsupported export format")
    try:
        path = service.export(scan_id, fmt)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Scan not found") from exc
    return FileResponse(path, filename=path.name)


@app.get("/api/compare/{older_scan_id}/{newer_scan_id}")
def compare_scans(older_scan_id: str, newer_scan_id: str) -> dict[str, Any]:
    older = service.db.export_rows(older_scan_id)
    newer = service.db.export_rows(newer_scan_id)
    if not service.db.get_scan(older_scan_id) or not service.db.get_scan(newer_scan_id):
        raise HTTPException(status_code=404, detail="One or both scans were not found")
    old_nodes = {row["url"] for row in older["nodes"]}
    new_nodes = {row["url"] for row in newer["nodes"]}
    old_edges = {(row["source_url"], row["target_url"], row["relation"]) for row in older["edges"]}
    new_edges = {(row["source_url"], row["target_url"], row["relation"]) for row in newer["edges"]}
    return {
        "older_scan_id": older_scan_id,
        "newer_scan_id": newer_scan_id,
        "nodes_added": sorted(new_nodes - old_nodes),
        "nodes_removed": sorted(old_nodes - new_nodes),
        "edges_added": [list(edge) for edge in sorted(new_edges - old_edges)],
        "edges_removed": [list(edge) for edge in sorted(old_edges - new_edges)],
    }


def _parse_subdomains(values: list[str]) -> list[str]:
    return [part.strip() for value in values for part in value.split(",") if part.strip()]


def _print_scan_result(service_local: SiteGraphService, scan_id: str) -> None:
    result = service_local.db.get_scan(scan_id)
    if not result:
        raise SystemExit("Scan record could not be loaded.")
    print(f"Finished: {result['status']} | pages={result['pages']} | nodes={result['nodes']} | edges={result['edges']}")
    print("Generating reports:")
    for fmt in ("json", "csv", "txt", "html", "markdown", "graphml"):
        try:
            path = service_local.export(scan_id, fmt)
            print(f"  {fmt.upper():8} {path}")
        except Exception as exc:
            logging.exception("Could not generate %s export for %s", fmt, scan_id)
            print(f"  {fmt.upper():8} failed: {exc}")


def run_cli(args: argparse.Namespace) -> None:
    service_local = SiteGraphService(settings)
    if args.resume:
        if not service_local.resume_scan(args.resume):
            raise SystemExit("This scan cannot be resumed. Check its ID and status.")
        print(f"Resuming scan {args.resume}…")
        for thread in list(service_local._threads.values()):
            thread.join()
        _print_scan_result(service_local, args.resume)
        return

    domain = args.domain or input("Enter authorized domain (e.g. https://example.com): ").strip()
    subdomains = _parse_subdomains(args.allow_subdomain)
    if not subdomains:
        raw = input("Additional authorized subdomains (comma-separated, optional): ").strip()
        subdomains = _parse_subdomains([raw])
    try:
        scan_id = service_local.start_scan(domain, subdomains, args.max_pages, args.max_depth, args.render_javascript)
    except ValueError as exc:
        raise SystemExit(f"Invalid target: {exc}") from exc
    print(f"Started SiteGraph scan: {scan_id}")
    print("Only the seed host and explicitly authorized subdomains will be crawled.")
    for thread in list(service_local._threads.values()):
        thread.join()
    _print_scan_result(service_local, scan_id)


def main() -> None:
    parser = argparse.ArgumentParser(description="SiteGraph Intelligence website architecture discovery")
    parser.add_argument("domain", nargs="?", help="Authorized website URL; prompts when omitted")
    parser.add_argument("--dashboard", action="store_true", help="Run the web dashboard")
    parser.add_argument("--resume", help="Resume an existing scan ID")
    parser.add_argument("--allow-subdomain", action="append", default=[],
                        help="Explicitly authorize a subdomain (repeat or comma separate)")
    parser.add_argument("--max-pages", type=int, default=settings.max_pages)
    parser.add_argument("--max-depth", type=int, default=settings.max_depth)
    parser.add_argument("--render-javascript", action="store_true",
                        help="Render in-scope pages with Playwright (install Chromium first)")
    args = parser.parse_args()
    if args.dashboard:
        import uvicorn
        uvicorn.run(app, host=settings.dashboard_host, port=settings.dashboard_port)
    else:
        run_cli(args)


if __name__ == "__main__":
    main()
