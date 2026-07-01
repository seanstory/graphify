"""Derives the repo_tag used to scope every ES document to one repo.

Precedence: GRAPHIFY_ES_REPO_TAG env var > `git remote get-url origin`
(parsed to "org/repo") > working directory basename.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path


def _parse_remote_url(url: str) -> str | None:
    """Extract "org/repo" from a git remote URL (https or ssh form)."""
    url = url.strip()
    if url.endswith(".git"):
        url = url[: -len(".git")]
    # https://github.com/org/repo  or  git@github.com:org/repo
    match = re.search(r"[/:]([^/:]+/[^/:]+)$", url)
    return match.group(1) if match else None


def derive_repo_tag(cwd: str | None = None) -> str:
    override = os.environ.get("GRAPHIFY_ES_REPO_TAG")
    if override:
        return override

    cwd = cwd or os.getcwd()
    try:
        result = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0 and result.stdout.strip():
            parsed = _parse_remote_url(result.stdout)
            if parsed:
                return parsed
    except (OSError, subprocess.SubprocessError):
        pass

    return Path(cwd).name
