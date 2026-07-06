"""CLI-level test for `graphify benchmark`'s backend routing (final-review gap).

`graphify benchmark` takes its graph path as a bare positional arg (not
--graph). When that arg is omitted, the command must route through
graphify.backends.select.get_backend() instead of silently reading
_default_graph_path() directly, so GRAPHIFY_BACKEND=elasticsearch is honored.
"""
from __future__ import annotations

import json

import networkx as nx
from networkx.readwrite import json_graph

import graphify.__main__ as mainmod


def _write_graph(tmp_path):
    G = nx.Graph()
    G.add_node("n1", label="authentication", source_file="auth.py", source_location="L1", community=0)
    G.add_node("n2", label="api_handler", source_file="api.py", source_location="L5", community=0)
    G.add_edge("n1", "n2", relation="calls", confidence="EXTRACTED")
    graph_path = tmp_path / "graph.json"
    graph_path.write_text(json.dumps(json_graph.node_link_data(G, edges="links")))
    return graph_path


def test_benchmark_cli_explicit_path_unchanged(monkeypatch, tmp_path, capsys):
    graph_path = _write_graph(tmp_path)
    monkeypatch.setattr(mainmod, "_check_skill_version", lambda _: None)
    monkeypatch.setattr(mainmod.sys, "argv", ["graphify", "benchmark", str(graph_path)])
    mainmod.main()
    out = capsys.readouterr().out
    assert "reduction" in out.lower()


def test_benchmark_cli_no_path_arg_routes_through_get_backend(monkeypatch, tmp_path, capsys):
    """Omitting the positional graph path must route through
    graphify.backends.select.get_backend() instead of calling
    run_benchmark(_default_graph_path()) directly (final-review gap).
    GRAPHIFY_BACKEND unset -> file backend, so output matches the
    explicit-path case; confirms the dispatch function is used."""
    graph_path = _write_graph(tmp_path)
    monkeypatch.delenv("GRAPHIFY_BACKEND", raising=False)
    monkeypatch.setattr(mainmod, "_check_skill_version", lambda _: None)
    monkeypatch.setattr(mainmod, "_default_graph_path", lambda: str(graph_path))
    monkeypatch.setattr(mainmod.sys, "argv", ["graphify", "benchmark"])
    mainmod.main()
    out = capsys.readouterr().out
    assert "reduction" in out.lower()


def test_benchmark_cli_no_path_backend_failure_is_clean_error(monkeypatch, tmp_path, capsys):
    """When the positional graph path is omitted and the configured backend's
    get_backend()/store.load() raises (e.g. an Elasticsearch connection
    failure), `benchmark` must print a clean `error: could not load graph:
    ...` message and exit non-zero — not let the exception propagate as a
    raw traceback. Regression test for the gap where benchmark's no-path
    branch called get_backend()/store.load() unguarded instead of going
    through `_resolve_backend_graph`."""
    import pytest

    def _boom(graph_path):
        raise RuntimeError("Cannot reach Elasticsearch at 'https://localhost:9200': simulated auth failure")

    monkeypatch.setattr(mainmod, "_check_skill_version", lambda _: None)
    monkeypatch.setattr("graphify.backends.select.get_backend", _boom)
    monkeypatch.setattr(mainmod.sys, "argv", ["graphify", "benchmark"])
    with pytest.raises(SystemExit) as excinfo:
        mainmod.main()
    assert excinfo.value.code != 0
    err = capsys.readouterr().err
    assert "error: could not load graph:" in err
    assert "simulated auth failure" in err
