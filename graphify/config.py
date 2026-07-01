"""Loads .env into the process environment. Called once, at process startup,
before any module reads GRAPHIFY_* env vars.
"""
from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv


def load_env() -> None:
    """Load a .env file (searched from cwd upward) into os.environ.

    Existing environment variables always win over .env values (matches
    python-dotenv's default override=False) — a shell-exported var is never
    silently overridden by a stray .env file. A no-op, not an error, when no
    .env file is found.
    """
    load_dotenv(Path.cwd() / ".env")
