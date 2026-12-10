"""Structural, secret-reference, local-path, and clinical PHI sanitisation checks."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

from register_cli.common import load_register_config, load_subjects

# Ported from legacy validate_register.py + extract_sessions.py
STRUCTURAL_PATTERNS: dict[str, re.Pattern[str]] = {
    "secret_reference": re.compile(r"op[:]//[^\s\"'`<>]+"),
    "labelled_approval_code": re.compile(
        r"(?i)\b(?:totp|otp|passcode)\s*(?:code)?\s*[:=]\s*\d{6,8}\b"
    ),
    "domain_transfer_code": re.compile(
        r"(?i)(\b(?:transfer\s+(?:authori[sz]ation\s+)?code|domain\s+auth(?:ori[sz]ation)?\s+code"
        r"|auth[- ]?info|[a]uthcode|[e]pp(?:\s+code)?)\b(?:\s+is)?[\s\"'`:=*-]{0,24})"
        r"(?![\s\"'`:=*-]*\[REDACTED)[^\s\"'`<>]{8,128}"
    ),
}

# Ported from legacy check_clinical_identifiers.py
CLINICAL_PATTERNS: dict[str, re.Pattern[str]] = {
    "labelled_date_of_birth": re.compile(
        r"(?i)\b(?:dob|date\s+of\s+birth|birth\s*date)\b[^\r\n]{0,24}?"
        r"\b(?:\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{4}-\d{2}-\d{2})\b"
    ),
    "labelled_patient_number": re.compile(
        r"(?i)\b(?:mrn|medical\s+record\s+(?:number|id)|patient[_ -]?(?:id|number)"
        r"|medicare(?:\s+number)?)\b[\s\"'`]*[:=#][\s\"'`]*[A-Za-z0-9][A-Za-z0-9 -]{3,}"
    ),
    "labelled_patient_name": re.compile(
        r"(?i)\b(?:patient[_ -]?(?:full[_ -]?)?name|name\s+of\s+patient)\b"
        r"[\s\"'`]*[:=][\s\"'`]*[A-Za-z][A-Za-z .'-]{3,}"
    ),
    "clinical_url_identifier": re.compile(
        r"(?i)(?:patientId|patient_id|patientName|mrn|medicare)=[A-Za-z0-9%_.-]{4,}"
    ),
    "contact_email": re.compile(r"\b[\w.+%-]+@[\w.-]+\.[A-Za-z]{2,}\b"),
    "australian_phone": re.compile(
        r"(?<!\w)(?:\+61[ -]?[2-478](?:[ -]?\d){8}|0[23478](?:[ -]?\d){8})(?!\w)"
    ),
}

PLACEHOLDER_RE = re.compile(
    r"(?i)redact|omitt|placeholder|<[^>]*>|\b(?:null|none|unknown|synthetic|example|fixture|field|schema)\b"
)
LOCAL_USER_PATH_RE = re.compile(r"(?i)(?:\\\\\?\\)?[A-Z]:\\Users\\[^\\\s\"'`<>]+")
FORBIDDEN_EXTS = {".sqlite", ".sqlite-wal", ".sqlite-shm", ".jsonl", ".zst"}
CLINICAL_TRAILER_RE = re.compile(r"(?im)^Clinical-Review-Attested:\s*([A-Za-z0-9_.-]+)\s*$")


def _git_output(repo_root: Path, args: list[str]) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo_root), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        return ""
    return proc.stdout


def _added_lines_from_diff(diff_text: str) -> dict[str, list[tuple[int, str]]]:
    """Parse unified=0 git diff into {rel_path: [(line_no, line_text), ...]}."""
    result: dict[str, list[tuple[int, str]]] = {}
    current_file: str | None = None
    line_no = 0
    for raw in diff_text.splitlines():
        if raw.startswith("+++ b/"):
            current_file = raw[6:]
            result.setdefault(current_file, [])
        elif raw.startswith("@@ "):
            m = re.search(r"\+(\d+)", raw)
            line_no = int(m.group(1)) if m else 1
        elif current_file is not None and raw.startswith("+") and not raw.startswith("+++"):
            result[current_file].append((line_no, raw[1:]))
            line_no += 1
    return result


def _scan_lines(
    rel_path: str,
    lines: list[tuple[int, str]],
    check_clinical: bool,
    check_local_paths: bool,
) -> list[str]:
    violations: list[str] = []
    for line_no, line in lines:
        for kind, pat in STRUCTURAL_PATTERNS.items():
            if pat.search(line):
                violations.append(f"{rel_path}:{line_no} ({kind}; value omitted)")
        if check_local_paths and LOCAL_USER_PATH_RE.search(line):
            violations.append(f"{rel_path}:{line_no} (local_user_path; value omitted)")
        if check_clinical:
            for kind, pat in CLINICAL_PATTERNS.items():
                for m in pat.finditer(line):
                    if not PLACEHOLDER_RE.search(m.group(0)):
                        violations.append(f"{rel_path}:{line_no} ({kind}; value omitted)")
    return violations


def sanitize_repo(
    repo_root: Path,
    staged_only: bool = False,
    diff_base: str | None = None,
) -> dict[str, Any]:
    root = repo_root.resolve()
    cfg = load_register_config(root)
    subjects = load_subjects(root)
    max_lines = int(cfg["state_md_max_lines"])

    allowed_subjects = {s["id"] for s in subjects} | {"unavailable"}
    clinical_subjects = {s["id"] for s in subjects if s.get("clinical")}

    violations: list[str] = []
    touched_clinical_files: list[str] = []

    if staged_only:
        names = [
            n
            for n in _git_output(
                root, ["diff", "--cached", "--name-only", "--diff-filter=ACM"]
            ).splitlines()
            if n
        ]
        diff_text = _git_output(root, ["diff", "--cached", "--unified=0", "--diff-filter=ACM"])
        added_by_file = _added_lines_from_diff(diff_text)
        blobs: dict[str, str] = {
            n: _git_output(root, ["show", f":{n}"]) for n in names
        }
    elif diff_base:
        names = [
            n
            for n in _git_output(
                root, ["diff", "--name-only", "--diff-filter=ACM", f"{diff_base}...HEAD"]
            ).splitlines()
            if n
        ]
        diff_text = _git_output(
            root, ["diff", "--unified=0", "--diff-filter=ACM", f"{diff_base}...HEAD"]
        )
        added_by_file = _added_lines_from_diff(diff_text)
        blobs = {
            n: (root / n).read_text(encoding="utf-8-sig", errors="replace")
            for n in names
            if (root / n).is_file()
        }
    else:
        # Full working-tree structural scan (local paths checked only via staged/diff-base)
        names = []
        blobs = {}
        added_by_file = {}
        for path in sorted(root.rglob("*")):
            if ".git" in path.parts or not path.is_file() or path.is_symlink():
                continue
            rel = path.relative_to(root).as_posix()
            names.append(rel)
            if path.suffix.lower() not in FORBIDDEN_EXTS:
                blobs[rel] = path.read_text(encoding="utf-8-sig", errors="replace")

    for rel in names:
        p = Path(rel)
        if p.suffix.lower() in FORBIDDEN_EXTS:
            violations.append(f"{rel}:1 (forbidden_artifact_extension:{p.suffix})")
            continue

        parts = p.parts
        in_clinical = False
        if len(parts) >= 2 and parts[0] == "projects" and parts[1] != "README.md":
            subj_id = parts[1]
            if subj_id not in allowed_subjects:
                violations.append(f"{rel}:1 (unallowlisted_subject:{subj_id})")
            if subj_id in clinical_subjects:
                in_clinical = True
                touched_clinical_files.append(rel)

        content = blobs.get(rel, "")
        if p.name == "STATE.md":
            line_cnt = len(content.splitlines())
            if line_cnt > max_lines:
                violations.append(f"{rel}:{max_lines + 1} (state_md_max_lines:{line_cnt}>{max_lines})")

        if staged_only or diff_base:
            lines_to_check = added_by_file.get(rel, [])
            violations.extend(
                _scan_lines(rel, lines_to_check, check_clinical=in_clinical, check_local_paths=True)
            )
        else:
            all_lines = list(enumerate(content.splitlines(), 1))
            violations.extend(
                _scan_lines(rel, all_lines, check_clinical=in_clinical, check_local_paths=False)
            )

    # Verify Clinical-Review-Attested commit trailer when clinical subjects changed in diff_base mode
    if diff_base and touched_clinical_files:
        commit_msgs = _git_output(root, ["log", "--format=%B", f"{diff_base}..HEAD"])
        if not CLINICAL_TRAILER_RE.search(commit_msgs):
            violations.append(
                f"{touched_clinical_files[0]}:1 "
                "(missing_clinical_review_trailer: require 'Clinical-Review-Attested: <handle>' in commit message)"
            )

    return {
        "repo_role": cfg["repo_role"],
        "mode": "staged-only" if staged_only else (f"diff-base:{diff_base}" if diff_base else "full"),
        "files_checked": len(names),
        "violations": violations,
    }
