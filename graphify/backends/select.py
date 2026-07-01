"""Single dispatch point: reads GRAPHIFY_BACKEND and returns the (GraphStore,
TextSearch) pair every consumer should use. Called once per command
invocation, or once at `serve.py` startup.
"""
from __future__ import annotations

import os

from graphify.backends.base import GraphStore, TextSearch
from graphify.backends.file_backend import FileGraphStore, TrigramTextSearch


def get_backend(graph_path: str) -> tuple[GraphStore, "TextSearchFactory"]:
    """Return (GraphStore, TextSearch-producing-callable) for the configured backend.

    TextSearch needs a loaded nx.Graph to construct (it indexes over it), so
    the second element is a callable `make_text_search(graph) -> TextSearch`
    rather than a ready instance — the caller loads the graph via the
    GraphStore first, then builds the TextSearch from that graph.
    """
    backend = os.environ.get("GRAPHIFY_BACKEND", "").strip().lower()
    if backend == "elasticsearch":
        raise RuntimeError(
            "GRAPHIFY_BACKEND=elasticsearch is not yet available in this build. "
            "Unset GRAPHIFY_BACKEND to use the local file backend."
        )
    if backend and backend != "file":
        raise RuntimeError(
            f"Unknown GRAPHIFY_BACKEND={backend!r}. Supported values: "
            "'elasticsearch', or unset/'file' for the local graph.json backend."
        )
    store = FileGraphStore(graph_path)
    return store, TrigramTextSearch
