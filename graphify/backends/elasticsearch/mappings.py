"""Index mapping/settings definitions for graphify's two ES indices, and
idempotent index creation.
"""
from __future__ import annotations

NODES_MAPPING: dict = {
    "properties": {
        "node_id": {"type": "keyword"},
        "repo_tag": {"type": "keyword"},
        "label": {
            "type": "text",
            "fields": {
                "keyword": {"type": "keyword", "ignore_above": 512},
                "fuzzy": {"type": "text", "analyzer": "standard"},
                "semantic": {"type": "semantic_text"},
            },
        },
        "norm_label": {"type": "keyword"},
        "source_file": {"type": "keyword"},
        "source_location": {"type": "keyword"},
        "file_type": {"type": "keyword"},
        "community": {"type": "integer"},
        "community_name": {"type": "keyword"},
        "degree": {"type": "integer"},
        "metadata": {"type": "flattened"},
        "updated_at": {"type": "date"},
        "deleted": {"type": "boolean"},
    }
}

EDGES_MAPPING: dict = {
    "properties": {
        "repo_tag": {"type": "keyword"},
        "source": {"type": "keyword"},
        "target": {"type": "keyword"},
        "relation": {"type": "keyword"},
        "confidence": {"type": "keyword"},
        "context": {"type": "keyword"},
        "weight": {"type": "float"},
        "source_file": {"type": "keyword"},
        "source_location": {"type": "keyword"},
        "metadata": {"type": "flattened"},
        "updated_at": {"type": "date"},
        "deleted": {"type": "boolean"},
    }
}


def ensure_indices(client, index_prefix: str) -> tuple[str, str]:
    """Create <prefix>-nodes / <prefix>-edges if they don't already exist.

    Safe to call on every backend init — checks existence before creating,
    so it never fails or overwrites an existing mapping on repeat calls.
    """
    nodes_index = f"{index_prefix}-nodes"
    edges_index = f"{index_prefix}-edges"

    if not client.indices.exists(index=nodes_index):
        client.indices.create(index=nodes_index, mappings=NODES_MAPPING)
    if not client.indices.exists(index=edges_index):
        client.indices.create(index=edges_index, mappings=EDGES_MAPPING)

    return nodes_index, edges_index
