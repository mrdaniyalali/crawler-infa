from __future__ import annotations

import csv
import html
import json
from pathlib import Path
from typing import Any

import networkx as nx

from .database import Database
from .graphing import build_graph


def export_scan(db: Database, scan_id: str, output_dir: str, fmt: str) -> Path:
    data = db.export_rows(scan_id)
    out_dir = Path(output_dir) / scan_id
    out_dir.mkdir(parents=True, exist_ok=True)
    if fmt == "json":
        path = out_dir / "sitegraph.json"
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    elif fmt == "csv":
        path = out_dir / "nodes.csv"
        with path.open("w", newline="", encoding="utf-8") as handle:
            rows = data["nodes"]
            fields = list(rows[0].keys()) if rows else ["url", "node_type", "hostname"]
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
    elif fmt == "txt":
        path = out_dir / "urls.txt"
        path.write_text("\n".join(row["url"] for row in data["nodes"]) + "\n", encoding="utf-8")
    elif fmt == "markdown":
        path = out_dir / "report.md"
        scan = db.get_scan(scan_id) or {}
        lines = [
            "# SiteGraph Intelligence report", "",
            f"- Scan: `{scan_id}`", f"- Seed: {scan.get('seed_url','')}",
            f"- Status: {scan.get('status','')}", f"- Pages: {scan.get('pages',0)}",
            f"- Nodes: {scan.get('nodes',0)}", f"- Edges: {scan.get('edges',0)}",
            f"- Resources: {scan.get('resources',0)}", f"- API references: {scan.get('endpoints',0)}",
            f"- Forms: {scan.get('forms',0)}", "", "## Discovered pages", "",
        ]
        lines.extend(f"- [{row.get('title') or row['url']}]({row['url']})" for row in data["nodes"] if row["node_type"] == "page")
        lines.extend(["", "## Relationships", ""])
        lines.extend(f"- `{row['source_url']}` —{row['relation']}→ `{row['target_url']}`" for row in data["edges"])
        path.write_text("\n".join(lines), encoding="utf-8")
    elif fmt == "html":
        scan = db.get_scan(scan_id) or {}
        path = out_dir / "report.html"
        pages = "".join(
            f"<tr><td>{html.escape(row.get('title') or '')}</td><td><a href=\"{html.escape(row['url'])}\">{html.escape(row['url'])}</a></td><td>{row.get('status_code') or ''}</td></tr>"
            for row in data["nodes"] if row["node_type"] == "page"
        )
        path.write_text(
            "<!doctype html><meta charset='utf-8'><title>SiteGraph report</title>"
            "<style>body{font:15px system-ui;max-width:1100px;margin:40px auto;padding:0 20px}"
            "table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #ddd;padding:8px;text-align:left}</style>"
            f"<h1>SiteGraph Intelligence</h1><p>{html.escape(scan.get('seed_url',''))}</p>"
            f"<p>Status: {html.escape(scan.get('status',''))} · Pages: {scan.get('pages',0)} · "
            f"Nodes: {scan.get('nodes',0)} · Edges: {scan.get('edges',0)}</p>"
            f"<h2>Pages</h2><table><tr><th>Title</th><th>URL</th><th>Status</th></tr>{pages}</table>",
            encoding="utf-8",
        )
    elif fmt == "graphml":
        path = out_dir / "graph.graphml"
        nx.write_graphml(build_graph(db, scan_id), path)
    else:
        raise ValueError("Supported formats: json, csv, txt, html, markdown, graphml")
    return path
