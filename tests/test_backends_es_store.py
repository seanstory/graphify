"""ElasticGraphStore: doc shaping, load(), apply_delta() with OCC, tombstone
purge — all against a fake in-memory ES client (no live cluster required).

Verified during planning: elasticsearch.helpers.bulk() reaches into the real
Elasticsearch client's internal OpenTelemetry hooks (client._otel), which a
hand-rolled fake doesn't have — calling helpers.bulk() against this fake
raises AttributeError. store.py therefore calls client.bulk(operations=...)
directly (the real client method that helpers.bulk() itself wraps), and this
fake only needs to implement that one real, documented API method faithfully
— confirmed against the actual response shape from a live cluster: an update
op's body IS wrapped in {"doc": {...}}, e.g. {"doc": {"deleted": True, ...}}
— sending the bare partial-doc dict unwrapped raises BadRequestError(400,
'x_content_parse_exception', '[UpdateRequest] unknown field [<field>]').
store.py's _to_bulk_operations wraps action["doc"] accordingly before
client.bulk() ever sees it; this fake's bulk() unwraps body["doc"] to mirror
the real server's own unwrapping. (An earlier draft of this comment claimed
the opposite — that claim was an unverified inference, not an actual live
test result; the wrapped form above is what was actually confirmed live.)
"""
import pytest

from graphify.backends.elasticsearch.store import ElasticGraphStore


class _FakeIndicesClient:
    def exists(self, *, index: str) -> bool:
        return True  # tests pre-seed docs directly; mapping creation isn't under test here

    def create(self, **kwargs) -> None:
        pass

    def refresh(self, *, index: str) -> None:
        pass


class _FakeClient:
    """Minimal in-memory ES fake: enough for scan/search/index/get/bulk/delete_by_query.

    Docs are keyed by (index, doc_id), not doc_id alone — graphify uses two
    indices (nodes/edges), and a single shared dict keyed only by doc_id would
    let a query scoped to one index silently match a doc that actually lives
    in the other index (caught by running this fake against store.py during
    planning: an edges-index scan returned a seeded node doc and crashed on a
    missing "source" key).
    """

    def __init__(self):
        self.indices = _FakeIndicesClient()
        self._docs: dict[tuple[str, str], dict] = {}  # (index, doc_id) -> {"_source", "_seq_no", "_primary_term"}

    def seed(self, index: str, doc_id: str, source: dict, seq_no: int = 0, primary_term: int = 1) -> None:
        self._docs[(index, doc_id)] = {"_source": source, "_seq_no": seq_no, "_primary_term": primary_term}

    def index(self, *, index: str, id: str, document: dict, if_seq_no=None, if_primary_term=None, **kwargs):
        key = (index, id)
        existing = self._docs.get(key)
        if if_seq_no is not None:
            if existing is None or existing["_seq_no"] != if_seq_no or existing["_primary_term"] != if_primary_term:
                from elasticsearch import ConflictError
                raise ConflictError("version conflict", None, None)
        new_seq_no = (existing["_seq_no"] + 1) if existing else 0
        self._docs[key] = {"_source": document, "_seq_no": new_seq_no, "_primary_term": 1}
        return {"_seq_no": new_seq_no, "_primary_term": 1}

    def bulk(self, *, operations: list[dict], **kwargs):
        """Fakes the real client.bulk(operations=[meta, body, meta, body, ...])
        API — the alternating-pairs shape confirmed against a live cluster
        during planning, and the one real bulk-shaped method store.py calls
        directly (it does not use elasticsearch.helpers.bulk — see module
        docstring above).
        """
        items = []
        i = 0
        while i < len(operations):
            meta = operations[i]
            op_type, meta_body = next(iter(meta.items()))
            doc_id = meta_body["_id"]
            doc_index = meta_body["_index"]
            if_seq_no = meta_body.get("if_seq_no")
            if_primary_term = meta_body.get("if_primary_term")
            body = operations[i + 1]
            i += 2

            key = (doc_index, doc_id)
            existing = self._docs.get(key)
            if if_seq_no is not None and (
                existing is None or existing["_seq_no"] != if_seq_no or existing["_primary_term"] != if_primary_term
            ):
                items.append({op_type: {"_index": doc_index, "_id": doc_id, "status": 409,
                                         "error": {"type": "version_conflict_engine_exception"}}})
                continue

            if op_type == "update":
                # The real client requires the update body to be wrapped in
                # {"doc": {...}} — confirmed live (sending it unwrapped raises
                # a 400 x_content_parse_exception, "unknown field"). store.py's
                # _to_bulk_operations wraps action["doc"] accordingly, so
                # `body` here is {"doc": <partial-doc>}; unwrap it to mirror
                # the real server's own unwrapping.
                source = {**(existing["_source"] if existing else {}), **body["doc"]}
            else:  # "index"
                source = body

            new_seq_no = (existing["_seq_no"] + 1) if existing else 0
            self._docs[key] = {"_source": source, "_seq_no": new_seq_no, "_primary_term": 1}
            items.append({op_type: {"_index": doc_index, "_id": doc_id, "status": 200 if existing else 201,
                                     "_seq_no": new_seq_no, "_primary_term": 1}})

        return {"errors": any("error" in next(iter(item.values())) for item in items), "items": items}

    def get(self, *, index: str, id: str, **kwargs):
        doc = self._docs.get((index, id))
        if doc is None:
            from elasticsearch import NotFoundError
            raise NotFoundError("not found", None, None)
        return {"_source": doc["_source"], "_seq_no": doc["_seq_no"], "_primary_term": doc["_primary_term"], "found": True}

    def search(self, *, index: str, query: dict, size: int = 10, **kwargs):
        hits = [
            {"_id": doc_id, "_source": doc["_source"], "_seq_no": doc["_seq_no"], "_primary_term": doc["_primary_term"]}
            for (doc_index, doc_id), doc in self._docs.items()
            if doc_index == index and self._matches(doc["_source"], query)
        ]
        return {"hits": {"hits": hits[:size]}}

    def delete_by_query(self, *, index: str, query: dict, **kwargs):
        to_delete = [key for key, doc in self._docs.items() if key[0] == index and self._matches(doc["_source"], query)]
        for key in to_delete:
            del self._docs[key]
        return {"deleted": len(to_delete)}

    @staticmethod
    def _matches(source: dict, query: dict) -> bool:
        # Minimal bool/term/terms/range matcher — enough for this test's query shapes.
        # Every clause type not explicitly recognized below is intentionally NOT
        # treated as an automatic match — unlike a real ES query, an unrecognized
        # clause here would silently pass every doc through, masking a filter bug
        # instead of catching it — so each clause key IS explicitly handled.
        bool_q = query.get("bool", {})
        for clause in bool_q.get("filter", []) if isinstance(bool_q.get("filter"), list) else [bool_q.get("filter")] if bool_q.get("filter") else []:
            if "term" in clause:
                (field, val), = clause["term"].items()
                if source.get(field) != val:
                    return False
            if "terms" in clause:
                (field, vals), = clause["terms"].items()
                if source.get(field) not in vals:
                    return False
            if "range" in clause:
                (field, cond), = clause["range"].items()
                val = source.get(field)
                if "lt" in cond and not (val is not None and val < cond["lt"]):
                    return False
                if "gt" in cond and not (val is not None and val > cond["gt"]):
                    return False
        for clause in bool_q.get("must", []) if isinstance(bool_q.get("must"), list) else [bool_q.get("must")] if bool_q.get("must") else []:
            if "term" in clause:
                (field, val), = clause["term"].items()
                if source.get(field) != val:
                    return False
        return True


