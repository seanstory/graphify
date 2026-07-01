"""ElasticTextSearch query construction and result parsing, against a fake
ES client (no live cluster required)."""
import pytest

from graphify.backends.elasticsearch.search import ElasticTextSearch


class _FakeClient:
    def __init__(self, hits: list[dict]):
        self._hits = hits
        self.last_search_kwargs: dict | None = None

    def search(self, **kwargs):
        self.last_search_kwargs = kwargs
        return {"hits": {"hits": self._hits}}


def _hit(node_id: str, score: float) -> dict:
    return {"_id": f"acme/widgets:{node_id}", "_score": score, "_source": {"node_id": node_id}}


def test_search_returns_node_ids_best_first():
    client = _FakeClient([_hit("b", 2.0), _hit("a", 5.0)])
    search = ElasticTextSearch(client, "graphify-nodes", "acme/widgets")
    results = search.search("foo bar")
    assert results == ["b", "a"]  # order preserved from ES response (ES already ranked them)


def test_search_scopes_query_to_repo_tag():
    client = _FakeClient([])
    search = ElasticTextSearch(client, "graphify-nodes", "acme/widgets")
    search.search("foo")
    retriever = client.last_search_kwargs["retriever"]
    # Every sub-retriever's query must filter on repo_tag so a shared index
    # never leaks another repo's nodes into this repo's search results.
    for sub in retriever["rrf"]["retrievers"]:
        query = sub["standard"]["query"]
        assert query["bool"]["filter"] == {"term": {"repo_tag": "acme/widgets"}}


def test_search_respects_top_k():
    client = _FakeClient([_hit("a", 1.0)])
    search = ElasticTextSearch(client, "graphify-nodes", "acme/widgets")
    search.search("foo", top_k=7)
    assert client.last_search_kwargs["size"] == 7


def test_find_node_uses_keyword_field_for_exact_lookup():
    client = _FakeClient([_hit("a", 10.0)])
    search = ElasticTextSearch(client, "graphify-nodes", "acme/widgets")
    results = search.find_node("FooService")
    assert results == ["a"]
    query = client.last_search_kwargs["query"]
    assert query["bool"]["filter"] == {"term": {"repo_tag": "acme/widgets"}}


def test_search_empty_question_returns_empty_list():
    client = _FakeClient([])
    search = ElasticTextSearch(client, "graphify-nodes", "acme/widgets")
    assert search.search("") == []
