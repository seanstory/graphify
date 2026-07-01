"""get_backend() dispatches on GRAPHIFY_BACKEND; defaults to the file backend."""
import pytest

from graphify.backends.file_backend import FileGraphStore, TrigramTextSearch
from graphify.backends.select import get_backend


def test_defaults_to_file_backend_when_unset(tmp_path, monkeypatch):
    monkeypatch.delenv("GRAPHIFY_BACKEND", raising=False)
    graph_path = str(tmp_path / "graph.json")
    store, search_factory = get_backend(graph_path)
    assert isinstance(store, FileGraphStore)


def test_elasticsearch_backend_not_yet_available_raises_clear_error(tmp_path, monkeypatch):
    monkeypatch.setenv("GRAPHIFY_BACKEND", "elasticsearch")
    graph_path = str(tmp_path / "graph.json")
    with pytest.raises(RuntimeError, match="not yet available"):
        get_backend(graph_path)
