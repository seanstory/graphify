"""Single dispatch point: reads GRAPHIFY_BACKEND and returns the (GraphStore,
TextSearch) pair every consumer should use. Called once per command
invocation, or once at `serve.py` startup.
"""
from __future__ import annotations

import os

from graphify.backends.base import GraphStore, TextSearch
from graphify.backends.file_backend import FileGraphStore, TrigramTextSearch


def get_backend(graph_path: str, *, repo_tag: str | None = None):
    """Return (GraphStore, TextSearch-producing-callable) for the configured backend.

    TextSearch needs a loaded nx.Graph (file backend) or just a repo_tag +
    client (ES backend) to construct — the second element is always a
    zero-or-one-arg callable the caller invokes appropriately per backend;
    for the file backend it's `make_text_search(graph)`, for the ES backend
    it's already a ready ElasticTextSearch instance (constructing it needs
    no graph, only the shared client/index/repo_tag already known to the
    store) wrapped in a callable that ignores its argument for interface
    symmetry with the file backend's factory.

    When `repo_tag` is given (ES backend only), it is passed directly to
    ElasticGraphStore/ElasticTextSearch, skipping derive_repo_tag()'s
    internal cwd-based call. When omitted, derive_repo_tag() runs with no
    arguments, deriving from the process's own cwd as before.
    """
    backend = os.environ.get("GRAPHIFY_BACKEND", "").strip().lower()

    if backend == "elasticsearch":
        from graphify.backends.elasticsearch.client import build_client
        from graphify.backends.elasticsearch.repo_tag import derive_repo_tag
        from graphify.backends.elasticsearch.search import ElasticTextSearch
        from graphify.backends.elasticsearch.store import ElasticGraphStore

        index_prefix = os.environ.get("GRAPHIFY_ES_INDEX_PREFIX", "graphify")
        resolved_repo_tag = repo_tag if repo_tag is not None else derive_repo_tag()
        client = build_client()
        store = ElasticGraphStore(client, index_prefix, resolved_repo_tag)
        search = ElasticTextSearch(client, store._nodes_index, resolved_repo_tag)
        return store, (lambda _graph: search)

    if backend and backend != "file":
        raise RuntimeError(
            f"Unknown GRAPHIFY_BACKEND={backend!r}. Supported values: "
            "'elasticsearch', or unset/'file' for the local graph.json backend."
        )

    store = FileGraphStore(graph_path)
    return store, TrigramTextSearch
