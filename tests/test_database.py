import json

from sitegraph.database import Database
from sitegraph.exporter import export_scan
from sitegraph.graphing import build_graph


def test_scan_persistence_and_relationship_graph(tmp_path):
    db = Database(str(tmp_path / "sitegraph.sqlite3"))
    scan_id = db.create_scan(
        "https://example.com/",
        "example.com",
        {"max_pages": 10},
    )
    db.save_node(scan_id, {
        "url": "https://example.com/",
        "node_type": "page",
        "hostname": "example.com",
        "title": "Home",
        "depth": 0,
    })
    db.save_node(scan_id, {
        "url": "https://example.com/app.js",
        "node_type": "javascript",
        "hostname": "example.com",
        "depth": 1,
    })
    db.save_edge(
        scan_id,
        "https://example.com/",
        "https://example.com/app.js",
        "loads",
        "html",
    )

    summary = db.get_scan(scan_id)
    assert summary["seed_url"] == "https://example.com/"
    assert summary["nodes"] == 2
    assert summary["edges"] == 1

    graph = build_graph(db, scan_id)
    assert graph.has_edge("https://example.com/", "https://example.com/app.js")
    assert graph.edges["https://example.com/", "https://example.com/app.js"]["relation"] == "loads"


def test_exports_write_expected_formats(tmp_path):
    db = Database(str(tmp_path / "sitegraph.sqlite3"))
    scan_id = db.create_scan("https://example.com/", "example.com", {})
    db.save_node(scan_id, {
        "url": "https://example.com/",
        "node_type": "page",
        "hostname": "example.com",
        "title": "Home",
    })

    json_path = export_scan(db, scan_id, str(tmp_path / "exports"), "json")
    csv_path = export_scan(db, scan_id, str(tmp_path / "exports"), "csv")
    txt_path = export_scan(db, scan_id, str(tmp_path / "exports"), "txt")
    html_path = export_scan(db, scan_id, str(tmp_path / "exports"), "html")
    md_path = export_scan(db, scan_id, str(tmp_path / "exports"), "markdown")
    graphml_path = export_scan(db, scan_id, str(tmp_path / "exports"), "graphml")

    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["nodes"][0]["url"] == "https://example.com/"
    assert "https://example.com/" in txt_path.read_text(encoding="utf-8")
    assert "SiteGraph Intelligence" in html_path.read_text(encoding="utf-8")
    assert "SiteGraph Intelligence report" in md_path.read_text(encoding="utf-8")
    assert "url" in csv_path.read_text(encoding="utf-8").splitlines()[0]
    assert graphml_path.exists()
