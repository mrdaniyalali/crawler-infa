from __future__ import annotations

import networkx as nx

from .database import Database


def build_graph(db: Database, scan_id: str) -> nx.DiGraph:
    nodes, edges = db.graph_rows(scan_id)
    graph = nx.DiGraph()
    for node in nodes:
        graph.add_node(node["url"], **{
            "type": node["node_type"], "title": node.get("title") or "",
            "hostname": node["hostname"], "status_code": node.get("status_code") or 0,
        })
    for edge in edges:
        graph.add_edge(
            edge["source_url"], edge["target_url"],
            relation=edge["relation"], discovery_source=edge.get("discovery_source") or "",
        )
    return graph
