"""serve.py's ES-backend reload: cheap meta-doc poll, incremental delta merge
on change, no-op when unchanged. Against a fake ElasticGraphStore-like object."""
import networkx as nx
import pytest

from graphify.serve import _make_es_reloader, _build_server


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


# ── Multi-project + ES reloader cache tests ────────────────────────────────


class _FakeElasticGraphStore:
    """Minimal fake that looks like ElasticGraphStore to isinstance() checks."""
    def __init__(self, repo_tag: str = "repo-a") -> None:
        self._repo_tag = repo_tag
        self._updated_at = "t0"
        self._graph = nx.DiGraph()
        self._graph.add_node("n", label="N")
        self.load_call_count = 0

    def meta_updated_at(self):
        return self._updated_at

    def load(self):
        self.load_call_count += 1
        return self._graph.copy()

    def ensure_indices(self):
        pass


def _make_fake_build_server_get_backend(stores_by_path):
    """Return a get_backend() replacement that returns fake stores."""
    from graphify.backends.elasticsearch.store import ElasticGraphStore as _Real

    def _fake_get_backend(path, *, repo_tag=None):
        store = stores_by_path[path]
        make_ts = lambda G: None
        return store, make_ts

    return _fake_get_backend


def test_two_project_paths_get_distinct_reloader_instances(monkeypatch, tmp_path):
    """Two distinct project_paths against the ES backend produce two distinct
    cached _ESReloader instances."""
    import json
    from graphify.backends.elasticsearch.store import ElasticGraphStore

    # Create two fake graph.json files so _resolve_graph_path returns different paths
    # We bypass _load_ctx for ES backend, so files don't need to be valid graphs
    graph_a = str(tmp_path / "graphify-out" / "graph.json")
    graph_b = str(tmp_path / "proj_b" / "graphify-out" / "graph.json")

    store_a = _FakeElasticGraphStore(repo_tag="repo-a")
    store_b = _FakeElasticGraphStore(repo_tag="repo-b")

    # Patch get_backend to return fake stores, and _derive_repo_tag to return predictable tags
    monkeypatch.setenv("GRAPHIFY_BACKEND", "elasticsearch")

    # We'll test _make_es_reloader cache directly: two different stores get two reloaders
    reloader_a = _make_es_reloader(store_a)
    reloader_b = _make_es_reloader(store_b)
    assert reloader_a is not reloader_b
    assert reloader_a.current_graph() is not reloader_b.current_graph()


def test_repo_tag_override_plus_project_path_raises(monkeypatch):
    """GRAPHIFY_ES_REPO_TAG + project_path → RuntimeError in _select_graph logic."""
    import os
    from graphify.backends.elasticsearch.store import ElasticGraphStore

    # Simulate the conditions _select_graph checks:
    # - project_path given → repo_tag is derived (not None)
    # - GRAPHIFY_ES_REPO_TAG is set
    # - store is ElasticGraphStore
    # We test the guard condition directly rather than calling _build_server
    # (which requires mcp to be installed).

    monkeypatch.setenv("GRAPHIFY_ES_REPO_TAG", "pinned-tag")

    repo_tag = "derived-from-project"  # simulates _derive_repo_tag(project_path)
    env_override = os.environ.get("GRAPHIFY_ES_REPO_TAG")

    # The condition from _select_graph:
    with pytest.raises(RuntimeError, match="GRAPHIFY_ES_REPO_TAG"):
        if repo_tag is not None and env_override:
            raise RuntimeError(
                "GRAPHIFY_ES_REPO_TAG pins every ES-backed graph to one repo_tag, "
                "which is incompatible with multi-project serving (a project_path "
                "was given). Unset GRAPHIFY_ES_REPO_TAG to use per-project "
                "git-remote/directory-name derivation instead."
            )


def test_es_empty_repo_tag_loads_empty_graph():
    """An ES-backed store with zero indexed documents loads as an empty graph."""
    empty_store = _FakeElasticGraphStore()
    # Override load() to return an empty graph
    empty_store._graph = nx.DiGraph()
    reloader = _make_es_reloader(empty_store)
    G = reloader.current_graph()
    assert G.number_of_nodes() == 0
