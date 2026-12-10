"""Shared schema loading, YAML frontmatter parsing, and path helpers."""
from __future__ import annotations

import importlib.resources
import json
import os
import re
from pathlib import Path
from typing import Any

import jsonschema
import yaml

from register_cli import SUPPORTED_SCHEMA_VERSION

YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

RFC3339_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$"
)
ENV_VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class ConfigError(RuntimeError):
    """Raised on configuration, missing file, or unsupported schema version."""


def load_schema(filename: str) -> dict[str, Any]:
    resource = importlib.resources.files("register_cli").joinpath("schemas", filename)
    return json.loads(resource.read_text(encoding="utf-8"))


def validate_json(instance: Any, schema_filename: str) -> list[str]:
    schema = load_schema(schema_filename)
    validator = jsonschema.Draft202012Validator(schema)
    return [
        f"{'.'.join(str(p) for p in err.path) or '<root>'}: {err.message}"
        for err in sorted(validator.iter_errors(instance), key=lambda e: list(e.path))
    ]


def load_register_config(repo_root: Path) -> dict[str, Any]:
    cfg_path = repo_root / "register.json"
    if not cfg_path.is_file():
        raise ConfigError(f"Missing register.json at {cfg_path}")
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"Invalid JSON in register.json: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema_version") != SUPPORTED_SCHEMA_VERSION:
        raise ConfigError(
            f"Unsupported register.json schema_version={data.get('schema_version')!r} "
            f"(expected {SUPPORTED_SCHEMA_VERSION})"
        )
    errs = validate_json(data, "register.schema.json")
    if errs:
        raise ConfigError("Invalid register.json: " + "; ".join(errs))
    return data


def load_subjects(repo_root: Path) -> list[dict[str, Any]]:
    subj_path = repo_root / "catalogue" / "subjects.json"
    if not subj_path.is_file():
        raise ConfigError(f"Missing catalogue/subjects.json at {subj_path}")
    try:
        data = json.loads(subj_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"Invalid JSON in catalogue/subjects.json: {exc}") from exc
    errs = validate_json(data, "subjects.schema.json")
    if errs:
        raise ConfigError("Invalid catalogue/subjects.json: " + "; ".join(errs))
    return data


def load_legacy_v1_records(repo_root: Path) -> dict[str, dict[str, Any]]:
    """Load all sharded catalogue/legacy-v1/*.json records keyed by session UUID."""
    legacy_dir = repo_root / "catalogue" / "legacy-v1"
    if not legacy_dir.is_dir():
        return {}
    records: dict[str, dict[str, Any]] = {}
    for shard in sorted(legacy_dir.glob("*.json")):
        data = json.loads(shard.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ConfigError(f"Legacy shard must be a JSON array: {shard}")
        for item in data:
            sid = item.get("id")
            if sid:
                records[sid] = item
    return records


def parse_frontmatter(text: str) -> tuple[dict[str, Any] | None, str]:
    """Parse leading YAML frontmatter delimited by --- lines.

    Returns (None, text) when no frontmatter delimiter starts the document.
    Raises ValueError if frontmatter starts with --- but is malformed or unclosed.
    """
    if not text.startswith("---\n") and not text.startswith("---\r\n"):
        return None, text
    lines = text.splitlines(keepends=True)
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        raise ValueError("Unclosed YAML frontmatter delimiter")
    raw_yaml = "".join(lines[1:end_idx])
    body = "".join(lines[end_idx + 1 :])
    parsed = yaml.load(raw_yaml, Loader=YAML_LOADER)
    if not isinstance(parsed, dict):
        raise ValueError("YAML frontmatter must be a mapping")
    return parsed, body


def markdown_prose(text: str) -> str:
    """Strip fenced code blocks for relative Markdown link checking."""
    result: list[str] = []
    fence: str | None = None
    for line in text.splitlines(keepends=True):
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line.rstrip("\r\n"))
        if fence is None:
            if marker:
                fence = marker[1]
            else:
                result.append(line)
        elif (
            marker
            and marker[1][0] == fence[0]
            and len(marker[1]) >= len(fence)
            and not marker[2].strip()
        ):
            fence = None
    return "".join(result)


def normalise_windows_path(raw: str) -> str:
    """Strip \\\\?\\ prefix, normalise slashes to forward slash, trim trailing slash."""
    val = raw.strip()
    if val.startswith("\\\\?\\"):
        val = val[4:]
    val = val.replace("\\", "/")
    while len(val) > 1 and val.endswith("/"):
        val = val[:-1]
    return val.casefold()


def expand_pattern_env(pattern: str, env: dict[str, str] | None = None) -> str:
    """Expand ${VAR} references in cwd-map patterns; raise ConfigError if unset."""
    lookup = env if env is not None else os.environ

    def _replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in lookup or not lookup[name]:
            raise ConfigError(f"Unset environment variable in cwd-map pattern: ${{{name}}}")
        return lookup[name]

    return ENV_VAR_RE.sub(_replace, pattern)


def match_cwd_rule(
    cwd: str,
    cwd_map: dict[str, Any],
    env: dict[str, str] | None = None,
) -> dict[str, str] | None:
    """Longest directory-prefix match with lexicographical tie-breaker."""
    norm_cwd = normalise_windows_path(cwd)
    best: tuple[int, str, dict[str, str]] | None = None
    for rule in cwd_map.get("rules", []):
        expanded = expand_pattern_env(rule["pattern"], env=env)
        norm_pat = normalise_windows_path(expanded)
        if norm_cwd == norm_pat or norm_cwd.startswith(norm_pat + "/"):
            cand = (len(norm_pat), norm_pat, rule)
            if best is None or cand[0] > best[0] or (cand[0] == best[0] and cand[1] < best[1]):
                best = cand
    return best[2] if best else None
