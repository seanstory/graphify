"""ElasticGraphStore: Elasticsearch-backed GraphStore. Per-file optimistic
concurrency on writes, soft-delete tombstones, bulk load into nx.Graph.

Uses client.bulk(operations=...) directly rather than
elasticsearch.helpers.bulk() — the helpers.bulk() wrapper reaches into the
real Elasticsearch client's internal OpenTelemetry instrumentation
(client._otel), which only the real client object has; calling it against a
plain client stand-in raises AttributeError. client.bulk() is the real,
documented, lower-level API helpers.bulk() itself calls, and is trivial to
build the alternating operations=[meta, body, ...] pairs for directly (see
_to_bulk_operations below).
"""
from __future__ import annotations

import networkx as nx
from elasticsearch import NotFoundError
from elasticsearch.helpers import scan

from graphify.backends.elasticsearch.mappings import ensure_indices


def _doc_id(repo_tag: str, node_id: str) -> str:
    return f"{repo_tag}:{node_id}"


def _edge_doc_id(repo_tag: str, source: str, target: str, relation: str) -> str:
    return f"{repo_tag}:{source}:{target}:{relation}"


def _meta_doc_id(repo_tag: str) -> str:
    return f"_meta:{repo_tag}"


class ElasticGraphStore:
    def __init__(self, client, index_prefix: str, repo_tag: str) -> None:
        self._client = client
        self._repo_tag = repo_tag
        self._nodes_index, self._edges_index = ensure_indices(client, index_prefix)

    # --- read path -----------------------------------------------------

    def load(self) -> nx.Graph:
        G = nx.DiGraph()
        node_query = {"query": {"bool": {"filter": [{"term": {"repo_tag": self._repo_tag}}, {"term": {"deleted": False}}]}}}
        for hit in scan(self._client, query=node_query, index=self._nodes_index):
            src = hit["_source"]
            node_id = src["node_id"]
            attrs = {k: v for k, v in src.items() if k not in ("node_id", "repo_tag", "deleted", "updated_at")}
            G.add_node(node_id, **attrs)

        edge_query = {"query": {"bool": {"filter": [{"term": {"repo_tag": self._repo_tag}}, {"term": {"deleted": False}}]}}}
        for hit in scan(self._client, query=edge_query, index=self._edges_index):
            src = hit["_source"]
            attrs = {k: v for k, v in src.items() if k not in ("source", "target", "repo_tag", "deleted", "updated_at")}
            G.add_edge(src["source"], src["target"], **attrs)

        return G

    def meta_updated_at(self) -> str | None:
        try:
            doc = self._client.get(index=self._nodes_index, id=_meta_doc_id(self._repo_tag))
        except NotFoundError:
            return None
        return doc["_source"].get("updated_at")

    # --- write path ------------------------------------------------------

    def apply_delta(
        self,
        new_chunks: list[dict],
        prune_sources: list[str] | None = None,
        *,
        directed: bool = False,
        dedup: bool = True,
        dedup_llm_backend: str | None = None,
        root: str | None = None,
        now_iso: str | None = None,
    ) -> nx.Graph:
        """Runs new_chunks through build() first (same dedup/directed/root
        handling build_merge() itself delegates to) so ES only ever receives
        an already-deduplicated node/edge set — writing new_chunks' raw,
        possibly-duplicate dicts straight to ES would silently accumulate
        duplicate docs across repeated `graphify update` runs, since ES has
        no equivalent of build()'s in-memory entity dedup pass.
        """
        from datetime import datetime, timezone

        from graphify.build import build

        now = now_iso or datetime.now(timezone.utc).isoformat()
        prune_sources = prune_sources or []

        new_graph = build(
            new_chunks,
            directed=directed,
            dedup=dedup,
            dedup_llm_backend=dedup_llm_backend,
            root=root,
        )

        affected_files = set(prune_sources)
        for _, data in new_graph.nodes(data=True):
            if data.get("source_file"):
                affected_files.add(data["source_file"])
        for _, _, data in new_graph.edges(data=True):
            if data.get("source_file"):
                affected_files.add(data["source_file"])

        self._write_with_occ_retry(new_graph, prune_sources, affected_files, now, retries_left=2)
        self._touch_meta(now)
        return self.load()

    def _write_with_occ_retry(
        self, new_graph: nx.Graph, prune_sources: list[str], affected_files: set[str], now: str, retries_left: int
    ) -> None:
        node_actions, edge_actions = self._build_actions(new_graph, prune_sources, affected_files, now)
        operations = self._to_bulk_operations(node_actions + edge_actions)
        if not operations:
            return
        # refresh="wait_for" makes the bulk call itself block until the write
        # is refreshed/searchable (confirmed ~5s on this cluster), so the
        # self.load() apply_delta() calls right after this reliably sees the
        # write — plain search/scan visibility otherwise lags a bulk() write
        # by several seconds on this (serverless) cluster. The trade-off
        # (every apply_delta() call now takes on the order of the cluster's
        # refresh interval) is accepted: this isn't a hot/interactive path.
        # _touch_meta()'s separate .index() call intentionally does NOT get
        # the same treatment — it's read back via get()-by-id in
        # meta_updated_at(), which is immediate regardless of refresh state.
        response = self._client.bulk(operations=operations, refresh="wait_for")
        conflicts = [
            op_result
            for item in response.get("items", [])
            for op_result in item.values()
            if op_result.get("status") == 409
        ]
        if conflicts and retries_left > 0:
            self._write_with_occ_retry(new_graph, prune_sources, affected_files, now, retries_left - 1)
        elif conflicts:
            raise RuntimeError(
                f"Elasticsearch write conflict on {len(conflicts)} document(s) after retries. "
                "Another process updated the same file(s) concurrently — re-run the command."
            )

    @staticmethod
    def _to_bulk_operations(actions: list[dict]) -> list[dict]:
        """Converts our _op_type/_index/_id/_source/doc action dicts into the
        alternating metadata/body pairs client.bulk(operations=...) expects.

        Update bodies are wrapped in {"doc": ...} — confirmed live against a
        real cluster: an unwrapped partial-doc dict for an "update" op raises
        BadRequestError(400, 'x_content_parse_exception',
        '[UpdateRequest] unknown field [<field>]'). Index bodies are sent
        bare (no wrapper) — that shape is correct as-is.
        """
        operations: list[dict] = []
        for action in actions:
            op_type = action["_op_type"]
            meta = {"_index": action["_index"], "_id": action["_id"]}
            if "if_seq_no" in action:
                meta["if_seq_no"] = action["if_seq_no"]
                meta["if_primary_term"] = action["if_primary_term"]
            operations.append({op_type: meta})
            operations.append({"doc": action["doc"]} if op_type == "update" else action["_source"])
        return operations

    def _build_actions(
        self, new_graph: nx.Graph, prune_sources: list[str], affected_files: set[str], now: str
    ) -> tuple[list[dict], list[dict]]:
        node_actions: list[dict] = []
        edge_actions: list[dict] = []

        current_by_id = self._current_docs_for_files(self._nodes_index, affected_files)
        current_edge_by_id = self._current_docs_for_files(self._edges_index, affected_files)

        prune_set = set(prune_sources)

        # Soft-delete every current doc whose source_file is affected (either
        # pruned, or about to be replaced by new_graph's contents) —
        # replace-per-source semantics, same as build_merge().
        for doc_id, doc in current_by_id.items():
            node_actions.append({
                "_op_type": "update",
                "_index": self._nodes_index,
                "_id": doc_id,
                "doc": {"deleted": True, "updated_at": now},
                "if_seq_no": doc["_seq_no"],
                "if_primary_term": doc["_primary_term"],
            })
        for doc_id, doc in current_edge_by_id.items():
            edge_actions.append({
                "_op_type": "update",
                "_index": self._edges_index,
                "_id": doc_id,
                "doc": {"deleted": True, "updated_at": now},
                "if_seq_no": doc["_seq_no"],
                "if_primary_term": doc["_primary_term"],
            })

        # Re-index the (already deduplicated) nodes/edges from new_graph,
        # skipping any whose source_file was only pruned, not replaced.
        for node_id, data in new_graph.nodes(data=True):
            if data.get("source_file") in prune_set:
                continue
            doc = {**data, "node_id": node_id, "repo_tag": self._repo_tag, "deleted": False, "updated_at": now}
            node_actions.append({
                "_op_type": "index",
                "_index": self._nodes_index,
                "_id": _doc_id(self._repo_tag, node_id),
                "_source": doc,
            })
        for source, target, data in new_graph.edges(data=True):
            if data.get("source_file") in prune_set:
                continue
            doc = {**data, "source": source, "target": target, "repo_tag": self._repo_tag,
                   "deleted": False, "updated_at": now}
            edge_actions.append({
                "_op_type": "index",
                "_index": self._edges_index,
                "_id": _edge_doc_id(self._repo_tag, source, target, data.get("relation", "")),
                "_source": doc,
            })

        return node_actions, edge_actions

    def _current_docs_for_files(self, index: str, files: set[str]) -> dict[str, dict]:
        if not files:
            return {}
        query = {
            "query": {
                "bool": {
                    "filter": [
                        {"term": {"repo_tag": self._repo_tag}},
                        {"terms": {"source_file": list(files)}},
                        {"term": {"deleted": False}},
                    ]
                }
            }
        }
        return {
            hit["_id"]: {"_seq_no": hit["_seq_no"], "_primary_term": hit["_primary_term"]}
            for hit in scan(self._client, query=query, index=index, seq_no_primary_term=True)
        }

    def _touch_meta(self, now: str) -> None:
        self._client.index(
            index=self._nodes_index,
            id=_meta_doc_id(self._repo_tag),
            document={"repo_tag": self._repo_tag, "updated_at": now},
        )

    # --- tombstone purge --------------------------------------------------

    def purge_tombstones(self, tombstone_days: int = 7, now_iso: str | None = None) -> int:
        from datetime import datetime, timedelta, timezone

        now = datetime.fromisoformat(now_iso) if now_iso else datetime.now(timezone.utc)
        cutoff = (now - timedelta(days=tombstone_days)).isoformat()
        total = 0
        for index in (self._nodes_index, self._edges_index):
            query = {
                "bool": {
                    "filter": [
                        {"term": {"repo_tag": self._repo_tag}},
                        {"term": {"deleted": True}},
                        {"range": {"updated_at": {"lt": cutoff}}},
                    ]
                }
            }
            result = self._client.delete_by_query(index=index, query=query)
            total += result.get("deleted", 0)
        return total
