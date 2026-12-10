"""Unit tests for register_cli.catalogue_builder."""
from __future__ import annotations

import json
import os
from pathlib import Path

from register_cli.catalogue_builder import build_catalogue


def test_deterministic_build_and_v2_override(tmp_path: Path) -> None:
    (tmp_path / "register.json").write_text(
        json.dumps({"repo_role": "zento", "schema_version": 2, "state_md_max_lines": 80}),
        encoding="utf-8",
    )
    (tmp_path / "catalogue" / "legacy-v1").mkdir(parents=True)
    (tmp_path / "catalogue" / "subjects.json").write_text(
        json.dumps(
            [
                {
                    "id": "alpha",
                    "name": "Alpha",
                    "active": True,
                    "clinical": False,
                    "workspace_roots": [],
                    "code_repos": [],
                    "key_artifacts": [],
                }
            ]
        ),
        encoding="utf-8",
    )
    sid = "019f18a2-6243-7102-98d2-e4d2af23b5a7"
    (tmp_path / "catalogue" / "legacy-v1" / "alpha-01.json").write_text(
        json.dumps(
            [
                {
                    "id": sid,
                    "subject": "alpha",
                    "title": "Old Title",
                    "delivery_status": "old note",
                    "latest_source_at": "2026-11-26T00:00:00Z",
                    "review_status": "partial",
                }
            ]
        ),
        encoding="utf-8",
    )
    (tmp_path / "projects" / "alpha" / "sessions").mkdir(parents=True)
    (tmp_path / "projects" / "alpha" / "STATE.md").write_text(
        "# Alpha State\n\n## Updated\n2026-12-10T08:00:00Z | codex | desktop-main\n",
        encoding="utf-8",
    )
    (tmp_path / "projects" / "alpha" / "sessions" / f"{sid}.md").write_text(
        f"""---
schema_version: 2
id: "{sid}"
subject: "alpha"
title: "Upgraded Title"
provider: "antigravity"
machine: "laptop-main"
source_updated_at: "2026-12-10T09:00:00Z"
review_status: "reviewed"
delivery_state: "delivered"
delivery_note: "Upgraded."
limitations: []
---
# Upgraded
""",
        encoding="utf-8",
    )

    res1 = build_catalogue(tmp_path)
    assert res1["errors"] == []
    assert res1["session_count"] == 1
    first_bytes = (tmp_path / "catalogue" / "sessions.json").read_bytes()
    first_roster = (tmp_path / "projects" / "README.md").read_text(encoding="utf-8")
    assert "2026-12-10" not in first_roster  # roster-only: zero volatile timestamps

    # Mutate mtime and verify byte-identical output
    os.utime(tmp_path / "projects" / "alpha" / "STATE.md", (1700000000, 1700000000))
    build_catalogue(tmp_path)
    assert (tmp_path / "catalogue" / "sessions.json").read_bytes() == first_bytes

    data = json.loads(first_bytes.decode("utf-8"))
    assert data["sessions"][0]["title"] == "Upgraded Title"
    assert data["sessions"][0]["review_status"] == "reviewed"

    # --check passes when up to date and fails when stale
    assert build_catalogue(tmp_path, check_only=True)["errors"] == []
    (tmp_path / "projects" / "README.md").write_text("# Stale\n", encoding="utf-8")
    assert build_catalogue(tmp_path, check_only=True)["errors"] != []
