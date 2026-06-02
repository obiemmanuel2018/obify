# Obify Flexible Content Production Evolution Plan

## Goal

Evolve Obify from a documentary-first video generator into a flexible,
traceable content-production engine that supports:

- documentary storytelling
- narrative storytelling
- fictional stories
- reported news
- news explainers
- hybrid formats that combine reporting with narrative structure

The implementation should preserve the existing production backbone. The goal
is not to create separate pipelines for each topic or format. The goal is one
pipeline with profile-owned editorial rules, optional research, reusable
presentation components, and cached stage artifacts.

## Implementation Status

- [x] Phase 0: Baseline and compatibility lock.
- [x] Phase 1: General content request and profile registry.
- [x] Phase 2: Research subsystem contract.
- [x] Phase 3: Normalized research dossier.
- [x] Phase 4: Profile-aware agent contracts.
- [x] Phase 5: Editorial verification gate.
- [x] Phase 6: Media resolution and approval.
- [x] Phase 7: Real news presentation system.
- [x] Phase 8: Publishability QA.
- [x] Phase 9: Stage DAG and incremental reruns.
- [x] Phase 10: Operational hardening.

## Existing Foundation

Obify already has the correct core production shape:

```text
story.md
  -> role-agent development chain
  -> DevelopedScript
  -> script.md
  -> production plan
  -> manifest.yaml
  -> asset generation
  -> presentation compilation
  -> edit timeline
  -> renderer
  -> QA
```

Keep these existing strengths:

- role-based agents with cached artifacts
- role-owned constraints rather than broad constraints in `agents/base.py`
- `script.md` as a reviewable human-facing contract
- `manifest.yaml` as the execution contract
- support for generated and existing assets
- voiceover phrase anchors for visual clips and presentation events
- deterministic presentation compilation after agent planning
- timeline compilation, audio layers, transitions, holds, and QA
- documentary and news presentation catalogs

The previous cinematic timeline roadmap has been completed and is now treated
as foundation work for this plan.

## Design Principles

1. Keep one production engine.
2. Make behavior vary through profiles, not topic-specific pipelines.
3. Keep research pluggable and upstream of creative agents.
4. Normalize research into a stable dossier before agents consume it.
5. Carry provenance from research through script, overlays, and QA.
6. Treat real-media discovery and media approval as separate concerns.
7. Cache every major artifact so later stages can be rerun independently.
8. Preserve backward compatibility for existing documentary projects.
9. Keep creative agent decisions separate from deterministic validation.
10. Add complexity only where it creates a clear extension point.

## Target Architecture

```text
ContentDevelopmentRequest
  -> Profile Resolution
  -> Optional Research Provider
  -> Normalized Research Dossier
  -> Producer
  -> Editorial Editor
  -> Scene Writer
  -> Profile-Based Editorial Verification
  -> Presentation Director
  -> Visual Director
  -> Sound & Music Designer
  -> DevelopedScript
  -> script.md
  -> production plan
  -> manifest.yaml
  -> asset acquisition / generation
  -> presentation plan
  -> edit timeline
  -> renderer
  -> publishability QA
```

## Core Profiles

Profiles should own behavior differences without forking the pipeline.

```yaml
profiles:
  documentary:
    research_policy: optional
    editorial_contract: narrative
    verification_policy: source_sensitive
    presentation_catalog: documentary
    media_policy: immersive
    audio_policy: cinematic_restrained

  storytelling:
    research_policy: optional
    editorial_contract: narrative
    verification_policy: source_sensitive
    presentation_catalog: documentary
    media_policy: expressive
    audio_policy: cinematic

  fictional:
    research_policy: disabled
    editorial_contract: fictional_narrative
    verification_policy: internal_consistency
    presentation_catalog: documentary
    media_policy: generated_allowed
    audio_policy: cinematic

  news:
    research_policy: required
    editorial_contract: reported
    verification_policy: cited_claims
    presentation_catalog: news
    media_policy: source_first
    audio_policy: editorial_clean
```

Formats should be independent from topics:

```yaml
formats:
  long_form_narrative:
    structure: [hook, development, turning_points, resolution]

  reported_update:
    structure: [headline, verified_facts, context, current_status]

  explainer:
    structure: [question, background, evidence, implications]

  recap:
    structure: [result, key_moments, context, next_step]

  timeline:
    structure: [headline, chronology, current_state]
```

