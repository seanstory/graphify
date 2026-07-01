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
    # Implement upward-search: walk from cwd to root, looking for .env.
    # python-dotenv's find_dotenv() uses the call stack to determine starting
    # directory, which doesn't work reliably in all contexts (pytest, stdin, etc.).
    # Instead, we manually walk up from the current working directory.
    current = Path.cwd()
    while True:
        dotenv_path = current / ".env"
        if dotenv_path.exists():
            load_dotenv(dotenv_path)
            return
        # Move to parent directory
        parent = current.parent
        if parent == current:
            # Reached filesystem root without finding .env
            break
        current = parent

    # No .env file found anywhere; load_dotenv(None) is a no-op per python-dotenv
    load_dotenv()
