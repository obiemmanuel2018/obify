# AGENTS.md

## Scope and product

These instructions apply to the entire repository. Add a nested `AGENTS.md` only when a
subtree needs genuinely different commands or conventions; the closest file wins.

Obify turns an idea into a reviewable, YouTube-style video project. Preserve the supported
V2 workflow: `idea -> plan -> prepare -> render -> review`. Extend this pipeline instead of
creating a parallel architecture. Treat `README.md`, `docs/`, `pyproject.toml`, and executable
tests as the canonical sources when this file is incomplete.

For plugin, MCP, local-runtime, installer, image-route, or creator-onboarding work, read and
maintain `roadmap.md` first. It is the canonical delivery contract for the public, local-first
Codex Desktop plugin and records release gates that must not be represented as complete early.

## Environment and commands

Use Windows PowerShell examples unless the task requires another shell. Python 3.10 or newer
is required. Rendering also requires FFmpeg; DaVinci Resolve is needed only for explicitly
marked integration paths.

User setup and CLI:

```powershell
.\setup.ps1
.\obify.ps1 --help
```

Development setup:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

Prefer the smallest useful validation while iterating:

```powershell
# Focused test module or test
.\.venv\Scripts\python.exe -m pytest tests/unit/test_<feature>.py
.\.venv\Scripts\python.exe -m pytest tests/unit/test_<feature>.py::test_<behavior>

# Lint only changed Python files
.\.venv\Scripts\python.exe -m ruff check <changed-files>
```

For broad or cross-cutting changes, run:

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check src tests
```

The repository may contain pre-existing full-tree lint findings. Do not fix unrelated findings
silently; report them and keep changed files clean. Run tests marked `integration` only when the
required external application is running and the task needs that path.

## Permissions and autonomy

Proceed without asking for routine, reversible work inside the task scope:

- Read/search repository files and inspect Git status or diffs.
- Edit in-scope files and add focused tests or documentation.
- Run targeted tests, lint, type checks, builds, and non-destructive diagnostics.
- Use local fakes, fixtures, temporary directories, and dry-run modes.

Ask before actions with material cost, external impact, or difficult recovery:

- Paid generation, live providers, YouTube/OAuth, publishing, uploads, or external writes.
- Installing or changing dependencies unless explicitly requested.
- Applying migrations, recovery, pruning, or force modes; dry-run first when available.
- Deleting or moving user content, generated media, or files not created for the task.
- Committing, pushing, opening a pull request, destructive Git operations, or changing secrets.

Never expose credentials or place secrets in code, tests, logs, fixtures, or documentation.

## Architecture and ownership

- `src/obify/domain/`: stable contracts and frozen dataclasses; keep infrastructure out.
- `src/obify/app/`: CLI, API, MCP, and desktop adapters; translate requests only.
- `src/obify/pipeline/`: orchestration, state, persistence, resume, and cache behavior.
- `src/obify/pipeline/stages/`: stage-specific `plan`, `prepare`, `render`, and `review` logic.
- `src/obify/agents/`: agent contracts, roles, providers, and compliance behavior.
- `src/obify/intelligence/`: evidence, channel, market, strategy, and YouTube intelligence.
- `src/obify/research/`, `generation/`, `motion/`, `renderers/`, `integrations/`: provider and media boundaries.
- `src/obify/storage/`: project/channel references, paths, manifests, and artifact registries.
- `src/obify/quality/`: deterministic quality gates and acceptance checks.
- `plugins/obify/`: the packaged Codex skill/plugin interface; keep it aligned with the CLI.

Keep app adapters thin. Keep the pipeline orchestrator small and put creative or stage behavior
in stages. Define or change the stage graph in `src/obify/pipeline/presets.py`. Access project,
channel, cache, and artifact locations through storage abstractions rather than ad hoc paths.

## Code conventions

- Follow existing typed Python patterns and Ruff's 100-character line limit.
- Prefer explicit domain types over unstructured dictionaries at internal boundaries.
- Preserve immutable domain contracts unless mutation is part of the established API.
- Keep provider-specific parsing, retries, errors, and capability checks at provider boundaries.
- Maintain public imports and compatibility shims when moving established APIs.
- Make narrow changes; do not refactor unrelated code or overwrite user work.
- Comment decisions and invariants, not obvious syntax.

Canonical examples:

- Thin adapter boundary: `src/obify/app/__init__.py`.
- Pipeline graph: `src/obify/pipeline/presets.py`.
- Deterministic fake provider: `src/obify/agents/providers/testing.py`.
- Focused tests: `tests/unit/test_<feature>.py`.

Avoid direct filesystem layout assumptions, business logic in adapters, parallel pipeline entry
points, live service calls in tests, and manual edits to generated cache or render artifacts.

## Testing expectations

- Add regression coverage for behavior changes and bug fixes.
- Prefer focused test modules; do not add narrow cases to `test_v2_structure.py` by default.
- Use `tmp_path`, `monkeypatch`, and deterministic fakes. Tests must not require real credentials,
  network access, paid calls, publishing, or a user's content directory.
- Persistence changes need round-trip and rehydration coverage.
- Provider changes need success, boundary, and error-response coverage.
- Gate changes need both pass and fail cases with actionable diagnostics.
- CLI changes need argument, exit-code, and user-facing error coverage.

## Data and product safety

User content may live outside this repository through `content_root`; treat it as irreplaceable.
Episode cache and distribution outputs are generated state, but do not assume `tmp/`, `tmp-ep/`,
or similarly named paths are disposable—check Git provenance and ownership first. Preserve resume,
idempotency, artifact lineage, human approval gates, and dry-run behavior. Any paid action requires
explicit approval in the current conversation plus a readiness and cost summary.

## Documentation synchronization

Update `README.md` and relevant `docs/` pages when setup, workflow, configuration, architecture,
or user-visible behavior changes. Keep CLI help, settings models, examples, tests, and
`plugins/obify/` instructions consistent; link to canonical documentation instead of copying it.

## Code review rules

- Flag violations that can corrupt user content, bypass approval/cost gates, leak secrets, or
  trigger live external actions; route through storage, dry-run, and explicit approval paths.
- Flag logic added to app adapters or the orchestrator when it belongs in a stage or provider.
- Flag persistence changes that break resume, provenance, deterministic rehydration, or manifests.
- Flag tests that call real services or depend on local credentials; replace them with fakes.
- Leave formatting and mechanical lint enforcement to automated checks unless it hides a defect.

## Definition of done

The requested behavior is implemented, focused tests cover it, proportionate validation passes,
and changed files are lint-clean. Review the final diff, update affected docs, and report commands
run plus any pre-existing failures or unverified prerequisites. If blocked by an external dependency
or missing decision, stop before unsafe work and state exactly what is needed.