## Phase 0: Baseline And Compatibility Lock

Document and test the current documentary behavior before changing contracts.

Deliverables:

- Add regression tests for the current documentary `story.md -> script.md`
  development flow.
- Add regression tests for role-specific production constraints.
- Confirm existing cached role artifacts remain readable where practical.
- Record current development cache version and introduce an explicit migration
  policy for future artifact schema changes.
- Add a short architecture note explaining that documentary mode is the
  backward-compatible default.

Exit criteria:

- Existing documentary tests pass.
- A representative documentary fixture still develops, compiles, and reaches
  render readiness without profile configuration.

## Phase 1: General Content Request And Profile Registry

Generalize the story-only entry point while preserving compatibility.

Add:

```python
ContentDevelopmentRequest
ContentProfile
FormatProfile
ProfileRegistry
```

The general request should carry:

```yaml
content_mode: documentary | storytelling | fictional | news
format_profile: long_form_narrative | reported_update | explainer | recap | timeline
title: ...
topic: ...
source_material: ...
target_duration: ...
tone: ...
visual_style: ...
audience: ...
constraints: []
reporting_cutoff: ...       # required by news policy
metadata: {}                # extensible topic-specific values
```

Implementation notes:

- Keep `StoryDevelopmentRequest` as a compatibility adapter or alias during the
  migration.
- Update `parse_story_file()` to produce the generalized request with
  `content_mode: documentary` by default.
- Introduce a neutral parser later for non-story content files.
- Resolve a profile once near the pipeline entry point.
- Pass resolved policy data to stages explicitly rather than scattering
  `if content_mode == "news"` checks.

Exit criteria:

- Existing documentary input still works unchanged.
- A minimal news request resolves to the `news` profile.
- Profiles are validated centrally.

## Phase 2: Research Subsystem Contract

Add research as an optional, pluggable subsystem before Producer.

Suggested structure:

```text
src/obify/research/
  models.py
  service.py
  normalization.py
  artifacts.py
  providers/
    base.py
    manual.py
    gpt_researcher.py
```

Provider contract:

```python
class ResearchProvider(Protocol):
    async def research(self, request: ResearchRequest) -> RawResearchResult:
        ...
```

Initial provider:

```text
GPTResearcherProvider
  -> GPT Researcher
  -> Tavily retriever
  -> Tavily Extract scraper
```

Persist inspectable artifacts:

```text
cache/research/request.json
cache/research/raw.json
cache/research/report.md
cache/research/sources.json
cache/research/media-candidates.json
cache/research/costs.json
```

Implementation notes:

- Research produces evidence input, not a script.
- Documentary and storytelling profiles may skip research.
- News profile requires either a completed dossier or an explicit manual
  evidence input.
- Keep the provider interface independent from GPT Researcher so a future RSS,
  internal-documents, structured-data, or MCP provider can be added cleanly.

Exit criteria:

- A provider can research a request and persist raw artifacts.
- A deterministic manual provider supports offline tests.
- Provider failures are surfaced without corrupting downstream caches.

## Phase 3: Normalized Research Dossier

Normalize provider-specific research output into a stable Obify contract.

Add:

```python
ResearchDossier
ResearchSource
ResearchClaim
ResearchQuote
MediaCandidate
ResearchConflict
```

Suggested dossier shape:

```yaml
version: 1
request:
  query: ...
  researched_at: ...
  reporting_cutoff: ...

sources:
  - id: source_01
    url: ...
    title: ...
    publisher: ...
    published_at: ...
    retrieved_at: ...
    source_type: primary | secondary | commentary | unknown
    content_excerpt: ...

claims:
  - id: claim_01
    text: ...
    source_ids: [source_01]
    status: supported | disputed | unverified
    confidence: high | medium | low
    as_of: ...
    requires_attribution: false

quotes:
  - id: quote_01
    text: ...
    speaker: ...
    source_id: source_01

media_candidates:
  - id: media_01
    kind: image | video | document | chart_source
    url: ...
    source_id: source_01
    rights_status: unknown
    usage: review_required

open_questions: []
conflicts: []
```

Persist:

```text
cache/research/dossier.json
```

Implementation notes:

- Preserve provider raw output separately for auditability.
- Normalize identifiers deterministically.
- Require timestamps and source URLs when the profile policy needs them.
- Do not infer usage rights from URL availability.
- Keep dossier schema topic-neutral. Topic-specific data belongs in metadata.

