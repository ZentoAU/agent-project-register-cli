"""Unit tests for register_cli.validator."""
from __future__ import annotations

import json
from pathlib import Path

from register_cli.validator import validate_repo


def _seed_repo(tmp_path: Path, active: bool = True) -> Path:
    (tmp_path / "register.json").write_text(
        json.dumps({"repo_role": "zento", "schema_version": 2, "state_md_max_lines": 80}),
        encoding="utf-8",
    )
    (tmp_path / "catalogue").mkdir()
    (tmp_path / "catalogue" / "subjects.json").write_text(
        json.dumps(
            [
                {
                    "id": "alpha-project",
                    "name": "Alpha Project",
                    "active": active,
                    "clinical": False,
                    "workspace_roots": ["alpha"],
                    "code_repos": [],
                    "key_artifacts": [],
                }
            ]
        ),
        encoding="utf-8",
    )
    (tmp_path / "projects" / "alpha-project" / "sessions").mkdir(parents=True)
    return tmp_path


def _valid_state(extra_lines: int = 0) -> str:
    base = [
        "# Alpha Project State",
        "",
        "## Updated",
        "2026-12-10T08:00:00Z | codex | desktop-main",
        "",
        "## Current Status",
        "Active.",
        "",
        "## Active Decisions",
        "- Decision 1.",
        "",
        "## Open Tasks / Blockers",
        "- None.",
        "",
        "## Key Artifacts",
        "- None.",
    ]
    base.extend(["- padding"] * extra_lines)
    return "\n".join(base) + "\n"


def test_state_md_80_lines_passes_81_fails(tmp_path: Path) -> None:
    repo = _seed_repo(tmp_path)
    state_path = repo / "projects" / "alpha-project" / "STATE.md"
    state_path.write_text(_valid_state(extra_lines=64), encoding="utf-8")
    assert len(state_path.read_text(encoding="utf-8").splitlines()) == 80
    assert validate_repo(repo)["errors"] == []

    state_path.write_text(_valid_state(extra_lines=65), encoding="utf-8")
    assert len(state_path.read_text(encoding="utf-8").splitlines()) == 81
    errs = validate_repo(repo)["errors"]
    assert any("exceeds max lines" in e for e in errs)


def test_frozen_v1_exemption_and_partial_limitations(tmp_path: Path) -> None:
    repo = _seed_repo(tmp_path, active=False)
    v1_id = "019f18a2-6243-7102-98d2-e4d2af23b5a7"
    (repo / "catalogue" / "legacy-v1").mkdir()
    (repo / "catalogue" / "legacy-v1" / "alpha-project-01.json").write_text(
        json.dumps([{"id": v1_id, "subject": "alpha-project", "title": "Legacy"}]),
        encoding="utf-8",
    )
    (repo / "projects" / "alpha-project" / "sessions" / f"{v1_id}.md").write_text(
        "# Legacy Report\n\nNo frontmatter here.\n", encoding="utf-8"
    )
    res = validate_repo(repo)
    assert res["errors"] == []
    assert res["v1_legacy_sessions"] == 1

    # Unregistered frontmatter-less file fails
    bad_id = "019f18a2-6243-7102-98d2-e4d2af23b5a8"
    (repo / "projects" / "alpha-project" / "sessions" / f"{bad_id}.md").write_text(
        "# Unregistered\n", encoding="utf-8"
    )
    errs = validate_repo(repo)["errors"]
    assert any("missing v2 YAML frontmatter" in e for e in errs)

    # Partial v2 session with empty limitations fails
    (repo / "projects" / "alpha-project" / "sessions" / f"{bad_id}.md").write_text(
        f"""---
schema_version: 2
id: "{bad_id}"
subject: "alpha-project"
title: "Partial test"
provider: "codex"
machine: "desktop-main"
source_updated_at: "2026-12-10T08:00:00Z"
review_status: "partial"
delivery_state: "partial"
delivery_note: "Incomplete"
limitations: []
---
# Partial test
""",
        encoding="utf-8",
    )
    errs = validate_repo(repo)["errors"]
    assert any("limitations" in e for e in errs)


def test_broken_relative_link_and_unavailable_exempt(tmp_path: Path) -> None:
    repo = _seed_repo(tmp_path, active=False)
    (repo / "projects" / "unavailable" / "sessions").mkdir(parents=True)
    (repo / "projects" / "alpha-project" / "README.md").write_text(
        "# Alpha\n\nSee [missing](./does-not-exist.md).\n", encoding="utf-8"
    )
    errs = validate_repo(repo)["errors"]
    assert any("Broken relative link" in e for e in errs)
    assert not any("unavailable" in e for e in errs)
