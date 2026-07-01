"""Builds and validates an Elasticsearch client from GRAPHIFY_ES_* env vars."""
from __future__ import annotations

import os

from elasticsearch import Elasticsearch


def build_client() -> Elasticsearch:
    """Construct an Elasticsearch client from env vars and verify connectivity.

    Raises RuntimeError with a clear, actionable message if required config
    is missing or the cluster is unreachable — callers must not silently fall
    back to the file backend on failure here.
    """
    url = os.environ.get("GRAPHIFY_ES_URL")
    if not url:
        raise RuntimeError(
            "GRAPHIFY_BACKEND=elasticsearch is set but GRAPHIFY_ES_URL is missing. "
            "Set it in .env (see .env.example)."
        )

    api_key = os.environ.get("GRAPHIFY_ES_API_KEY")
    username = os.environ.get("GRAPHIFY_ES_USERNAME")
    password = os.environ.get("GRAPHIFY_ES_PASSWORD")

    kwargs: dict = {"verify_certs": not url.startswith("https://localhost")}
    if api_key:
        kwargs["api_key"] = api_key
    elif username and password:
        kwargs["basic_auth"] = (username, password)
    else:
        raise RuntimeError(
            "GRAPHIFY_BACKEND=elasticsearch is set but no credentials are configured. "
            "Set GRAPHIFY_ES_API_KEY, or both GRAPHIFY_ES_USERNAME and "
            "GRAPHIFY_ES_PASSWORD, in .env (see .env.example)."
        )

    client = Elasticsearch(url, **kwargs)
    try:
        client.info()
    except Exception as exc:
        raise RuntimeError(
            f"Cannot reach Elasticsearch at {url!r}: {exc}. Check GRAPHIFY_ES_URL "
            "and credentials in .env, or unset GRAPHIFY_BACKEND to use the local "
            "file backend."
        ) from exc

    return client