Exit criteria:

- GPT Researcher output normalizes into a stable dossier.
- Dossier validation rejects malformed sources and claim references.
- Dossier JSON can be loaded independently of the original provider.

## Phase 4: Profile-Aware Agent Contracts

Make the existing six agents consume the generalized request, resolved profile,
and optional dossier.

Keep the stage sequence:

```text
Producer
  -> Story Editor / Editorial Editor
  -> Scene Writer
  -> Presentation Director
  -> Visual Director
  -> Sound & Music Designer
```

Adjust responsibilities:

### Producer

- Select editorial posture, risk level, truth sensitivity, duration, and format.
- Respect the resolved profile.
- For news, summarize evidence strength, reporting cutoff, conflicts, and
  unresolved questions.

### Story Editor / Editorial Editor

- Keep the current stage name initially to avoid cache churn.
- For narrative profiles, retain narrative beats and emotional arcs.
- For news, return editorial beats organized around verified claims,
  chronology, context, attribution, uncertainty, and current status.
- Add claim references to editorial beats.

### Scene Writer

- For narrative profiles, retain spoken storytelling behavior.
- For news, produce concise factual narration grounded in approved claim IDs.
- Carry claim IDs and source IDs into scene metadata.
- Use source-sensitive language for disputed or unverified information.

### Presentation Director

- Select catalog from the resolved profile.
- Prefer headline, data, quote, timeline, evidence, and source-label events for
  news where warranted.
- Keep presentation text grounded in locked artifacts.

### Visual Director

- For narrative profiles, retain expressive visual generation.
- For news, prefer approved real media, renderer-controlled graphics, source
  documents, maps, and charts before generated illustrations.
- Mark generated news visuals as illustrative in metadata.

### Sound & Music Designer

- For narrative profiles, retain cinematic scoring.
- For news, use restrained editorial audio with fewer dramatic effects.

Implementation notes:

- Continue the role-owned constraints pattern already introduced under each
  agent folder.
- Put profile-specific instructions and constraints behind a small policy
  resolver instead of bloating `agents/base.py`.
- Pass only the fields needed by each role.

Exit criteria:

- Documentary agent payloads remain stable by default.
- News payloads include profile and dossier context.
- Agent responses carry enough provenance for verification.

## Phase 5: Editorial Verification Gate

Insert deterministic verification after Scene Writer and before Presentation
Director.

```text
Scene Writer
  -> Editorial Verification Gate
  -> Presentation Director
```

Suggested structure:

```text
src/obify/editorial/
  models.py
  profiles.py
  verification.py
  artifacts.py
```

For news, verify:

- each consequential claim references dossier claim IDs
- referenced claims exist
- source IDs resolve
- disputed claims are not presented as settled facts
- unverified claims use qualified language
- quotations include attribution
- volatile claims include an `as_of` value where required
- reporting cutoff is present
- source conflicts are surfaced
- statistics carry enough context for safe use when available

Persist:

```text
cache/editorial/verification.json
```

Implementation notes:

- Use deterministic checks first.
- Allow optional LLM-assisted semantic matching only as a separate,
  inspectable pass.
- Do not silently rewrite narration during verification.
- Make the gate policy-driven: strict for news, lighter for documentary,
  internal-consistency focused for fiction.

Exit criteria:

- Unsupported news claims block downstream planning.
- Qualified disputed claims can pass with warnings.
- Documentary behavior remains compatible.

## Phase 6: Media Resolution And Approval

Separate discovered media from production-ready media.

Add:

```python
MediaCandidate
MediaApproval
ProductionAsset
```

Workflow:

```text
discovered media
  -> availability check
  -> provenance capture
  -> rights classification
  -> approval decision
  -> production asset
```

Allowed usage values:

```yaml
usage: publishable | reference_only | generate_alternative | blocked
```

News fallback order:

```text
approved real media
  -> renderer-controlled chart, map, or typography
  -> approved source screenshot or document excerpt
  -> clearly labeled illustrative generated visual
```

Implementation notes:

- Do not auto-publish scraped images or videos.
- Preserve attribution, source page, and rights status.
- Reuse the existing manifest support for existing and generated assets.
- Keep acquisition optional in the first implementation; start with approval
  metadata and manual asset placement.

Exit criteria:

- News media candidates cannot become publishable assets without a usage
  decision.
- Existing documentary generation remains unchanged.
- Visual Director can distinguish approved media from reference-only media.

