# Obify Codex Plugin Roadmap

## Product contract

Obify V1 is a private-beta, local-first Codex Desktop plugin for Windows x64. A creator owns all
projects, media, logs, and provider credentials locally; planning works without credentials;
generation uses creator-owned provider accounts. The supported creator flow remains:

```text
idea -> plan -> prepare -> render -> review
```

V1 does not include hosted execution, ChatGPT web support, Linux support, telemetry, automatic
updates, YouTube publishing, or a custom embedded UI. It must never publish a video as a side
effect of a production request.

## Image execution modes

Every image batch (shots, character/location/prop references, and thumbnails) uses one canonical
Obify-compiled request. The creator chooses its route once per batch:

- **Fal** is paid. Obify presents provider/model, job count, quote, upper bound, and hard
  per-project cap; generation needs a current confirmation token.
- **Codex native** sends the exact compiled prompt and selected local references to Codex only
  after a per-batch disclosure and confirmation. Obify cannot quote Codex account usage.

Both routes preserve prompt text, reference ordering, destination naming, provenance, continuity,
and technical/visual quality gates. A rejected image retries on its selected route unless the
creator explicitly changes it. Native output is imported only through the local MCP bridge, which
validates the expected request ID, source integrity, image type, checksum, and canonical project
destination. If safe automatic import is unavailable, Obify stops and asks; it never silently
falls back to Fal or another provider.

## Milestones

| Milestone | Status | Deliverable and exit criteria | Test evidence | Owner risk / deferred work |
| --- | --- | --- | --- | --- |
| 1. Governance | In progress | This roadmap; AGENTS reference; V2 boundary and image-route policy documented. | Markdown/link review. | Keep roadmap status honest. |
| 2. Local runtime | In progress | Per-user Windows runtime activation, rollback, local marketplace enrollment, vault credentials, native build scripts, and signed Windows release workflow. | Unit tests for activation/rollback, marketplace merge, vault precedence, manifest signature; clean-machine installer smoke test remains. | Windows signing certificate, audited FFmpeg inputs, and release infrastructure are external prerequisites. |
| 3. MCP boundary | In progress | Thin local MCP adapter with read/write annotations, capability/readiness tools, durable jobs, and local artifacts. | Tool-contract and job-resume tests. | Readiness and native-image tools exist; project/job tools remain. Do not expose raw cache or provider internals. |
| 4. Image routes | In progress | Immutable compiled request record; Fal quote/cap; native disclosure, handoff, import, provenance, and quality parity. | Route parity, malicious path, stale quote, import, retry, and provenance tests. | Canonical compilation, consent, safe import, provenance, and technical validation exist; Fal quote/cap and Desktop handoff spike remain. |
| 5. Plugin package | In progress | Manifest, local MCP configuration, four skills, private GitHub marketplace, public metadata/assets. | Plugin validation and activation tests. | Private beta command is `codex plugin marketplace add obiemmanuel2018/obify --ref main`, then `codex plugin add obify@obify`; it is blocked until a runtime installer is released. Public-directory submission requires publisher access, legal URLs, and review. |
| 6. Creator UX | Planned | Guided setup; planning without keys; concise blocked-state remediation; opt-in sanitized support bundle. | Nontechnical first-run acceptance. | No content or diagnostics leave the device by default. |
| 7. Release | In progress | Private GitHub Release workflow builds a draft Windows x64 installer and preserves manual approval before publication. | Workflow dry run plus Windows release-candidate evidence. | Publishing occurs only after all earlier exit criteria pass. |

## Public interfaces

- `get_local_readiness` / `doctor`: read-only runtime and provider-capability report.
- `get_generation_quote` / `confirm_generation_quote`: immutable Fal quote and short-lived
  confirmation token bound to the project, request fingerprint, and project cap.
- `prepare_native_image_batch` / `confirm_native_image_batch`: compiled native payload and
  per-batch sharing consent.
- `import_native_generated_image`: import only an expected native image from the local runtime
  exchange directory into the canonical Obify asset path.
- `start_generation`, `start_prepare`, `start_render`: write actions returning durable job IDs.
- `get_job_status`, `get_review_report`, `list_artifacts`, `get_artifact`: read-only results.

## Implementation rules

- Skills own user workflow and communication. MCP owns state, action validation, safety, spend,
  and artifact truth.
- Use storage abstractions and the existing V2 asset-stage quality gates. Do not create a second
  prompt compiler, output layout, pipeline graph, or publishing route.
- Provider keys belong only in OS credential storage; redact them from all responses and logs.
- A missing provider blocks only the dependent paid work, never story development or planning.
- Mark all state-changing MCP tools as writes. Paid and destructive actions require clear,
  current creator confirmation.

## Release checklist

- [ ] Native Codex image handoff spike passes with referenced images and automatic local import.
- [ ] Fal quote/cap enforcement passes with live calls disabled in automated tests.
- [ ] Signed Windows x64 installer passes on a clean machine.
- [ ] Plugin manifest, skills, and local MCP server validate in Codex Desktop.
- [ ] A nontechnical creator completes a first video without using a terminal.
- [ ] Privacy, terms, support, signing, rollback, and public-directory submission prerequisites
      are complete before publication.

## Private beta release gate

The private GitHub marketplace may be shared only with repository collaborators. The signed
installer is the creator route: it installs the runtime and enrolls the local plugin without Git
or terminal commands. The GitHub marketplace commands are a developer fallback:

```powershell
codex plugin marketplace add obiemmanuel2018/obify --ref main
codex plugin add obify@obify
```

The marketplace package alone is not a runtime installer. Do not describe the beta as ready until
the signed Windows installer is tested from a clean invited-tester machine and `obify-mcp` is
available without a terminal, Python, Git, or a repository checkout.
