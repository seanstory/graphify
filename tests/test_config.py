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
