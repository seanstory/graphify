"""Index mapping shape and idempotent creation, against a fake ES client
(no live cluster required for this test file)."""
import pytest

from graphify.backends.elasticsearch.mappings import (
    NODES_MAPPING,
    EDGES_MAPPING,
    ensure_indices,
)


class _FakeIndicesClient:
    def __init__(self):
        self.existing: set[str] = set()
        self.created: list[tuple[str, dict]] = []

    def exists(self, *, index: str) -> bool:
        return index in self.existing

    def create(self, *, index: str, mappings: dict, **kwargs) -> None:
        self.created.append((index, mappings))
        self.existing.add(index)


class _FakeClient:
    def __init__(self):
        self.indices = _FakeIndicesClient()


def test_nodes_mapping_has_semantic_and_keyword_label_subfields():
    label_fields = NODES_MAPPING["properties"]["label"]["fields"]
    assert label_fields["keyword"]["type"] == "keyword"
    assert label_fields["fuzzy"]["type"] == "text"
    assert label_fields["semantic"]["type"] == "semantic_text"


def test_nodes_mapping_has_repo_tag_updated_at_deleted():
    props = NODES_MAPPING["properties"]
    assert props["repo_tag"]["type"] == "keyword"
    assert props["updated_at"]["type"] == "date"
    assert props["deleted"]["type"] == "boolean"


def test_edges_mapping_has_repo_tag_and_relation():
    props = EDGES_MAPPING["properties"]
    assert props["repo_tag"]["type"] == "keyword"
    assert props["relation"]["type"] == "keyword"
    assert props["source"]["type"] == "keyword"
    assert props["target"]["type"] == "keyword"


def test_ensure_indices_creates_both_when_absent():
    client = _FakeClient()
    nodes_idx, edges_idx = ensure_indices(client, "graphify")
    assert nodes_idx == "graphify-nodes"
    assert edges_idx == "graphify-edges"
    assert {name for name, _ in client.indices.created} == {"graphify-nodes", "graphify-edges"}


def test_ensure_indices_is_idempotent_when_already_present():
    client = _FakeClient()
    client.indices.existing = {"graphify-nodes", "graphify-edges"}
    ensure_indices(client, "graphify")
    assert client.indices.created == []