Implemented:

- Added a persisted `cache/media/resolution.json` report that keeps discovered
  candidates review-required until an explicit usage decision is supplied.
- Require approved rights metadata and a manually acquired local file before a
  candidate becomes production-ready.
- Expose only resolved media decisions and production-ready assets to the
  Visual Director; raw discovered URLs remain research-only.
- Preserve approved media provenance through `script.md`, planning JSON, and
  existing-asset manifest compilation.
- Reject Visual Director output that tries to use an unapproved news
  `source_path`, and label generated news fallback visuals as illustrative.

## Phase 7: Real News Presentation System

Build a distinct Remotion news visual grammar.

Current limitation:

```ts
export {DocumentaryPattern as NewsPattern} from "../documentary";
```

Replace the alias with reusable news-native components:

```text
headline_card
source_lower_third
fact_card
quote_card
comparison_card
timeline
simple_chart
map
document_focus
image_with_caption
video_with_caption
developing_story_badge
correction_badge
```

Implementation notes:

- Reuse the existing semantic Presentation Director contract.
- Reuse phrase-timed presentation events.
- Keep catalogs declarative.
- Add components incrementally, starting with headline, source label, fact
  card, comparison, and simple chart.
- Preserve deterministic compilation and fallback behavior.

Exit criteria:

- `template_family: news` renders with a visibly distinct layout system.
- Presentation QA validates news components.
- Documentary rendering remains unchanged.

Implementation notes:

- Replaced the Remotion news alias with a news-native layout registry.
- Added first-increment news components for headline cards, source lower thirds,
  fact cards, comparison cards, and renderer-controlled simple charts.
- Preserved deterministic fallbacks for legacy news patterns and existing
  documentary overlays while later news components are added incrementally.
- Extended Presentation QA to validate resolved event components and event
  props against the selected declarative catalog.

## Phase 8: Publishability QA [x]

Extend QA beyond technical render readiness.

Add profile-aware checks:

### Shared

- required artifacts exist
- script, manifest, presentation plan, timeline, and render provenance align
- visual coverage and audio timing are valid
- generated assets are present

### News

- editorial verification passed
- reporting cutoff is recorded
- unresolved conflicts are visible in the report
- citations are preserved
- quotations are attributed
- volatile facts have appropriate timing context
- illustrative generated visuals are labeled in metadata
- media rights decisions are complete
- source overlays appear where the profile requires them

### Documentary And Storytelling

- source-sensitive claims preserve locked material
- edit variety and pacing remain acceptable
- character continuity and generated-visual prompt hygiene pass

Persist:

```text
cache/qa/publishability.json
```

Exit criteria:

- Technical readiness and publishability are reported separately.
- News videos cannot be marked publishable when evidence or media approval is
  incomplete.

Implementation notes:

- Added `obify.core.publishability` with a persisted
  `cache/qa/publishability.json` report.
- Kept rendered-output QA separate at `cache/qa/report.json`.
- Added shared artifact, render provenance, technical QA, generation output,
  presentation profile, and timeline alignment checks.
- Added news-specific blocking checks for editorial verification, reporting
  cutoff, checked claims, media rights decisions, illustrative generated visual
  labeling, and source lower-third overlays.
- Added documentary/storytelling checks that reuse development and presentation
  QA artifacts when present.
- Wired publishability into `obify production status` and
  `obify production report` as its own gate.
- Added focused tests for passing production publishability, blocked news
  evidence/media artifacts, and publishable news evidence/media/source overlay
  coverage.

## Phase 9: Stage DAG And Incremental Reruns [x]

Formalize the pipeline as cached stages with declared dependencies.

```text
research.raw
  -> research.dossier
  -> editorial.brief
  -> editorial.map
  -> script.scenes
  -> editorial.verification
  -> presentation.intent
  -> media.plan
  -> audio.plan
  -> script.md
  -> plan.json
  -> manifest.yaml
  -> presentation.plan
  -> timeline.json
  -> render
  -> publishability.report
```

Add:

- artifact schema versions
- content hashes
- stage dependency metadata
- stale-artifact detection
- selective rerun commands
- clear invalidation boundaries

Examples:

```powershell
obify research run episode-folder
obify script develop-stage episode-folder scene_writer
obify editorial verify episode-folder
obify presentation prepare episode-folder
obify build episode-folder
```

Implementation notes:

