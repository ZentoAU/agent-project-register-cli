"""Session initialisation (UUIDv7 stub creation and abandoned stub pruning)."""
from __future__ import annotations

import datetime
import json
import os
import uuid
from pathlib import Path
from typing import Any

import platformdirs

from register_cli.common import (
    ConfigError,
    load_register_config,
    load_subjects,
    match_cwd_rule,
    parse_frontmatter,
    validate_json,
)


def _uuid7() -> str:
    """Generate a UUIDv7 string (RFC 9562) using stdlib only."""
    ts_ms = int(datetime.datetime.now(datetime.timezone.utc).timestamp() * 1000) & ((1 << 48) - 1)
    rand_bits = int.from_bytes(os.urandom(10), "big")
    rand_a = (rand_bits >> 62) & 0x0FFF
    rand_b = rand_bits & ((1 << 62) - 1)
    value = (ts_ms << 80) | (0x7 << 76) | (rand_a << 64) | (0x2 << 62) | rand_b
    return str(uuid.UUID(int=value))


def _default_config_dir() -> Path:
    return Path(platformdirs.user_data_dir("agent-project-register", appauthor=False))


def _resolve_machine_slug(explicit: str | None, config_dir: Path | None = None) -> str:
    if explicit:
        return explicit
    cfg_file = (config_dir or _default_config_dir()) / "config.json"
    if cfg_file.is_file():
        data = json.loads(cfg_file.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("machine"):
            return str(data["machine"])
    raise ConfigError(
        f"Missing --machine slug and no machine configured in {cfg_file}"
    )


def init_session(
    repo_root: Path,
    subject: str,
    provider: str,
    machine: str | None = None,
    cwd: str | None = None,
    session_id: str | None = None,
    title: str = "Session in progress",
    cwd_map_path: Path | None = None,
    config_dir: Path | None = None,
) -> Path:
    root = repo_root.resolve()
    cfg = load_register_config(root)
    subjects = load_subjects(root)
    if subject not in {s["id"] for s in subjects}:
        raise ConfigError(f"Subject {subject!r} is not registered in catalogue/subjects.json")

    if cwd:
        map_file = cwd_map_path or ((config_dir or _default_config_dir()) / "cwd-map.json")
        if map_file.is_file():
            cwd_map = json.loads(map_file.read_text(encoding="utf-8"))
            errs = validate_json(cwd_map, "cwd-map.schema.json")
            if errs:
                raise ConfigError("Invalid cwd-map.json: " + "; ".join(errs))
            matched = match_cwd_rule(cwd, cwd_map)
            if matched is None:
                raise ConfigError(f"Workspace path {cwd!r} is not allowlisted in {map_file}")
            if matched["target_repo"] != cfg["repo_role"]:
                raise ConfigError(
                    f"Workspace path {cwd!r} routes to {matched['target_repo']!r}, "
                    f"not this repository's repo_role={cfg['repo_role']!r}"
                )

    machine_slug = _resolve_machine_slug(machine, config_dir=config_dir)
    sid = session_id or _uuid7()
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    out_dir = root / "projects" / subject / "sessions"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{sid}.md"
    if out_path.exists():
        return out_path

    content = (
        "---\n"
        "schema_version: 2\n"
        f'id: "{sid}"\n'
        f'subject: "{subject}"\n'
        f'title: "{title}"\n'
        f'provider: "{provider}"\n'
        f'machine: "{machine_slug}"\n'
        f'source_updated_at: "{now_utc}"\n'
        'review_status: "metadata_only"\n'
        'delivery_state: "research"\n'
        'delivery_note: "Session in progress."\n'
        "limitations: []\n"
        "---\n\n"
        f"# {title}\n\n"
        "## Summary\n\n"
        "## Decisions\n\n"
        "## Open Items\n"
    )
    out_path.write_text(content, encoding="utf-8", newline="\n")
    return out_path


def prune_empty_stubs(repo_root: Path, subject: str | None = None) -> list[str]:
    """Delete abandoned init-session stubs that still have default placeholder content."""
    root = repo_root.resolve()
    projects_dir = root / "projects"
    removed: list[str] = []
    if not projects_dir.is_dir():
        return removed
    dirs = [projects_dir / subject] if subject else sorted(projects_dir.iterdir())
    for subj_dir in dirs:
        sessions_dir = subj_dir / "sessions"
        if not sessions_dir.is_dir():
            continue
        for md_path in sorted(sessions_dir.glob("*.md")):
            text = md_path.read_text(encoding="utf-8-sig")
            try:
                fm, _ = parse_frontmatter(text)
            except ValueError:
                continue
            if (
                fm
                and fm.get("review_status") == "metadata_only"
                and fm.get("delivery_note") == "Session in progress."
            ):
                md_path.unlink()
                removed.append(md_path.relative_to(root).as_posix())
    return removed