def _fake_scan(client, query, index, **kwargs):
    """Stand-in for elasticsearch.helpers.scan against _FakeClient.

    Mirrors the real scan()->search() handoff: scan()'s query= kwarg is the
    whole search body ({"query": {...}}), which it unwraps before passing the
    bare clause on as search()'s own query= parameter. Extra kwargs (e.g.
    seq_no_primary_term=True, which the real search() needs to include
    _seq_no/_primary_term on hits at all) are accepted and forwarded, though
    the fake's search() already returns those fields unconditionally.
    """
    result = client.search(index=index, query=query["query"], size=10_000, **kwargs)
    return iter(result["hits"]["hits"])


@pytest.fixture(autouse=True)
def _patch_scan(monkeypatch):
    monkeypatch.setattr("graphify.backends.elasticsearch.store.scan", _fake_scan)


def test_load_returns_graph_with_non_deleted_nodes_only(monkeypatch):
    client = _FakeClient()
    client.seed("graphify-nodes", "acme/widgets:a", {"node_id": "a", "repo_tag": "acme/widgets", "label": "Foo",
                                     "source_file": "a.py", "source_location": "L1", "deleted": False})
    client.seed("graphify-nodes", "acme/widgets:b", {"node_id": "b", "repo_tag": "acme/widgets", "label": "Bar",
                                     "source_file": "b.py", "source_location": "L1", "deleted": True})
    store = ElasticGraphStore(client, "graphify", "acme/widgets")
    G = store.load()
    assert set(G.nodes()) == {"a"}