- Build on the existing development cache and plan provenance.
- Avoid introducing a general workflow framework until the dependency model is
  clear in Obify's own code.
- Keep CLI commands thin over services.
- Added `obify.core.stages` with a declared stage DAG, output/dependency
  fingerprints, timestamp-based stale checks, and transitive invalidation.
- Persist stage status to `cache/stages/status.json` through
  `write_stage_dag_report`.
- Added `obify stages status` and `obify stages report` as thin CLI commands
  over the DAG service.
- Added focused tests for script-driven downstream invalidation,
  dossier-driven editorial invalidation, renderer-only changes that do not
  invalidate research/script stages, report persistence, and CLI output.

Exit criteria:

- A changed visual style can rerun presentation onward without researching.
- A changed dossier invalidates editorial planning onward.
- A changed renderer does not invalidate research or script artifacts.

## Phase 10: Operational Hardening [x]

Prepare the flexible pipeline for repeated production use.

Add:

- research and generation cost budgets
- provider retry and timeout policy
- source-fetch failure reporting
- structured operation logs
- dossier and artifact retention policy
- content-profile metrics
- fixture-based end-to-end smoke tests
- migration docs for existing documentary channels

Implementation notes:

- Added `obify.core.operations_report` for a persisted operational report at
  `cache/ops/report.json`.
- Added `obify ops report` to summarize stage DAG freshness, generation budget
  status, research costs/failures, cache inventory, retention guidance, and
  recent operation events.
- Expanded cache maintenance areas to cover development, editorial, media,
  presentation, research, stages, and timeline artifacts in addition to the
  existing planning, generation, render, QA, and ops caches.
- Kept generation cost enforcement in existing generation commands and added
  operations-level visibility for approved budget comparisons.
- Added focused tests for operations report persistence, budget overrun
  reporting, source-fetch failure reporting, research cache cleanup, and CLI
  output.

Recommended smoke fixtures:

```text
documentary-story
fictional-short
news-reported-update
news-explainer
hybrid-reported-documentary
```

Exit criteria:

- Each profile reaches publishability QA through a fixture.
- Failures identify the responsible stage and artifact.
- Existing documentary channels require no forced migration.

## Suggested Module Layout

```text
src/obify/
  research/
    models.py
    service.py
    normalization.py
    artifacts.py
    providers/
      base.py
      manual.py
      gpt_researcher.py

  editorial/
    models.py
    profiles.py
    verification.py
    artifacts.py

  planning/development/
    models.py
    pipeline/
    agents/
      producer/
      story_editor/
      scene_writer/
      presentation_director/
      visual_director/
      sound_music_designer/

  presentation/
    catalogs/
      documentary.yaml
      news.yaml

  renderers/
  generation/
  core/
```

## Recommended Implementation Sequence

Implement in this order:

1. Phase 0: baseline and compatibility lock.
2. Phase 1: generalized request and profile registry.
3. Phase 2: research provider contract and manual test provider.
4. Phase 3: normalized dossier.
5. Phase 4: profile-aware agent contracts.
6. Phase 5: editorial verification gate.
7. Phase 2 follow-up: GPT Researcher + Tavily provider integration.
8. Phase 6: media resolution and approval.
9. Phase 7: distinct news presentation components.
10. Phase 8: publishability QA.
11. Phase 9: stage DAG and selective reruns.
12. Phase 10: operational hardening.

The GPT Researcher adapter intentionally comes after the provider contract and
dossier model. This lets the core architecture be tested offline and keeps
third-party response details from leaking into downstream agents.

## Initial Implementation Boundary

The first implementation milestone should include only Phases 0-3:

```text
baseline compatibility
  -> generalized request
  -> profile registry
  -> research provider interface
  -> manual provider
  -> normalized dossier
  -> dossier persistence and validation
```

Do not connect GPT Researcher or alter agent behavior until that internal
contract is stable and tested.

## Deferred Work

Defer these until the core dossier and profile contracts are proven:

- direct structured-data integrations
- automated scraping of arbitrary media
- automatic media licensing decisions
- topic-specific agents
- topic-specific pipelines
- complex chart grammars
- publishing integrations
- a general external workflow engine

## Next Five-Phase Roadmap

The Phase 0-10 architecture work is complete. The next sequence should focus on
proving the system under real workflows, wiring the real research provider, and
making the new commands usable in production.

## Phase 11: Stabilization And Full Regression Pass [x]

