"""Backend-agnostic interfaces for graphify's persistence and search layers.

GraphStore owns loading/saving the graph itself (today: a graph.json file;
optionally: Elasticsearch). TextSearch owns resolving a natural-language
question to seed node IDs (today: a hand-rolled trigram/IDF scorer;
optionally: Elasticsearch's hybrid BM25 + semantic_text retrieval).

Everything downstream of these two interfaces — BFS/DFS traversal, shortest
path, community detection, rendering — operates on a plain nx.Graph and does
not know or care which backend produced it.
"""
from __future__ import annotations

from typing import Protocol

import networkx as nx


class GraphStore(Protocol):
    def load(self) -> nx.Graph:
        """Return the current graph as an nx.Graph."""
        ...

    def apply_delta(
        self,
        new_chunks: list[dict],
        prune_sources: list[str] | None = None,
        *,
        directed: bool = False,
        dedup: bool = True,
        dedup_llm_backend: str | None = None,
        root: str | None = None,
    ) -> nx.Graph:
        """Merge new_chunks into the store, dropping prune_sources, and return
        the resulting graph. Mirrors graphify.build.build_merge's signature.
        """
        ...


class TextSearch(Protocol):
    def search(self, question: str, top_k: int = 3) -> list[str]:
        """Return up to top_k node IDs, best match first, for a natural-language
        or keyword question. Empty list if nothing matches.
        """
        ...

    def find_node(self, label: str) -> list[str]:
        """Return node IDs matching a label/ID lookup, ordered by precedence
        (source-path exact > exact > prefix > substring). Empty list if none.
        """
        ...
