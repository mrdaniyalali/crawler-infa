from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    def __init__(self, path: str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        return connection

    def initialize(self) -> None:
        schema = """
        CREATE TABLE IF NOT EXISTS scans (
            id TEXT PRIMARY KEY, seed_url TEXT NOT NULL, root_host TEXT NOT NULL,
            status TEXT NOT NULL, created_at TEXT NOT NULL, started_at TEXT,
            finished_at TEXT, settings_json TEXT NOT NULL DEFAULT '{}',
            pages_seen INTEGER NOT NULL DEFAULT 0, errors INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS domains (
            id INTEGER PRIMARY KEY, scan_id TEXT NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
            hostname TEXT NOT NULL, classification TEXT NOT NULL, first_seen TEXT NOT NULL,
            UNIQUE(scan_id, hostname)
        );
        CREATE TABLE IF NOT EXISTS nodes (
            id INTEGER PRIMARY KEY, scan_id TEXT NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
            url TEXT NOT NULL, node_type TEXT NOT NULL, hostname TEXT NOT NULL,
            title TEXT, status_code INTEGER, content_type TEXT, size_bytes INTEGER,
            content_hash TEXT, depth INTEGER NOT NULL DEFAULT 0, discovered_from TEXT,
            last_seen TEXT NOT NULL, metadata_json TEXT NOT NULL DEFAULT '{}',
            UNIQUE(scan_id, url)
        );
        CREATE TABLE IF NOT EXISTS edges (
            id INTEGER PRIMARY KEY, scan_id TEXT NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
            source_url TEXT NOT NULL, target_url TEXT NOT NULL, relation TEXT NOT NULL,
            discovery_source TEXT, observed_at TEXT NOT NULL,
            UNIQUE(scan_id, source_url, target_url, relation)
        );
        CREATE TABLE IF NOT EXISTS resources (
            id INTEGER PRIMARY KEY, scan_id TEXT NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
            url TEXT NOT NULL, resource_type TEXT NOT NULL, content_type TEXT,
            size_bytes INTEGER, content_hash TEXT, UNIQUE(scan_id, url)
        );
        CREATE TABLE IF NOT EXISTS endpoints (
            id INTEGER PRIMARY KEY, scan_id TEXT NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
            url TEXT NOT NULL, endpoint_type TEXT NOT NULL, source_url TEXT NOT NULL,
            discovery_source TEXT, observed_at TEXT NOT NULL,
            UNIQUE(scan_id, url, endpoint_type, source_url)
        );
        CREATE TABLE IF NOT EXISTS forms (
            id INTEGER PRIMARY KEY, scan_id TEXT NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
            page_url TEXT NOT NULL, action_url TEXT NOT NULL, method TEXT NOT NULL,
            fields_json TEXT NOT NULL, observed_at TEXT NOT NULL,
            UNIQUE(scan_id, page_url, action_url, method)
        );
        CREATE TABLE IF NOT EXISTS observations (
            id INTEGER PRIMARY KEY, scan_id TEXT NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
            url TEXT NOT NULL, source TEXT NOT NULL, detail TEXT,
            observed_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS scan_queue (
            id INTEGER PRIMARY KEY, scan_id TEXT NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
            url TEXT NOT NULL, depth INTEGER NOT NULL DEFAULT 0, discovered_from TEXT,
            status TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
            last_error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            UNIQUE(scan_id, url)
        );
        CREATE TABLE IF NOT EXISTS file_hashes (
            id INTEGER PRIMARY KEY, scan_id TEXT NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
            url TEXT NOT NULL, sha256 TEXT NOT NULL, size_bytes INTEGER,
            UNIQUE(scan_id, url)
        );
        CREATE TABLE IF NOT EXISTS technology_fingerprints (
            id INTEGER PRIMARY KEY, scan_id TEXT NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
            technology TEXT NOT NULL, evidence TEXT NOT NULL, observed_at TEXT NOT NULL,
            UNIQUE(scan_id, technology, evidence)
        );
        CREATE TABLE IF NOT EXISTS scan_history (
            id INTEGER PRIMARY KEY, scan_id TEXT NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
            event TEXT NOT NULL, details_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_queue_status ON scan_queue(scan_id, status, depth, id);
        CREATE INDEX IF NOT EXISTS idx_nodes_type ON nodes(scan_id, node_type);
        CREATE INDEX IF NOT EXISTS idx_edges_source ON edges(scan_id, source_url);
        CREATE INDEX IF NOT EXISTS idx_edges_target ON edges(scan_id, target_url);
        """
        with self.connect() as db:
            db.executescript(schema)

    def create_scan(self, seed_url: str, root_host: str, settings: dict[str, Any]) -> str:
        scan_id = str(uuid.uuid4())
        now = utcnow()
        with self.connect() as db:
            db.execute(
                "INSERT INTO scans(id, seed_url, root_host, status, created_at, settings_json) VALUES(?,?,?,?,?,?)",
                (scan_id, seed_url, root_host, "queued", now, json.dumps(settings)),
            )
            self.history(db, scan_id, "scan_created", {"seed_url": seed_url})
            self.enqueue(db, scan_id, seed_url, 0, "seed")
        return scan_id

    def history(self, db: sqlite3.Connection, scan_id: str, event: str, details: dict[str, Any]) -> None:
        db.execute(
            "INSERT INTO scan_history(scan_id,event,details_json,created_at) VALUES(?,?,?,?)",
            (scan_id, event, json.dumps(details), utcnow()),
        )

    def enqueue(self, db: sqlite3.Connection, scan_id: str, url: str, depth: int, source: str) -> None:
        now = utcnow()
        db.execute(
            """INSERT OR IGNORE INTO scan_queue
               (scan_id,url,depth,discovered_from,status,created_at,updated_at)
               VALUES(?,?,?,?, 'pending',?,?)""",
            (scan_id, url, depth, source, now, now),
        )

    def set_scan_status(self, scan_id: str, status: str) -> None:
        with self.connect() as db:
            db.execute(
                "UPDATE scans SET status=?, started_at=COALESCE(started_at,?) WHERE id=?",
                (status, utcnow(), scan_id),
            )
            self.history(db, scan_id, status, {})

    def control(self, scan_id: str, status: str) -> bool:
        with self.connect() as db:
            cur = db.execute("UPDATE scans SET status=? WHERE id=?", (status, scan_id))
            if cur.rowcount:
                self.history(db, scan_id, status, {})
            return bool(cur.rowcount)

    def get_scan(self, scan_id: str) -> dict[str, Any] | None:
        with self.connect() as db:
            row = db.execute("SELECT * FROM scans WHERE id=?", (scan_id,)).fetchone()
            if not row:
                return None
            result = dict(row)
            result["queue"] = {
                r["status"]: r["n"] for r in db.execute(
                    "SELECT status, COUNT(*) n FROM scan_queue WHERE scan_id=? GROUP BY status",
                    (scan_id,),
                )
            }
            result["nodes"] = db.execute("SELECT COUNT(*) FROM nodes WHERE scan_id=?", (scan_id,)).fetchone()[0]
            result["edges"] = db.execute("SELECT COUNT(*) FROM edges WHERE scan_id=?", (scan_id,)).fetchone()[0]
            result["pages"] = db.execute(
                "SELECT COUNT(*) FROM nodes WHERE scan_id=? AND node_type='page'", (scan_id,)
            ).fetchone()[0]
            result["resources"] = db.execute(
                "SELECT COUNT(*) FROM resources WHERE scan_id=?", (scan_id,)
            ).fetchone()[0]
            result["endpoints"] = db.execute(
                "SELECT COUNT(*) FROM endpoints WHERE scan_id=?", (scan_id,)
            ).fetchone()[0]
            result["forms"] = db.execute(
                "SELECT COUNT(*) FROM forms WHERE scan_id=?", (scan_id,)
            ).fetchone()[0]
            return result

    def list_scans(self, limit: int = 25) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT id,seed_url,status,created_at,finished_at FROM scans ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(row) for row in rows]

    def next_queue_item(self, scan_id: str) -> dict[str, Any] | None:
        with self.connect() as db:
            row = db.execute(
                """SELECT * FROM scan_queue WHERE scan_id=? AND status='pending'
                   ORDER BY depth ASC, id ASC LIMIT 1""",
                (scan_id,),
            ).fetchone()
            if not row:
                return None
            updated_at = utcnow()
            db.execute(
                "UPDATE scan_queue SET status='processing', attempts=attempts+1, updated_at=? WHERE id=?",
                (updated_at, row["id"]),
            )
            item = dict(row)
            item["status"] = "processing"
            item["attempts"] = int(row["attempts"]) + 1
            item["updated_at"] = updated_at
            return item

    def queue_status(self, item_id: int, status: str, error: str | None = None) -> None:
        with self.connect() as db:
            db.execute(
                "UPDATE scan_queue SET status=?,last_error=?,updated_at=? WHERE id=?",
                (status, error, utcnow(), item_id),
            )

    def requeue_interrupted(self, scan_id: str) -> int:
        """Return queue items left processing by an interrupted application process to pending."""
        with self.connect() as db:
            cursor = db.execute(
                "UPDATE scan_queue SET status='pending',updated_at=? "
                "WHERE scan_id=? AND status='processing'",
                (utcnow(), scan_id),
            )
            changed = cursor.rowcount
            if changed:
                self.history(db, scan_id, "interrupted_queue_recovered", {"items": changed})
            return changed

    def save_domain(self, scan_id: str, hostname: str, classification: str) -> None:
        with self.connect() as db:
            db.execute(
                "INSERT OR IGNORE INTO domains(scan_id,hostname,classification,first_seen) VALUES(?,?,?,?)",
                (scan_id, hostname, classification, utcnow()),
            )

    def save_node(self, scan_id: str, node: dict[str, Any]) -> None:
        with self.connect() as db:
            db.execute(
                """INSERT INTO nodes(scan_id,url,node_type,hostname,title,status_code,content_type,
                   size_bytes,content_hash,depth,discovered_from,last_seen,metadata_json)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(scan_id,url) DO UPDATE SET
                     node_type=excluded.node_type, hostname=excluded.hostname,
                     title=COALESCE(excluded.title,nodes.title),
                     status_code=COALESCE(excluded.status_code,nodes.status_code),
                     content_type=COALESCE(excluded.content_type,nodes.content_type),
                     size_bytes=COALESCE(excluded.size_bytes,nodes.size_bytes),
                     content_hash=COALESCE(excluded.content_hash,nodes.content_hash),
                     depth=MIN(nodes.depth,excluded.depth),
                     metadata_json=excluded.metadata_json,last_seen=excluded.last_seen""",
                (scan_id,node["url"],node["node_type"],node["hostname"],node.get("title"),
                 node.get("status_code"),node.get("content_type"),node.get("size_bytes"),
                 node.get("content_hash"),node.get("depth",0),node.get("discovered_from"),
                 utcnow(),json.dumps(node.get("metadata",{}))),
            )
            if node["node_type"] not in {"page","directory","domain","subdomain"}:
                db.execute(
                    """INSERT INTO resources(scan_id,url,resource_type,content_type,size_bytes,content_hash)
                       VALUES(?,?,?,?,?,?) ON CONFLICT(scan_id,url) DO UPDATE SET
                       resource_type=excluded.resource_type,content_type=excluded.content_type,
                       size_bytes=COALESCE(excluded.size_bytes,resources.size_bytes),
                       content_hash=COALESCE(excluded.content_hash,resources.content_hash)""",
                    (scan_id,node["url"],node["node_type"],node.get("content_type"),
                     node.get("size_bytes"),node.get("content_hash")),
                )
            if node.get("content_hash"):
                db.execute(
                    "INSERT OR IGNORE INTO file_hashes(scan_id,url,sha256,size_bytes) VALUES(?,?,?,?)",
                    (scan_id,node["url"],node["content_hash"],node.get("size_bytes")),
                )

    def save_edge(self, scan_id: str, source: str, target: str, relation: str, source_kind: str) -> None:
        with self.connect() as db:
            db.execute(
                """INSERT OR IGNORE INTO edges(scan_id,source_url,target_url,relation,discovery_source,observed_at)
                   VALUES(?,?,?,?,?,?)""",
                (scan_id,source,target,relation,source_kind,utcnow()),
            )

    def save_endpoint(self, scan_id: str, url: str, kind: str, source_url: str, source: str) -> None:
        with self.connect() as db:
            db.execute(
                """INSERT OR IGNORE INTO endpoints(scan_id,url,endpoint_type,source_url,discovery_source,observed_at)
                   VALUES(?,?,?,?,?,?)""",
                (scan_id,url,kind,source_url,source,utcnow()),
            )

    def save_form(self, scan_id: str, page_url: str, action_url: str, method: str, fields: list[dict[str, str]]) -> None:
        with self.connect() as db:
            db.execute(
                """INSERT OR IGNORE INTO forms(scan_id,page_url,action_url,method,fields_json,observed_at)
                   VALUES(?,?,?,?,?,?)""",
                (scan_id,page_url,action_url,method,json.dumps(fields),utcnow()),
            )

    def observe(self, scan_id: str, url: str, source: str, detail: str | None = None) -> None:
        with self.connect() as db:
            db.execute(
                "INSERT INTO observations(scan_id,url,source,detail,observed_at) VALUES(?,?,?,?,?)",
                (scan_id,url,source,detail,utcnow()),
            )

    def technology(self, scan_id: str, technology: str, evidence: str) -> None:
        with self.connect() as db:
            db.execute(
                "INSERT OR IGNORE INTO technology_fingerprints(scan_id,technology,evidence,observed_at) VALUES(?,?,?,?)",
                (scan_id,technology,evidence,utcnow()),
            )

    def mark_finished(self, scan_id: str, status: str) -> None:
        with self.connect() as db:
            db.execute("UPDATE scans SET status=?,finished_at=? WHERE id=?", (status,utcnow(),scan_id))
            self.history(db, scan_id, status, {})

    def increment_error(self, scan_id: str) -> None:
        with self.connect() as db:
            db.execute("UPDATE scans SET errors=errors+1 WHERE id=?", (scan_id,))

    def graph_rows(self, scan_id: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        with self.connect() as db:
            nodes = [dict(row) for row in db.execute("SELECT * FROM nodes WHERE scan_id=?", (scan_id,))]
            edges = [dict(row) for row in db.execute("SELECT * FROM edges WHERE scan_id=?", (scan_id,))]
            return nodes, edges

    def export_rows(self, scan_id: str) -> dict[str, list[dict[str, Any]]]:
        tables = ["domains","nodes","edges","resources","endpoints","forms","observations","scan_history"]
        result: dict[str, list[dict[str, Any]]] = {}
        with self.connect() as db:
            for table in tables:
                result[table] = [dict(row) for row in db.execute(f"SELECT * FROM {table} WHERE scan_id=?", (scan_id,))]
        return result
