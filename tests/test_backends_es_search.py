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


def _hit(node_id: str, score: float, deleted: bool = False, repo_tag: str = "acme/widgets") -> dict:
    return {
        "_id": f"{repo_tag}:{node_id}",
        "_score": score,
        "_source": {"node_id": node_id, "deleted": deleted, "repo_tag": repo_tag},
    }


def _filter_clauses(kwargs: dict) -> list[dict]:
    """Pulls the bool filter clause list out of either search() (retriever)
    or find_node() (plain query) call kwargs, tolerating a single dict for
    backwards compat with call sites that haven't been touched.
    """
    if "retriever" in kwargs:
        query = kwargs["retriever"]["rrf"]["retrievers"][0]["standard"]["query"]
    else:
        query = kwargs["query"]
    clauses = query["bool"]["filter"]
    return clauses if isinstance(clauses, list) else [clauses]


class _FilteringFakeClient(_FakeClient):
    """A fake ES client that actually honors the query's bool filter clauses
    (only for the simple `term` filters this module emits), so tests can
    seed a mix of deleted/non-deleted hits and assert the wrong ones never
    come back — a plain hits-passthrough fake (like _FakeClient above)
    can't catch a regression where the `deleted: False` filter clause is
    silently dropped from a query, since it returns whatever hits it was
    seeded with regardless of what was queried.
    """

    def search(self, **kwargs):
        self.last_search_kwargs = kwargs
        clauses = _filter_clauses(kwargs)
        term_filters = {
            list(clause["term"].keys())[0]: list(clause["term"].values())[0] for clause in clauses
        }
        filtered = [
            hit
            for hit in self._hits
            if all(hit["_source"].get(field) == value for field, value in term_filters.items())
        ]
        return {"hits": {"hits": filtered}}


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
    # never leaks another repo's nodes into this repo's search results, and
    # must also exclude soft-deleted (tombstoned) docs.
    for sub in retriever["rrf"]["retrievers"]:
        query = sub["standard"]["query"]
        assert query["bool"]["filter"] == [
            {"term": {"repo_tag": "acme/widgets"}},
            {"term": {"deleted": False}},
        ]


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
    assert query["bool"]["filter"] == [
        {"term": {"repo_tag": "acme/widgets"}},
        {"term": {"deleted": False}},
    ]


def test_search_empty_question_returns_empty_list():
    client = _FakeClient([])
    search = ElasticTextSearch(client, "graphify-nodes", "acme/widgets")
    assert search.search("") == []


def test_search_excludes_soft_deleted_nodes():
    # Regression test for the critical bug found in final review: a node
    # whose source file was pruned/replaced is soft-deleted (`deleted:
    # True`) in ES but stays in the index until purge_tombstones() runs, up
    # to GRAPHIFY_ES_TOMBSTONE_DAYS later. ElasticGraphStore.load() excludes
    # such docs when building the in-memory nx.Graph, so if search() ever
    # returns a deleted node's id, graphify/serve.py's _query_graph_text()
    # crashes calling _bfs()/_dfs() with a node id that isn't in the graph.
    client = _FilteringFakeClient([_hit("live", 5.0), _hit("gone", 9.0, deleted=True)])
    search = ElasticTextSearch(client, "graphify-nodes", "acme/widgets")
    results = search.search("foo")
    assert results == ["live"]
    assert "gone" not in results


def test_find_node_excludes_soft_deleted_nodes():
    client = _FilteringFakeClient([_hit("live", 10.0), _hit("gone", 20.0, deleted=True)])
    search = ElasticTextSearch(client, "graphify-nodes", "acme/widgets")
    results = search.find_node("FooService")
    assert results == ["live"]
    assert "gone" not in results