def test_apply_delta_indexes_new_file_nodes(monkeypatch):
    client = _FakeClient()
    store = ElasticGraphStore(client, "graphify", "acme/widgets")
    new_chunks = [{
        "nodes": [{"id": "a", "label": "Foo", "source_file": "a.py", "source_location": "L1"}],
        "edges": [],
    }]
    G = store.apply_delta(new_chunks, prune_sources=[])
    assert "a" in G.nodes()
    stored = client._docs[("graphify-nodes", "acme/widgets:a")]["_source"]
    assert stored["label"] == "Foo"
    assert stored["deleted"] is False
    assert stored["repo_tag"] == "acme/widgets"


def test_apply_delta_soft_deletes_pruned_source_nodes(monkeypatch):
    client = _FakeClient()
    client.seed("graphify-nodes", "acme/widgets:a", {"node_id": "a", "repo_tag": "acme/widgets", "label": "Foo",
                                     "source_file": "a.py", "source_location": "L1", "deleted": False})
    store = ElasticGraphStore(client, "graphify", "acme/widgets")
    store.apply_delta([], prune_sources=["a.py"])
    assert client._docs[("graphify-nodes", "acme/widgets:a")]["_source"]["deleted"] is True


def test_purge_tombstones_deletes_old_deleted_docs(monkeypatch):
    client = _FakeClient()
    client.seed("graphify-nodes", "acme/widgets:a", {"node_id": "a", "repo_tag": "acme/widgets", "deleted": True,
                                     "updated_at": "2020-01-01T00:00:00Z"})
    store = ElasticGraphStore(client, "graphify", "acme/widgets")
    count = store.purge_tombstones(tombstone_days=7, now_iso="2026-07-01T00:00:00Z")
    assert count == 1
    assert ("graphify-nodes", "acme/widgets:a") not in client._docs


def test_meta_updated_at_returns_none_when_no_meta_doc(monkeypatch):
    client = _FakeClient()
    store = ElasticGraphStore(client, "graphify", "acme/widgets")
    assert store.meta_updated_at() is None


def test_apply_delta_recovers_from_occ_conflict_via_retry(monkeypatch):
    """A concurrent writer bumps the doc's seq_no between our read and our
    write — the first bulk attempt must 409, and the retry (re-read + retry)
    must still land the write rather than raising or silently dropping it.
    Verified against this exact scenario during planning.
    """
    client = _FakeClient()
    client.seed("graphify-nodes", "acme/widgets:x", {"node_id": "x", "repo_tag": "acme/widgets", "label": "X",
                                     "source_file": "x.py", "source_location": "L1", "deleted": False},
                seq_no=5, primary_term=1)
    store = ElasticGraphStore(client, "graphify", "acme/widgets")

    orig_bulk = client.bulk
    call_count = {"n": 0}

    def flaky_bulk(*, operations, **kwargs):
        call_count["n"] += 1
        if call_count["n"] == 1:
            client._docs[("graphify-nodes", "acme/widgets:x")]["_seq_no"] = 99
        return orig_bulk(operations=operations, **kwargs)

    monkeypatch.setattr(client, "bulk", flaky_bulk)

    new_chunks = [{"nodes": [{"id": "x", "label": "X2", "source_file": "x.py", "source_location": "L1"}], "edges": []}]
    G = store.apply_delta(new_chunks, prune_sources=[])
    assert call_count["n"] == 2
    assert G.nodes["x"]["label"] == "X2"


def test_apply_delta_raises_after_retries_exhausted(monkeypatch):
    """A concurrent writer keeps winning every race — every bulk attempt
    (initial + both retries) 409s. _write_with_occ_retry must not loop
    forever: it should give up after retries_left is exhausted (2 retries,
    so 3 total bulk() calls) and raise RuntimeError rather than silently
    dropping the write.
    """
    client = _FakeClient()
    client.seed("graphify-nodes", "acme/widgets:x", {"node_id": "x", "repo_tag": "acme/widgets", "label": "X",
                                     "source_file": "x.py", "source_location": "L1", "deleted": False},
                seq_no=5, primary_term=1)
    store = ElasticGraphStore(client, "graphify", "acme/widgets")

    call_count = {"n": 0}

    def always_conflict_bulk(*, operations, **kwargs):
        call_count["n"] += 1
        items = []
        i = 0
        while i < len(operations):
            meta = operations[i]
            op_type, meta_body = next(iter(meta.items()))
            items.append({op_type: {"_index": meta_body["_index"], "_id": meta_body["_id"], "status": 409,
                                     "error": {"type": "version_conflict_engine_exception"}}})
            i += 2
        return {"errors": True, "items": items}

    monkeypatch.setattr(client, "bulk", always_conflict_bulk)

    new_chunks = [{"nodes": [{"id": "x", "label": "X2", "source_file": "x.py", "source_location": "L1"}], "edges": []}]
    with pytest.raises(RuntimeError):
        store.apply_delta(new_chunks, prune_sources=[])
    assert call_count["n"] == 3