Goal:

Prove that the expanded architecture did not regress existing documentary,
planning, presentation, render, generation, MCP, and production operations
behavior.

Deliverables:

- Run the full unit test suite, not only the focused phase tests.
- Fix all failures caused by the new flexible content architecture.
- Audit untracked and modified files for accidental drift, duplicate behavior,
  stale imports, and incomplete CLI wiring.
- Run compile checks across changed Python modules.
- Run focused Remotion checks for changed news/documentary pattern files where
  available.
- Confirm legacy documentary defaults still work without requiring profile,
  research, editorial, media, stages, or ops configuration.

Exit criteria:

- Full test suite passes.
- Changed Python modules compile cleanly.
- No accidental partial files or abandoned phase artifacts remain.
- Existing documentary fixtures remain backward-compatible.

Implemented:

- Ran the full regression suite and fixed compatibility failures from the
  presentation-director stage insertion.
- Preserved partial `agentic_stages` compatibility by allowing deterministic
  fallback for omitted stages when a provider is present.
- Kept legacy hand-built chain QA contexts compatible while the real pipeline
  still writes the presentation-director artifact.
- Added OpenAI provider retry behavior for structured-output JSON parse
  failures, falling back to raw JSON output instructions.
- Kept generic render readiness strict for undersized stills, while allowing
  explicit FFmpeg low-resolution smoke renders to proceed with warnings.
- Updated development-chain artifact expectations for the new stage numbering.
- Verified `python -m pytest -q`: `898 passed`.
- Verified changed Python modules compile cleanly.

## Phase 12: End-To-End Smoke Fixtures [x]

Goal:

Create representative fixture projects that prove the flexible pipeline works
from input through publishability checks across the major content families.

Fixtures:

```text
documentary-story
fictional-short
news-reported-update
news-explainer
hybrid-reported-documentary
```

Deliverables:

- Add fixture inputs for each profile and format combination.
- Add deterministic offline artifacts where external providers are not required.
- Exercise the full artifact chain:

```text
request
  -> research or manual evidence
  -> dossier
  -> agent development
  -> editorial verification
  -> media resolution
  -> script.md
  -> plan.json
  -> manifest.yaml
  -> presentation plan
  -> timeline
  -> render readiness
  -> publishability QA
```

- Add smoke tests that assert each fixture reaches the expected readiness or
  blocked state.
- Ensure failure messages point to the responsible stage and artifact.

Exit criteria:

- Documentary and fictional fixtures can pass without research.
- News fixtures require evidence and fail clearly when evidence is missing.
- Hybrid fixture can combine narrative structure with cited reporting.
- Publishability QA correctly separates technical readiness from editorial
  publishability.

Implemented:

- Added deterministic Phase 12 smoke fixtures in
  `tests/unit/test_phase12_smoke_fixtures.py`.
- Covered:

```text
documentary-story
fictional-short
news-reported-update
news-explainer
hybrid-reported-documentary
```

- Exercised the cached artifact chain with manual/offline research where
  required:

```text
story.md
  -> cache/research/*
  -> cache/development/*
  -> cache/editorial/verification.json
  -> script.md
  -> cache/planning/plan.json
  -> manifest.yaml
  -> cache/presentation/plan.json
  -> cache/media/resolution.json
  -> cache/timeline/timeline.json
  -> cache/render/summary.json
  -> cache/qa/report.json
  -> cache/qa/publishability.json
```

- Added a missing-evidence news fixture that fails on
  `editorial_verification` and `media_rights` with corrective next-command
  guidance.
- Added a full news fixture that reaches a current stage DAG with no next
  command.
- Verified documentary and fictional fixtures can pass publishability without
  research artifacts.
- Verified `python -m pytest -q`: `902 passed`.

## Phase 13: GPT Researcher And Tavily Provider Integration [x]

Goal:

Connect the real GPT Researcher + Tavily research stack behind Obify's existing
research provider contract without leaking third-party response details into the
rest of the pipeline.

Deliverables:

- Implement `GPTResearcherProvider` under `src/obify/research/providers/`.
- Add settings for provider selection, Tavily credentials, model choices,
  timeouts, retries, max sources, and cost limits.
- Persist raw GPT Researcher artifacts separately from normalized dossiers.
- Normalize researched sources, claims, quotes, conflicts, open questions, and
  media candidates into Obify's `ResearchDossier`.
