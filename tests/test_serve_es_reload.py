"""serve.py's ES-backend reload: cheap meta-doc poll, incremental delta merge
on change, no-op when unchanged. Against a fake ElasticGraphStore-like object."""
import networkx as nx
import pytest

from graphify.serve import _make_es_reloader


class _FakeStore:
    def __init__(self):
        self._updated_at = "2026-07-01T00:00:00Z"
        self._graph = nx.DiGraph()
        self._graph.add_node("a", label="A")
        self.load_call_count = 0

    def meta_updated_at(self):
        return self._updated_at

    def load(self):
        self.load_call_count += 1
        return self._graph.copy()


def test_reloader_does_nothing_when_meta_unchanged():
    store = _FakeStore()
    reloader = _make_es_reloader(store)
    G1 = reloader.current_graph()
    reloader.maybe_refresh()
    G2 = reloader.current_graph()
    assert G1 is G2
    assert store.load_call_count == 1  # only the initial load


def test_reloader_reloads_when_meta_changes():
    store = _FakeStore()
    reloader = _make_es_reloader(store)
    reloader.current_graph()
    store._updated_at = "2026-07-01T01:00:00Z"
    store._graph.add_node("b", label="B")
    reloader.maybe_refresh()
    G = reloader.current_graph()
    assert set(G.nodes()) == {"a", "b"}
    assert store.load_call_count == 2
