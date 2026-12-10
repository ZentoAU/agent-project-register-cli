"""Validate register metadata, frontmatter, STATE.md contracts, and Markdown links."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from register_cli.common import (
    RFC3339_RE,
    load_legacy_v1_records,
    load_register_config,
    load_subjects,
    markdown_prose,
    parse_frontmatter,
    validate_json,
)

REQUIRED_STATE_HEADINGS = [
    "## Updated",
    "## Current Status",
    "## Active Decisions",
    "## Open Tasks / Blockers",
    "## Key Artifacts",
]

LINK_RE = re.compile(r"\]\(([^)]+)\)")


def validate_state_md(
    state_path: Path,
    subject_name: str,
    max_lines: int,
    rel_label: str,
) -> list[str]:
    errors: list[str] = []
    text = state_path.read_text(encoding="utf-8-sig")
    lines = text.splitlines()
    if len(lines) > max_lines:
        errors.append(f"{rel_label}: exceeds max lines ({len(lines)} > {max_lines})")

    expected_h1 = f"# {subject_name} State"
    if not lines or lines[0].strip() != expected_h1:
        errors.append(f"{rel_label}: line 1 must be '{expected_h1}'")

    stripped_lines = [ln.strip() for ln in lines]
    for heading in REQUIRED_STATE_HEADINGS:
        if heading not in stripped_lines:
            errors.append(f"{rel_label}: missing required heading '{heading}'")

    if "## Updated" in stripped_lines:
        idx = stripped_lines.index("## Updated")
        updated_val = ""
        for next_line in stripped_lines[idx + 1 :]:
            if next_line.startswith("## "):
                break
            if next_line:
                updated_val = next_line
                break
        ts_token = updated_val.split("|", 1)[0].strip() if updated_val else ""
        if not ts_token or not RFC3339_RE.match(ts_token):
            errors.append(
                f"{rel_label}: '## Updated' must start with a UTC RFC 3339 timestamp "
                f"(got {updated_val!r})"
            )
    return errors


def validate_repo(repo_root: Path) -> dict[str, Any]:
    root = repo_root.resolve()
    cfg = load_register_config(root)
    subjects = load_subjects(root)
    legacy_records = load_legacy_v1_records(root)
    max_lines = int(cfg["state_md_max_lines"])

    subjects_by_id = {s["id"]: s for s in subjects}
    allowed_dirs = set(subjects_by_id.keys()) | {"unavailable"}
    errors: list[str] = []

    projects_dir = root / "projects"
    seen_uuids: dict[str, str] = {}
    v2_count = 0
    v1_exempt_count = 0

    if projects_dir.is_dir():
        for entry in sorted(projects_dir.iterdir()):
            if not entry.is_dir():
                continue
            subj_id = entry.name
            if subj_id not in allowed_dirs:
                errors.append(f"Unknown subject directory: projects/{subj_id}")
                continue

            sessions_dir = entry / "sessions"
            if sessions_dir.is_dir():
                for md_path in sorted(sessions_dir.glob("*.md")):
                    rel = md_path.relative_to(root).as_posix()
                    sid = md_path.stem
                    if sid in seen_uuids:
                        errors.append(
                            f"Duplicate session UUID {sid}: {seen_uuids[sid]} and {rel}"
                        )
                    else:
                        seen_uuids[sid] = rel

                    text = md_path.read_text(encoding="utf-8-sig")
                    try:
                        fm, _ = parse_frontmatter(text)
                    except ValueError as exc:
                        errors.append(f"{rel}: malformed YAML frontmatter: {exc}")
                        continue

                    if fm is None:
                        if sid in legacy_records:
                            v1_exempt_count += 1
                        else:
                            errors.append(
                                f"{rel}: missing v2 YAML frontmatter and UUID not in catalogue/legacy-v1/"
                            )
                    else:
                        v2_count += 1
                        fm_errs = validate_json(fm, "session-frontmatter.schema.json")
                        for fe in fm_errs:
                            errors.append(f"{rel}: frontmatter {fe}")
                        if fm.get("id") and fm.get("id") != sid:
                            errors.append(
                                f"{rel}: frontmatter id {fm.get('id')!r} does not match filename {sid!r}"
                            )
                        if fm.get("subject") and fm.get("subject") != subj_id:
                            errors.append(
                                f"{rel}: frontmatter subject {fm.get('subject')!r} does not match folder {subj_id!r}"
                            )

    for subj in subjects:
        subj_id = subj["id"]
        state_path = projects_dir / subj_id / "STATE.md"
        rel = f"projects/{subj_id}/STATE.md"
        if subj["active"] and not state_path.is_file():
            errors.append(f"Missing required STATE.md for active subject: {rel}")
        elif state_path.is_file():
            errors.extend(validate_state_md(state_path, subj["name"], max_lines, rel))

    # Relative Markdown link check across projects/ and docs/
    for scan_dir in (projects_dir, root / "docs"):
        if not scan_dir.is_dir():
            continue
        for md_path in sorted(scan_dir.rglob("*.md")):
            text = md_path.read_text(encoding="utf-8-sig", errors="replace")
            for target in LINK_RE.findall(markdown_prose(text)):
                if ":" in target or target.startswith(("#", "/")):
                    continue
                clean_target = target.split("#", 1)[0].strip()
                if clean_target and not (md_path.parent / clean_target).exists():
                    rel = md_path.relative_to(root).as_posix()
                    errors.append(f"Broken relative link: {rel} -> {clean_target}")

    return {
        "repo_role": cfg["repo_role"],
        "subjects": len(subjects),
        "v2_sessions": v2_count,
        "v1_legacy_sessions": v1_exempt_count,
        "errors": errors,
    }
