"""repo_tag derivation: explicit env override > git remote > directory basename."""
import subprocess

import pytest

from graphify.backends.elasticsearch.repo_tag import derive_repo_tag


def test_explicit_env_override_wins(tmp_path, monkeypatch):
    monkeypatch.setenv("GRAPHIFY_ES_REPO_TAG", "my-custom-tag")
    assert derive_repo_tag(str(tmp_path)) == "my-custom-tag"


def test_derives_from_git_remote(tmp_path, monkeypatch):
    monkeypatch.delenv("GRAPHIFY_ES_REPO_TAG", raising=False)
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(
        ["git", "remote", "add", "origin", "https://github.com/acme/widgets.git"],
        cwd=tmp_path, check=True, capture_output=True,
    )
    assert derive_repo_tag(str(tmp_path)) == "acme/widgets"


def test_falls_back_to_directory_basename_when_no_git_remote(tmp_path, monkeypatch):
    monkeypatch.delenv("GRAPHIFY_ES_REPO_TAG", raising=False)
    project_dir = tmp_path / "my-project"
    project_dir.mkdir()
    assert derive_repo_tag(str(project_dir)) == "my-project"
