"""Unit tests for register_cli.session_init."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from register_cli.common import ConfigError
from register_cli.session_init import init_session, prune_empty_stubs
from register_cli.validator import validate_repo


def _seed(tmp_path: Path) -> tuple[Path, Path]:
    repo = tmp_path / "repo"
    cfg_dir = tmp_path / "cfg"
    (repo / "catalogue").mkdir(parents=True)
    cfg_dir.mkdir(parents=True)
    (repo / "register.json").write_text(
        json.dumps({"repo_role": "zento", "schema_version": 2, "state_md_max_lines": 80}),
        encoding="utf-8",
    )
    (repo / "catalogue" / "subjects.json").write_text(
        json.dumps(
            [
                {
                    "id": "alpha",
                    "name": "Alpha",
                    "active": False,
                    "clinical": False,
                    "workspace_roots": [],
                    "code_repos": [],
                    "key_artifacts": [],
                }
            ]
        ),
        encoding="utf-8",
    )
    (cfg_dir / "config.json").write_text(json.dumps({"machine": "desktop-test"}), encoding="utf-8")
    (cfg_dir / "cwd-map.json").write_text(
        json.dumps(
            {
                "rules": [
                    {"pattern": "D:/Work/Alpha", "target_repo": "zento", "subject": "alpha"},
                    {"pattern": "D:/Personal/Home", "target_repo": "personal", "subject": "home"},
                ]
            }
        ),
        encoding="utf-8",
    )
    return repo, cfg_dir


def test_init_session_and_prune_empty(tmp_path: Path) -> None:
    repo, cfg_dir = _seed(tmp_path)
    out = init_session(
        repo_root=repo,
        subject="alpha",
        provider="antigravity",
        cwd="D:\\Work\\Alpha\\sub",
        config_dir=cfg_dir,
    )
    assert out.is_file()
    assert validate_repo(repo)["errors"] == []

    # Rejects mismatched repo_role
    with pytest.raises(ConfigError):
        init_session(
            repo_root=repo,
            subject="alpha",
            provider="codex",
            cwd="D:\\Personal\\Home",
            config_dir=cfg_dir,
        )

    # Prunes abandoned default stub
    removed = prune_empty_stubs(repo, subject="alpha")
    assert len(removed) == 1
    assert not out.exists()
