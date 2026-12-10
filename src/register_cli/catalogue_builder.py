"""Deterministically build untracked derived catalogues and tracked roster-only projects/README.md."""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from register_cli.common import (
    load_legacy_v1_records,
    load_register_config,
    load_subjects,
    parse_frontmatter,
)


def _read_state_updated(state_path: Path) -> str:
    if not state_path.is_file():
        return ""
    lines = [ln.strip() for ln in state_path.read_text(encoding="utf-8-sig").splitlines()]
    if "## Updated" not in lines:
        return ""
    idx = lines.index("## Updated")
    for ln in lines[idx + 1 :]:
        if ln.startswith("## "):
            break
        if ln:
            return ln.split("|", 1)[0].strip()
    return ""


def _normalise_v1_record(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "id": raw["id"],
        "subject": raw["subject"],
        "title": raw.get("title", ""),
        "provider": "codex",
        "machine": "desktop-legacy",
        "source_updated_at": raw.get("latest_source_at") or raw.get("source_capture_at") or "",
        "review_status": raw.get("review_status", "reviewed"),
        "delivery_state": "research",
        "delivery_note": raw.get("delivery_status", ""),
        "limitations": raw.get("limitations") or [],
        "report_path": raw.get("report_path", f"projects/{raw['subject']}/sessions/{raw['id']}.md"),
    }


def render_projects_readme(subjects: list[dict[str, Any]]) -> str:
    """Roster-only tracked index (zero volatile timestamps or session counts)."""
    lines = [
        "# Subjects",
        "",
        "| Subject | State | Charter |",
        "| --- | --- | --- |",
    ]
    for subj in sorted(subjects, key=lambda s: s["id"]):
        sid = subj["id"]
        name = subj["name"]
        state_col = f"[STATE.md]({sid}/STATE.md)" if subj.get("active") else "—"
        charter_col = f"[README.md]({sid}/README.md)"
        lines.append(f"| {name} (`{sid}`) | {state_col} | {charter_col} |")
    lines.append("")
    return "\n".join(lines)


def build_catalogue(repo_root: Path, check_only: bool = False) -> dict[str, Any]:
    root = repo_root.resolve()
    cfg = load_register_config(root)
    subjects = load_subjects(root)
    legacy = load_legacy_v1_records(root)

    merged: dict[str, dict[str, Any]] = {
        sid: _normalise_v1_record(rec) for sid, rec in legacy.items()
    }

    projects_dir = root / "projects"
    if projects_dir.is_dir():
        for entry in sorted(projects_dir.iterdir()):
            if not entry.is_dir():
                continue
            sessions_dir = entry / "sessions"
            if not sessions_dir.is_dir():
                continue
            for md_path in sorted(sessions_dir.glob("*.md")):
                text = md_path.read_text(encoding="utf-8-sig")
                fm, _ = parse_frontmatter(text)
                if fm is not None:
                    rec = dict(fm)
                    rec["report_path"] = md_path.relative_to(root).as_posix()
                    merged[rec["id"]] = rec

    sessions_list = [merged[sid] for sid in sorted(merged.keys())]

    # Render tracked roster-only projects/README.md
    roster_md = render_projects_readme(subjects)
    roster_path = projects_dir / "README.md"

    if check_only:
        existing = roster_path.read_text(encoding="utf-8") if roster_path.is_file() else ""
        stale = existing != roster_md
        return {
            "mode": "check",
            "projects_readme_up_to_date": not stale,
            "session_count": len(sessions_list),
            "errors": ["projects/README.md is out of date with catalogue/subjects.json"] if stale else [],
        }

    # Write tracked roster-only projects/README.md
    projects_dir.mkdir(parents=True, exist_ok=True)
    roster_path.write_text(roster_md, encoding="utf-8", newline="\n")

    # Write untracked derived catalogue files
    cat_dir = root / "catalogue"
    cat_dir.mkdir(parents=True, exist_ok=True)

    sessions_payload = {
        "schema_version": 2,
        "repo_role": cfg["repo_role"],
        "sessions": sessions_list,
    }
    (cat_dir / "sessions.json").write_text(
        json.dumps(sessions_payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    by_subject: dict[str, Counter[str]] = defaultdict(Counter)
    for row in sessions_list:
        by_subject[row["subject"]][row.get("review_status", "unknown")] += 1

    cov_lines = [
        "# Coverage",
        "",
        "| Subject | Total | Reviewed | Partial | Metadata-only | Unavailable | Last Updated |",
        "| --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    all_subject_ids = sorted({s["id"] for s in subjects} | set(by_subject.keys()))
    for sid in all_subject_ids:
        c = by_subject[sid]
        tot = sum(c.values())
        updated = _read_state_updated(projects_dir / sid / "STATE.md") or "—"
        cov_lines.append(
            f"| `{sid}` | {tot} | {c['reviewed']} | {c['partial']} | "
            f"{c['metadata_only']} | {c['unavailable']} | {updated} |"
        )
    cov_lines.append("")
    (cat_dir / "coverage.md").write_text(
        "\n".join(cov_lines), encoding="utf-8", newline="\n"
    )

    latest_ts = max(
        (r.get("source_updated_at", "") for r in sessions_list), default=""
    )
    manifest_payload = {
        "schema_version": 2,
        "repo_role": cfg["repo_role"],
        "subject_count": len(subjects),
        "session_count": len(sessions_list),
        "latest_source_updated_at": latest_ts,
    }
    (cat_dir / "source-manifest.json").write_text(
        json.dumps(manifest_payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    return {
        "mode": "build",
        "session_count": len(sessions_list),
        "subject_count": len(subjects),
        "latest_source_updated_at": latest_ts,
        "errors": [],
    }
