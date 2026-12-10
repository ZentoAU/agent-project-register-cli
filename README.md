# agent-project-register-cli

Generic CLI and JSON schemas for validating, building derived catalogues, sanitising, and initialising sessions in Markdown-based agent project register repositories.

## Commands

- `register-cli validate --repo-root <path>`
- `register-cli build-catalogue --repo-root <path> [--check]`
- `register-cli sanitize-check --repo-root <path> [--staged-only | --diff-base <ref>]`
- `register-cli init-session --repo-root <path> --subject <id> --provider <name> [--machine <slug>] [--cwd <path>] [--id <uuid>] [--prune-empty]`
- `register-cli preflight --repo-root <path>`

## Exit Codes

- `0`: Success
- `1`: Validation, sanitisation, or staleness failure
- `2`: Configuration, runtime, or schema-version error
