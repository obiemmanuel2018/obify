# Flexible Content Architecture

Obify uses one production engine for documentary, storytelling, fictional, and
reported-news content. Documentary behavior remains the backward-compatible
default.

## Shared Production Backbone

```text
content request
  -> optional research
  -> normalized dossier
  -> development agents
  -> script.md
  -> production plan
  -> manifest.yaml
  -> asset generation
  -> Remotion presentation contract
  -> edit timeline
  -> render
  -> QA
```

Profiles configure editorial behavior without creating topic-specific
pipelines. The initial profiles are:

- `documentary`
- `storytelling`
- `fictional`
- `news`

Formats remain independent from topics:

- `long_form_narrative`
- `reported_update`
- `explainer`
- `market_explainer`
- `macro`
- `tech_review`
- `educational_explainer`
- `sports_report`
- `recap`
- `timeline`

Channel-level editorial defaults live in `channel.yaml`:

```yaml
channel:
  mode: discovery_led
  beat: US-China economic power, trade, markets, technology policy, industrial strategy
  audience: viewers tracking global economic power and policy risk
  episode_goal: explain the most important current development and why it matters beyond the headline
content:
  mode: news
  default_format: market_explainer
  character_policy: disabled
research:
  discovery:
    depth: standard
    max_topics: 5
    cadence: weekly
    selection_rules:
      - freshness
      - source strength
      - audience relevance
      - consequence
      - visual potential
    coverage_lanes:
      - trade policy
      - export controls
      - chips and AI
  selected_topic:
    depth: deep
  source_priorities:
    - official government releases
    - company filings
    - Reuters
    - Bloomberg
presentation:
  profile: finance
```

Episode `story.md` frontmatter can override those defaults:

```yaml
content_mode: news
format_profile: explainer
character_policy: presenter_only
```

New episodes start with a compact file contract:

- `story.md`: frontmatter and the clean episode seed.
- `research.md`: research assignment, selected topic, source URLs, uncertainty,
  and verification tasks.
- `production.md`: tone, pacing, visual, narration, sound, presentation, and
  avoidance notes for development agents.
- `source-material.md`: raw supplied links, excerpts, transcripts, documents,
  claims, notes, or approved references.

Discovery-led channels add `Discovery Result` when you run
`obify discover select`; that selection is written to `research.md`. Older
section-rich `story.md` files continue to work; research and development still
fall back to compatible body parsing.

## Character Policy

Characters are a narrative-continuity feature, not a universal visual feature.
The effective `character_policy` comes from the content profile and can be
overridden in `channel.yaml`, `obify.yaml`, or episode frontmatter.

Supported policies:

- `disabled`: do not create scene character references or top-level character
  designs.
- `allowed`: keep character references when the source is person-led, but do
  not force them into topical explainers.
- `required`: expect recurring character references and character designs.
- `presenter_only`: allow only an explicitly configured recurring presenter or
  avatar.
- `person_led`: allow recurring real, historical, or biographical subjects.

Default content-profile behavior:

- `news`: `disabled`
- `documentary`: `allowed`
- `storytelling`: `required`
- `fictional`: `required`

Formats do not decide character behavior by themselves. A news `timeline` keeps
characters disabled unless overridden, while a storytelling `timeline` can use
characters because the content profile requires them.

For reported-news channels, the normal continuity tools are visual grammar,
source provenance, charts, maps, documents, institutions, and approved media, not
invented reporters, officials, analysts, bystanders, or narrator personas.

## Compatibility

Existing `story.md` files continue to work without changes. They resolve to:

```yaml
content_mode: documentary
format_profile: long_form_narrative
```

`StoryDevelopmentRequest` remains available as a compatibility alias for the
general `ContentDevelopmentRequest`.

## Research Boundary

Research is upstream of creative agents and hidden behind a provider contract.
Provider-specific output is normalized into a stable `ResearchDossier`.

Artifacts are written under:

```text
cache/research/
  request.json
  raw.json
  report.md
  sources.json
  media-candidates.json
  costs.json
  dossier.json
```

The dossier preserves source URLs, claims, quotations, media candidates,
conflicts, and open questions. It is evidence input, not a finished script.

The first offline provider is `ManualResearchProvider`. A GPT Researcher and
Tavily adapter can be added after the dossier contract is stable.

## Agent Contracts

Each development agent receives a profile-owned editorial policy. Research
dossier data is filtered by role:

- Producer receives evidence, freshness, conflicts, and open questions.
- Story Editor receives evidence needed to build the editorial map.
- Scene Writer receives claims, quotes, and conflicts for grounded narration.
- Visual Director receives claims and media candidates.
- Sound & Music Designer receives only the audio policy.
- The Remotion exporter receives the assembled scene list plus manifest context
  and produces a compact presentation contract.

News scenes preserve `claim_ids` and `source_ids` in `scene_provenance` inside
the rendered script frontmatter. This creates the durable input for the
editorial verification gate.

## Editorial Verification

The deterministic editorial verification gate runs after Scene Writer and
before visual/audio generation. Its report is persisted at:

```text
cache/editorial/verification.json
```

For news profiles, the gate blocks downstream planning when:

- the research dossier is missing
- reported narration lacks `claim_ids` or `source_ids`
- scenes reference unknown claims, sources, or quotes
- claims do not reference valid sources
- disputed or unverified claims use unqualified language
- quoted narration lacks quote references
- quotations lack source or speaker attribution
- volatile claims lack timing context

For documentary, storytelling, and fictional profiles, the gate records a
non-strict report and preserves current production behavior.

## Remotion Presentation Contract

Remotion does not receive a free-form overlay plan. Obify exports one compact
presentation contract per render:

```text
profile
visual
headline
optional supporting line
optional single highlight
brand fonts and colors
timing and motion mood
safe area
```

Specialized formats resolve to presentation profiles without new renderer
instructions in the agent prompt:

- general reported updates -> `news`
- market, macro, economics, and business updates -> `finance`
- product and technology reviews -> `tech_review`
- explainers and teaching segments -> `education`
- sports reports -> `sports`
- evidence-led long form -> `documentary`
- narrative/emotional sequences -> `storytelling`

The first visual clip for each scene is the hero media Remotion presents. Extra
visual clips should be rare and story-driven. Generated media stays visual-only:
no baked-in headlines, lower-thirds, captions, chart labels, source boxes,
screenshots, article pages, watermarks, or fake broadcast UI.

This keeps the screen visual-first. Remotion chooses the profile treatment
(`news`, `documentary`, `storytelling`, and future profiles) while Obify decides
what the scene is about. The contract strips old labels such as `News Brief`,
`Verified Update`, `Source`, and `Fact Check`, limits screen copy, and prevents
duplicate support/highlight text from stacking on top of the headline.

## Cache Migration Policy

Development-stage artifacts carry an explicit cache version. Schema changes
that affect role-agent artifacts must bump that version. Research dossiers have
their own version and are loaded independently from provider raw output.
