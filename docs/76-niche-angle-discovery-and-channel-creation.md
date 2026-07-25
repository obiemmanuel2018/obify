# Niche Angle Discovery And Channel Creation

Obify can now begin before a channel exists. It turns a broad interest and a specific audience into distinct channel angles, checks those angles against current public YouTube records, and presents a creator-controlled channel recommendation.

## End Goal

The workflow answers:

> Given what I care about, who I want to serve, what Obify can produce, and what public YouTube content currently exists, which specific channel angle is strongest to start?

It does not promise profitability or predict views. It creates a channel only after the creator explicitly selects and confirms a direction.

## Creator Workflow

Run the guided command:

```powershell
obify new-channel
```

Obify asks what subjects you want to create around and who the channel should serve. It
generates and ranks up to eight distinct directions, checks public YouTube evidence, and
shows three readable cards at a time. Type `more` to continue, enter `1` or an angle ID
for one choice, or enter commas such as `1,4` to create several selected scaffolds.
You can edit every suggested channel name and folder before confirmation.

You can also supply the first two answers directly:

```powershell
obify new-channel "personal finance" `
  --audience "young workers recovering from expensive money mistakes" `
  --region US
```

Cancellation preserves the discovery report and creates no channel. A later identical
`new-channel` run reuses a fresh reviewed report; `--refresh` deliberately starts over.
For prompt-free integrations, use `--json --limit 8`. A single `--choose` can be combined
with `--channel-id` to create one scaffold non-interactively.

The creator-facing video workflow follows the same pattern: `obify next-video CHANNEL`
shows three choices first, accepts `more` or comma-separated selections, and saves those

## Advanced/Manual Workflow

Run a live discovery:

```powershell
obify niche discover "personal finance" `
  --audience "young workers recovering from expensive money mistakes" `
  --region US
```

Use Claude for the semantic strategy work when desired:

```powershell
obify niche discover "personal finance" `
  --audience "young workers recovering from expensive money mistakes" `
  --model anthropic:claude-sonnet-4-5
```

Inspect the latest report:

```powershell
obify niche show
```

Create a channel only after reviewing the result:

```powershell
obify niche create-channel money-recovery-lab
```

Choose an alternative explicitly:

```powershell
obify niche create-channel hidden-cost-desk --angle hidden-costs
```

## How It Works

1. `niche_strategist` creates distinct audience-promise-positioning hypotheses and search queries.
2. The existing quota-safe public YouTube scanner collects exact, expiring API records for those queries.
3. `niche_strategist` reviews only the supplied record IDs and returns source-linked qualitative judgment.
4. Obify requires independent source support before declaring a recommendation.
5. The creator accepts the recommendation or explicitly chooses an alternative.
6. Obify creates the normal channel scaffold and fills `channel.yaml`, `strategy/channel-strategy.yaml`, and `strategy/market-profile.yaml`.

Reports and public scan records live under:

```text
niche-discovery/
  current.json
  runs/<run-id>/
    report.json
    cache/intelligence/public-youtube/
```

The created channel keeps a small provenance record at `cache/intelligence/niche-origin.json`. It is system-owned; the user still edits only the normal channel and strategy configuration.

## Evidence Boundary

The default workflow stays in catalog mode. It uses titles, descriptions, channel identity, recency, and exact source links as qualitative discovery evidence. It does not calculate custom demand, engagement, competition, saturation, revenue, or expected-performance scores from YouTube API data.

This means "recommended" is a strategic recommendation grounded in current public examples and creator fit. It is not a guarantee that the channel will succeed. The report always records unknowns, alternatives, expiry, and `creator_selection_required: true`.

## Configuration

The YouTube API key remains global:

```yaml
youtube:
  public:
    api_key: null
```

or:

```powershell
$env:OBIFY_YOUTUBE_PUBLIC_API_KEY = "..."
```

The planning-model provider key also remains in global settings. The discovery command defaults to `openai:gpt-4.1-mini`; use `--model provider:model` for a one-run override. New channel scaffolds include `niche_strategist: true`, and it uses the channel's planning-model bucket unless a per-role override is configured.

## Zero-Network Planning

`--dry-run` still invokes the planning agent to generate meaningful candidate angles, but it makes zero YouTube requests:

```powershell
obify niche discover "personal finance" `
  --audience "young workers" `
  --dry-run
```

It prints the candidate angles, queries, and planned public API request count, then stores a draft report for inspection.