- Add provider readiness checks that report missing credentials without blocking
  manual/offline research flows.
- Add tests using mocked GPT Researcher responses.
- Add one opt-in integration test path that can run only when credentials are
  present.

Implementation rules:

- Keep `ManualResearchProvider` as the deterministic test fallback.
- Do not let GPT Researcher write directly into downstream script or
  presentation artifacts.
- Do not auto-approve discovered media URLs for production use.
- Store provider cost and source-fetch failures in operational reports.

Exit criteria:

- `research run` can use GPT Researcher when configured.
- News dossiers generated from GPT Researcher normalize into the same schema as
  manual research.
- Missing credentials produce a clear readiness failure.
- Offline tests remain deterministic and do not require network access.

Implemented:

- Added `ResearchSettings` with GPT Researcher/Tavily configuration:

```yaml
research:
  provider: gpt_researcher
  depth: quick | standard | deep
  report_type: research_report
  report_format: markdown
  tone: objective
  retriever: tavily
  openai_api_key_env: OPENAI_API_KEY
  tavily_api_key_env: TAVILY_API_KEY
  max_subtopics: 5
  timeout_sec: 180
```

- Added `GPTResearcherProvider` behind the existing `ResearchProvider`
  contract.
- Supported standard/deep research through `conduct_research()` and quick
  research through `quick_search()`.
- Captured GPT Researcher report, context, sources, images, and costs into
  Obify's `RawResearchResult`.
- Kept discovered images as review-required `MediaCandidate` entries rather
  than publishable assets.
- Added provider readiness checks for the `gpt-researcher` package,
  `OPENAI_API_KEY`, and `TAVILY_API_KEY`.
- Added `obify research readiness` and `obify research run`.
- Added mocked provider tests so offline regression does not require network
  access or credentials.
- Updated `config/settings.example.yaml` with the research provider block.
- Verified focused research/settings/CLI tests, adjacent Phase 12/operations
  tests, compile checks, and full regression.
- Verified `python -m pytest -q`: `909 passed`.

## Phase 14: Operator UX, Docs, And Command Contracts

Goal:

Make the flexible architecture understandable and usable from the command line
without requiring developers to know internal cache paths.

Deliverables:

- Update command reference docs for:

```text
obify research run
obify editorial verify
obify stages status
obify stages report
obify ops report
obify production status
obify production report
obify cache clean
```

- Document profile and format configuration with examples.
- Document news workflow from topic to research dossier to video readiness.
- Document manual evidence workflow for offline or controlled reporting.
- Document media approval workflow and why discovered URLs are not publishable
  by default.
- Add examples for common failure states:

```text
missing reporting cutoff
unsupported claim
unapproved media
stale dossier
stale presentation plan
budget exceeded
missing provider credentials
```

- Make CLI output consistent across readiness, stages, ops, and
  publishability reports.

Exit criteria:

- A user can create a documentary or news project from docs alone.
- Each major command explains the next corrective action when blocked.
- Configuration examples match the implemented settings schema.

## Phase 15: Release Hardening And Production Rollout

Goal:

Prepare the flexible content pipeline for repeated use on real channels and
future feature work.

Deliverables:

- Add migration notes for existing documentary channels.
- Add schema/version notes for new artifacts:

```text
research dossier
editorial verification
media resolution
presentation events
stage status
publishability report
operations report
```

- Add retention and cleanup guidance for large research, media, generation, and
  render caches.
- Add production checklist for news:

```text
research complete
dossier normalized
editorial verification passed
media approval complete
source overlays present
publishability passed
ops report clean
```

- Review provider budget enforcement and operational reporting.
- Review docs, tests, and command output as one production workflow.
- Prepare a clean commit/PR boundary once the dirty worktree is organized.

Exit criteria:

- Existing documentary users can keep working without migration pressure.
- News users have a clear path from research to publishability.
- Operational reports expose enough information to debug blocked production.
- The codebase is ready for the next feature cycle, such as richer chart
  grammars, publishing integrations, or structured-data providers.

## Decision Summary

Obify should evolve, not be rewritten.

The current production backbone is reusable across documentary, storytelling,
fiction, news, and hybrid content. The required changes are concentrated at the
entry point, research normalization layer, profile-aware editorial contracts,
verification boundary, media approval workflow, and news presentation system.

The first safe implementation step is to establish the generalized request,
profile registry, research provider contract, and normalized dossier while
keeping documentary behavior unchanged.
