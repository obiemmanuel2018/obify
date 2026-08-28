# Obify

Obify is a local-first CLI and pipeline for turning a video idea into a reviewable
YouTube-style episode:

`idea -> plan -> prepare -> render -> review`

This checkout is focused on the core Python application. Platform installers, release
packaging, Codex plugin files, and MCP adapters are intentionally not included.

## Development setup

```powershell
.\setup.ps1
```

This creates or refreshes the repository-local `.venv` and installs Obify as an
editable package, so changes under `src/` are used immediately. It does not recreate
an existing environment. To upgrade installed dependencies within the project's
declared version ranges, run `./setup.ps1 -Upgrade`.

For a minimal runtime-only environment, run `./setup.ps1 -Profile runtime`.

Run the CLI:

```powershell
.\obify.ps1 --help
```

The launcher always uses this checkout's `.venv`, even if another Python or Conda
environment is active in the terminal.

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

See the files under `docs/` for the V2 pipeline contracts and stage behavior, including automatic source-grounded character discovery in `docs/34-v2-production-runbook.md`.

For deterministic scene finishing, set `render.color_preset` in `channel.yaml` to `neutral`,
`warm`, `cool`, `vivid`, or `archive`; an episode `obify.yaml` can override the channel default.
Set `render.transition_preset` to `cut`, `soft`, `dark`, or `story`. New channels use `story`, a
deterministic 70/25/5 mix of cuts, dissolves, and dark fades within timed scene visuals only;
final scene assembly remains stream-copy based.
