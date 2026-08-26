# Obify

Obify is a local-first CLI and pipeline for turning a video idea into a reviewable
YouTube-style episode:

`idea -> plan -> prepare -> render -> review`

This checkout is focused on the core Python application. Platform installers, release
packaging, Codex plugin files, and MCP adapters are intentionally not included.

## Development setup

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

Run the CLI:

```powershell
.\.venv\Scripts\python.exe -m obify.app.cli.main --help
```

## Core project flow

Create or inspect a channel and episode, then run the stages through the CLI. Project
state and artifacts remain under the configured content root; planning works without
provider credentials. Provider calls, rendering, and publishing require their own
explicit configuration and approvals.

Useful checks:

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check src tests
```

See the files under `docs/` for the V2 pipeline contracts and stage behavior.
