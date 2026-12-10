"""CLI entrypoint for agent-project-register-cli (`register-cli`)."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

from register_cli.catalogue_builder import build_catalogue
from register_cli.common import ConfigError
from register_cli.sanitizer import sanitize_repo
from register_cli.session_init import init_session, prune_empty_stubs
from register_cli.validator import validate_repo


def _run_gitleaks(repo_root: Path) -> tuple[bool, str]:
    exe = shutil.which("gitleaks")
    if not exe:
        return True, "gitleaks not found on PATH (skipped locally; enforced in CI)"
    proc = subprocess.run(
        [exe, "protect", "--staged", "--no-banner", "--source", str(repo_root)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        return False, proc.stderr.strip() or proc.stdout.strip() or "gitleaks detected secrets"
    return True, "gitleaks clean"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="register-cli")
    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate")
    p_val.add_argument("--repo-root", type=Path, required=True)

    p_build = sub.add_parser("build-catalogue")
    p_build.add_argument("--repo-root", type=Path, required=True)
    p_build.add_argument("--check", action="store_true")

    p_san = sub.add_parser("sanitize-check")
    p_san.add_argument("--repo-root", type=Path, required=True)
    mode_grp = p_san.add_mutually_exclusive_group()
    mode_grp.add_argument("--staged-only", action="store_true")
    mode_grp.add_argument("--diff-base", type=str, default=None)

    p_init = sub.add_parser("init-session")
    p_init.add_argument("--repo-root", type=Path, required=True)
    p_init.add_argument("--subject", type=str, required=False)
    p_init.add_argument("--provider", choices=["codex", "claude-code", "antigravity"], required=False)
    p_init.add_argument("--machine", type=str, default=None)
    p_init.add_argument("--cwd", type=str, default=None)
    p_init.add_argument("--id", dest="session_id", type=str, default=None)
    p_init.add_argument("--title", type=str, default="Session in progress")
    p_init.add_argument("--prune-empty", action="store_true")

    p_pre = sub.add_parser("preflight")
    p_pre.add_argument("--repo-root", type=Path, required=True)

    args = parser.parse_args(argv)

    try:
        if args.command == "validate":
            res = validate_repo(args.repo_root)
            print(json.dumps(res, indent=2))
            if res["errors"]:
                for err in res["errors"]:
                    print(f"ERROR: {err}", file=sys.stderr)
                return 1
            return 0

        if args.command == "build-catalogue":
            res = build_catalogue(args.repo_root, check_only=args.check)
            print(json.dumps(res, indent=2))
            if res["errors"]:
                for err in res["errors"]:
                    print(f"ERROR: {err}", file=sys.stderr)
                return 1
            return 0

        if args.command == "sanitize-check":
            res = sanitize_repo(
                args.repo_root,
                staged_only=args.staged_only,
                diff_base=args.diff_base,
            )
            print(json.dumps(res, indent=2))
            if res["violations"]:
                for v in res["violations"]:
                    print(f"VIOLATION: {v}", file=sys.stderr)
                return 1
            return 0

        if args.command == "init-session":
            if args.prune_empty:
                removed = prune_empty_stubs(args.repo_root, subject=args.subject)
                print(json.dumps({"pruned": removed}, indent=2))
                return 0
            if not args.subject or not args.provider:
                raise ConfigError("--subject and --provider are required unless --prune-empty is set")
            path = init_session(
                repo_root=args.repo_root,
                subject=args.subject,
                provider=args.provider,
                machine=args.machine,
                cwd=args.cwd,
                session_id=args.session_id,
                title=args.title,
            )
            print(str(path))
            return 0

        if args.command == "preflight":
            v_res = validate_repo(args.repo_root)
            s_res = sanitize_repo(args.repo_root, staged_only=True)
            gl_ok, gl_msg = _run_gitleaks(args.repo_root)
            combined = {
                "validate_errors": v_res["errors"],
                "sanitize_violations": s_res["violations"],
                "gitleaks_ok": gl_ok,
                "gitleaks_note": gl_msg,
            }
            print(json.dumps(combined, indent=2))
            if v_res["errors"] or s_res["violations"] or not gl_ok:
                for err in v_res["errors"]:
                    print(f"ERROR: {err}", file=sys.stderr)
                for v in s_res["violations"]:
                    print(f"VIOLATION: {v}", file=sys.stderr)
                if not gl_ok:
                    print(f"GITLEAKS: {gl_msg}", file=sys.stderr)
                return 1
            return 0

    except ConfigError as exc:
        print(f"CONFIG_ERROR: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # pragma: no cover
        print(f"RUNTIME_ERROR: {exc}", file=sys.stderr)
        return 2

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
