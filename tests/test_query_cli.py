"""Tests for graphify query CLI context filtering."""
from __future__ import annotations

import json

import networkx as nx
from networkx.readwrite import json_graph

import graphify.__main__ as mainmod


def _write_graph(tmp_path):
    G = nx.Graph()
    G.add_node("n1", label="extract", source_file="extract.py", source_location="L10", community=0)
    G.add_node("n2", label="cluster", source_file="cluster.py", source_location="L5", community=0)
    G.add_node("n3", label="build", source_file="build.py", source_location="L1", community=1)
    G.add_edge("n1", "n2", relation="calls", confidence="EXTRACTED", context="call")
    G.add_edge("n2", "n3", relation="imports", confidence="EXTRACTED", context="import")
    graph_path = tmp_path / "graph.json"
    graph_path.write_text(json.dumps(json_graph.node_link_data(G, edges="links")))
    return graph_path


def test_query_cli_explicit_context_filter(monkeypatch, tmp_path, capsys):
    graph_path = _write_graph(tmp_path)
    monkeypatch.setattr(mainmod, "_check_skill_version", lambda _: None)
    monkeypatch.setattr(
        mainmod.sys,
        "argv",
        ["graphify", "query", "extract", "--context", "call", "--graph", str(graph_path)],
    )
    mainmod.main()
    out = capsys.readouterr().out
    assert "Context: call (explicit)" in out
    assert "cluster" in out
    assert "build" not in out


def test_query_cli_heuristic_context_filter(monkeypatch, tmp_path, capsys):
    graph_path = _write_graph(tmp_path)
    monkeypatch.setattr(mainmod, "_check_skill_version", lambda _: None)
    monkeypatch.setattr(
        mainmod.sys,
        "argv",
        ["graphify", "query", "who calls extract", "--graph", str(graph_path)],
    )
    mainmod.main()
    out = capsys.readouterr().out
    assert "Context: call (heuristic)" in out
    assert "cluster" in out
    assert "build" not in out


def test_query_cli_no_graph_flag_routes_through_get_backend(monkeypatch, tmp_path, capsys):
    """Omitting --graph must route through graphify.backends.select.get_backend()
    instead of hardcoding TrigramTextSearch/reading _default_graph_path() directly
    (final-review gap: six CLI commands bypassed backend selection). With
    GRAPHIFY_BACKEND unset this resolves to the file backend, so the visible
    behavior matches the --graph case; the point is that it goes through the
    dispatch function rather than around it."""
    graph_path = _write_graph(tmp_path)
    monkeypatch.delenv("GRAPHIFY_BACKEND", raising=False)
    monkeypatch.setattr(mainmod, "_check_skill_version", lambda _: None)
    monkeypatch.setattr(mainmod, "_default_graph_path", lambda: str(graph_path))
    monkeypatch.setattr(
        mainmod.sys,
        "argv",
        ["graphify", "query", "extract", "--context", "call"],
    )
    mainmod.main()
    out = capsys.readouterr().out
    assert "Context: call (explicit)" in out
    assert "cluster" in out
    assert "build" not in out


def test_query_cli_no_graph_backend_load_failure_is_clean_error(monkeypatch, tmp_path, capsys):
    """When --graph is omitted and the configured backend's store.load() raises
    (e.g. an Elasticsearch connection failure), `query` must print a clean
    `error: could not load graph: ...` message and exit non-zero — not let the
    exception propagate as a raw traceback. Regression test for the gap where
    query's no-`--graph` branch called store.load() unguarded while `affected`'s
    equivalent branch already wrapped it in a try/except."""
    import pytest

    class _BoomStore:
        def load(self):
            raise RuntimeError("simulated backend connection failure")

    monkeypatch.setattr(mainmod, "_check_skill_version", lambda _: None)
    monkeypatch.setattr(
        "graphify.backends.select.get_backend",
        lambda graph_path: (_BoomStore(), lambda g: None),
    )
    monkeypatch.setattr(
        mainmod.sys,
        "argv",
        ["graphify", "query", "extract"],
    )
    with pytest.raises(SystemExit) as excinfo:
        mainmod.main()
    assert excinfo.value.code != 0
    err = capsys.readouterr().err
    assert "error: could not load graph:" in err
    assert "simulated backend connection failure" in err


def test_query_cli_no_graph_get_backend_failure_is_clean_error(monkeypatch, tmp_path, capsys):
    """Same as above, but for the failure actually observed against a live
    Elasticsearch cluster with bad credentials: get_backend() itself raises
    (it eagerly calls client.info() while constructing the ES client), before
    store.load() is ever reached. Guarding only store.load() (as affected's
    pre-existing code did) would miss this realistic failure mode."""
    import pytest

    def _boom(graph_path):
        raise RuntimeError("Cannot reach Elasticsearch at 'https://localhost:9200': simulated auth failure")

    monkeypatch.setattr(mainmod, "_check_skill_version", lambda _: None)
    monkeypatch.setattr("graphify.backends.select.get_backend", _boom)
    monkeypatch.setattr(
        mainmod.sys,
        "argv",
        ["graphify", "query", "extract"],
    )
    with pytest.raises(SystemExit) as excinfo:
        mainmod.main()
    assert excinfo.value.code != 0
    err = capsys.readouterr().err
    assert "error: could not load graph:" in err
    assert "simulated auth failure" in err


def test_query_cli_rejects_oversized_graph(monkeypatch, tmp_path, capsys):
    """#F4: query CLI must refuse to parse a graph.json that exceeds the cap."""
    import pytest

    graph_path = _write_graph(tmp_path)
    monkeypatch.setattr(mainmod, "_check_skill_version", lambda _: None)
    monkeypatch.setattr("graphify.security._MAX_GRAPH_FILE_BYTES", 16)
    monkeypatch.setattr(
        mainmod.sys,
        "argv",
        ["graphify", "query", "extract", "--graph", str(graph_path)],
    )
    with pytest.raises(SystemExit):
        mainmod.main()
    err = capsys.readouterr().err
    assert "exceeds" in err
    assert "byte cap" in err
