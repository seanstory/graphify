"""Tests for graphify.config — .env loading."""
import os
from pathlib import Path

import pytest

from graphify.config import load_env


def test_load_env_reads_dotenv_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("GRAPHIFY_TEST_VAR=from_dotenv\n", encoding="utf-8")
    monkeypatch.delenv("GRAPHIFY_TEST_VAR", raising=False)

    load_env()

    assert os.environ.get("GRAPHIFY_TEST_VAR") == "from_dotenv"
    del os.environ["GRAPHIFY_TEST_VAR"]


def test_load_env_does_not_override_existing_env_var(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("GRAPHIFY_TEST_VAR=from_dotenv\n", encoding="utf-8")
    monkeypatch.setenv("GRAPHIFY_TEST_VAR", "from_shell")

    load_env()

    assert os.environ.get("GRAPHIFY_TEST_VAR") == "from_shell"
    del os.environ["GRAPHIFY_TEST_VAR"]


def test_load_env_no_dotenv_file_is_a_noop(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # No .env file exists in tmp_path. Should not raise.
    load_env()


def test_load_env_searches_upward_from_subdirectory(tmp_path, monkeypatch):
    """Verify that load_env() searches from cwd upward for .env file.

    This test creates .env in a parent directory and cd into a subdirectory
    that has no .env, then calls load_env(). The upward search should find
    the parent's .env and load its variables.
    """
    # Create parent directory with .env
    parent_dir = tmp_path / "parent"
    parent_dir.mkdir()
    (parent_dir / ".env").write_text("GRAPHIFY_UPWARD_TEST_VAR=found_in_parent\n", encoding="utf-8")

    # Create subdirectory without .env
    sub_dir = parent_dir / "subdir"
    sub_dir.mkdir()

    # Change to subdirectory and load env
    monkeypatch.chdir(sub_dir)
    monkeypatch.delenv("GRAPHIFY_UPWARD_TEST_VAR", raising=False)

    load_env()

    # Verify the parent's env var was loaded
    assert os.environ.get("GRAPHIFY_UPWARD_TEST_VAR") == "found_in_parent"
    del os.environ["GRAPHIFY_UPWARD_TEST_VAR"]
