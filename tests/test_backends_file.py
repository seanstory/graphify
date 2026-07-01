"""FileGraphStore / TrigramTextSearch must behave identically to the
pre-extraction free functions in serve.py — this is a pure refactor."""
import json

import networkx as nx
import pytest
from networkx.readwrite import json_graph

from graphify.backends.file_backend import FileGraphStore, TrigramTextSearch


def _write_graph_json(path, nodes, edges):
    G = nx.DiGraph()
    for n in nodes:
        G.add_node(n["id"], **{k: v for k, v in n.items() if k != "id"})
    for e in edges:
        G.add_edge(e["source"], e["target"], **{k: v for k, v in e.items() if k not in ("source", "target")})
    data = json_graph.node_link_data(G, edges="links")
    path.write_text(json.dumps(data), encoding="utf-8")


def test_file_graph_store_load_returns_expected_graph(tmp_path):
    graph_path = tmp_path / "graph.json"
    _write_graph_json(
        graph_path,
        nodes=[{"id": "a", "label": "FooService", "source_file": "a.py", "source_location": "L1"}],
        edges=[],
    )
    store = FileGraphStore(str(graph_path))
    G = store.load()
    assert G.number_of_nodes() == 1
    assert G.nodes["a"]["label"] == "FooService"


def test_trigram_text_search_exact_match_wins(tmp_path):
    graph_path = tmp_path / "graph.json"
    _write_graph_json(
        graph_path,
        nodes=[
            {"id": "a", "label": "FooService", "source_file": "a.py", "source_location": "L1"},
            {"id": "b", "label": "error", "source_file": "b.py", "source_location": "L1"},
        ],
        edges=[],
    )
    store = FileGraphStore(str(graph_path))
    G = store.load()
    search = TrigramTextSearch(G)
    results = search.search("FooService")
    assert results[0] == "a"


def test_trigram_text_search_find_node_prefix_match(tmp_path):
    graph_path = tmp_path / "graph.json"
    _write_graph_json(
        graph_path,
        nodes=[{"id": "a", "label": "FooService", "source_file": "a.py", "source_location": "L1"}],
        edges=[],
    )
    store = FileGraphStore(str(graph_path))
    G = store.load()
    search = TrigramTextSearch(G)
    assert search.find_node("Foo") == ["a"]
