"""get_backend() dispatches on GRAPHIFY_BACKEND; defaults to the file backend."""
import pytest

from graphify.backends.file_backend import FileGraphStore, TrigramTextSearch
from graphify.backends.select import get_backend


def test_defaults_to_file_backend_when_unset(tmp_path, monkeypatch):
    monkeypatch.delenv("GRAPHIFY_BACKEND", raising=False)
    graph_path = str(tmp_path / "graph.json")
    store, search_factory = get_backend(graph_path)
    assert isinstance(store, FileGraphStore)


@pytest.mark.integration
def test_elasticsearch_backend_constructs_when_configured(tmp_path, monkeypatch):
    monkeypatch.setenv("GRAPHIFY_BACKEND", "elasticsearch")
    monkeypatch.setenv("GRAPHIFY_ES_URL", "https://localhost:9200")
    monkeypatch.setenv("GRAPHIFY_ES_USERNAME", "elastic_serverless")
    monkeypatch.setenv("GRAPHIFY_ES_PASSWORD", "changeme")
    monkeypatch.setenv("GRAPHIFY_ES_REPO_TAG", "acme/widgets")

    from graphify.backends.elasticsearch.store import ElasticGraphStore

    graph_path = str(tmp_path / "graph.json")
    store, search_factory = get_backend(graph_path)
    assert isinstance(store, ElasticGraphStore)
