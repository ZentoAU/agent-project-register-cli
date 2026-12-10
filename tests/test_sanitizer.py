"""Unit tests for register_cli.sanitizer."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from register_cli.sanitizer import sanitize_repo


def _init_git_repo(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-b", "main", str(tmp_path)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.email", "test@example.invalid"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.name", "Tester"], check=True)
    (tmp_path / "register.json").write_text(
        json.dumps({"repo_role": "zento", "schema_version": 2, "state_md_max_lines": 80}),
        encoding="utf-8",
    )
    (tmp_path / "catalogue").mkdir()
    (tmp_path / "catalogue" / "subjects.json").write_text(
        json.dumps(
            [
                {
                    "id": "clinic-a",
                    "name": "Clinic A",
                    "active": True,
                    "clinical": True,
                    "workspace_roots": [],
                    "code_repos": [],
                    "key_artifacts": [],
                },
                {
                    "id": "ops-a",
                    "name": "Ops A",
                    "active": True,
                    "clinical": False,
                    "workspace_roots": [],
                    "code_repos": [],
                    "key_artifacts": [],
                },
            ]
        ),
        encoding="utf-8",
    )
    subprocess.run(["git", "-C", str(tmp_path), "add", "."], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-m", "init"], check=True, capture_output=True)
    return tmp_path


def test_staged_only_detects_patterns_and_ignores_benign_uuids(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    p = repo / "projects" / "ops-a" / "sessions" / "019f18a2-6243-7102-98d2-e4d2af23b5a7.md"
    p.parent.mkdir(parents=True)
    p.write_text(
        "UUID 019f18a2-6243-7102-98d2-e4d2af23b5a7 at 2026-12-10T08:00:00Z\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "-C", str(repo), "add", str(p)], check=True)
    assert sanitize_repo(repo, staged_only=True)["violations"] == []

    # Inject op://, labelled TOTP, and C:\Users\ path
    p.write_text(
        "secret op://Vault/Item/password\n"
        "totp: 123456\n"
        "path C:\\Users\\someone\\Documents\\test.txt\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "-C", str(repo), "add", str(p)], check=True)
    viols = sanitize_repo(repo, staged_only=True)["violations"]
    assert any("secret_reference" in v for v in viols)
    assert any("labelled_approval_code" in v for v in viols)
    assert any("local_user_path" in v for v in viols)


def test_clinical_trailer_and_phi_patterns_in_diff_base(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    base_sha = subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True
    ).strip()

    cp = repo / "projects" / "clinic-a" / "STATE.md"
    cp.parent.mkdir(parents=True)
    cp.write_text("# Clinic A State\n\nPatient phone: 0412 345 678\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", str(cp)], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "update clinic"], check=True, capture_output=True)

    viols = sanitize_repo(repo, diff_base=base_sha)["violations"]
    assert any("australian_phone" in v for v in viols)
    assert any("missing_clinical_review_trailer" in v for v in viols)

    # Fix phone + add trailer
    cp.write_text("# Clinic A State\n\nPhone: [REDACTED]\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", str(cp)], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "commit",
            "-m",
            "fix clinic\n\nClinical-Review-Attested: reviewer1",
        ],
        check=True,
        capture_output=True,
    )
    assert sanitize_repo(repo, diff_base=base_sha)["violations"] == []


def test_unallowlisted_subject_blocked(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    bad = repo / "projects" / "personal-leak" / "STATE.md"
    bad.parent.mkdir(parents=True)
    bad.write_text("# Leak\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", str(bad)], check=True)
    viols = sanitize_repo(repo, staged_only=True)["violations"]
    assert any("unallowlisted_subject:personal-leak" in v for v in viols)
