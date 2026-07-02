"""ElasticTextSearch: hybrid (lexical + semantic) node resolution, replacing
the trigram/IDF scorer for the Elasticsearch backend.
"""
from __future__ import annotations


def _repo_filter(repo_tag: str) -> list[dict]:
    """Filter clauses scoping a query to a repo's live (non-deleted) docs.

    Always include the `deleted: False` term alongside `repo_tag` — nodes/
    edges are soft-deleted (`deleted: True`) on prune/replace and only hard-
    deleted later by purge_tombstones(), so any query that omits this filter
    will keep returning tombstoned docs' node_ids for up to
    GRAPHIFY_ES_TOMBSTONE_DAYS days after their source file was removed.
    graphify/serve.py then feeds those ids straight into nx BFS/DFS, which
    raises NetworkXError since ElasticGraphStore.load() excludes deleted docs
    from the in-memory graph.
    """
    return [{"term": {"repo_tag": repo_tag}}, {"term": {"deleted": False}}]


class ElasticTextSearch:
    def __init__(self, client, nodes_index: str, repo_tag: str) -> None:
        self._client = client
        self._nodes_index = nodes_index
        self._repo_tag = repo_tag

    def search(self, question: str, top_k: int = 3) -> list[str]:
        question = question.strip()
        if not question:
            return []

        lexical_query = {
            "bool": {
                "must": {
                    "multi_match": {
                        "query": question,
                        "fields": ["label", "label.fuzzy", "label.keyword^2", "source_file"],
                    }
                },
                "filter": _repo_filter(self._repo_tag),
            }
        }
        semantic_query = {
            "bool": {
                "must": {"semantic": {"field": "label.semantic", "query": question}},
                "filter": _repo_filter(self._repo_tag),
            }
        }
        retriever = {
            "rrf": {
                "retrievers": [
                    {"standard": {"query": lexical_query}},
                    {"standard": {"query": semantic_query}},
                ]
            }
        }
        response = self._client.search(
            index=self._nodes_index,
            retriever=retriever,
            size=top_k,
        )
        return [hit["_source"]["node_id"] for hit in response["hits"]["hits"]]

    def find_node(self, label: str) -> list[str]:
        label = label.strip()
        if not label:
            return []

        query = {
            "bool": {
                "should": [
                    {"term": {"label.keyword": {"value": label, "boost": 10.0}}},
                    {"match_phrase_prefix": {"label.fuzzy": {"query": label, "boost": 3.0}}},
                    {"match": {"label.fuzzy": label}},
                ],
                "filter": _repo_filter(self._repo_tag),
                "minimum_should_match": 1,
            }
        }
        response = self._client.search(index=self._nodes_index, query=query, size=10)
        return [hit["_source"]["node_id"] for hit in response["hits"]["hits"]]
