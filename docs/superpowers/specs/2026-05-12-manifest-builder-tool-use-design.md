# Manifest Builder: Structured Tool-Use Response

**Status:** Draft for review
**Date:** 2026-05-12
**Scope:** `src/obify/core/manifest_builder.py` and its tests

## Problem

`generate_manifest` currently asks Claude to return raw YAML text, then strips
markdown fences, parses the YAML, writes it to disk, and round-trips through
`load_manifest` to validate. The string-cleaning layer is fragile: every prompt
tweak that affects formatting risks breaking parsing, and any validation error
points back to a YAML blob rather than a structured payload.

We want Claude to return a **structured response** (Anthropic tool use), so the
agent layer hands the orchestrator a typed dict that we validate directly via
`ManifestModel`. No YAML parsing of LLM output. No fence stripping.

## Goals

- Single source of truth for the manifest shape: `ManifestModel` (Pydantic).
- Force structured output via Anthropic tool use — `tool_choice` pinned to one
  tool name.
- One clean orchestration function. Each section of the file does one thing.
- Tests are short and exercise the structured path end-to-end with a mock.

## Non-Goals

- Changing the manifest schema itself (`ManifestModel`, `SceneSpec`, etc.).
- Reworking channel-defaults merging in `load_manifest`.
- Multi-turn agent flows or streaming.
- Caching agent responses (separate concern, already partially handled
  elsewhere via `cache/agent`).

## Architecture

`manifest_builder.py` stays a single file with four top-down sections:

1. **Public API** — `generate_manifest`, `build_manifest_prompt`,
   `ManifestBuildResult`, `ManifestBuilderError`, plus the enum re-exports
   already in use (`TRANSITION_IN_VALUES`, etc.).
2. **Prompt construction** — `build_manifest_prompt` and all `_*_section`
   helpers; `_read_prompt_sections`, `_asset_inventory`, `_whisper_summary`,
   `_sentence_lines`. Unchanged in shape — but `_response_format_section` is
   updated (see below).
3. **Agent layer** — tool name/description constants, `_manifest_tool_schema()`,
   `_call_manifest_agent()`. Pure I/O against Anthropic. Returns a `dict`.
4. **Persistence layer** — `_validate_and_write()`. Pure transformation:
   `dict` → validated `ManifestModel` → YAML → disk.

### Orchestrator

```python
def generate_manifest(
    video_dir: Path,
    settings: Settings,
    *,
    output_name: str = "manifest.generated.yaml",
) -> ManifestBuildResult:
    video_dir = Path(video_dir)
    if settings.agent.api_key is None:
        raise ManifestBuilderError(
            "manifest agent requires settings.agent.api_key or ANTHROPIC_API_KEY"
        )
    prompt = build_manifest_prompt(video_dir)
    payload = _call_manifest_agent(prompt, settings=settings)
    output_path = video_dir / output_name
    _validate_and_write(payload, output_path)
    return ManifestBuildResult(
        output_path=output_path,
        notes=[f"wrote generated manifest: {output_path.name}"],
    )
```

### Agent layer

```python
_MANIFEST_TOOL_NAME = "submit_manifest"
_MANIFEST_TOOL_DESCRIPTION = (
    "Submit the completed Obify video manifest. Provide every required field — "
    "this is the canonical record of the producer's decisions for this episode."
)


def _manifest_tool_schema() -> dict:
    return ManifestModel.model_json_schema()


def _call_manifest_agent(prompt: str, *, settings: Settings) -> dict:
    try:
        import anthropic
    except ImportError as exc:
        raise ManifestBuilderError(
            "the anthropic package is required for manifest generation"
        ) from exc

    client = anthropic.Anthropic(api_key=settings.agent.api_key)
    try:
        response = client.messages.create(
            model=settings.agent.model,
            max_tokens=12000,
            tools=[{
                "name": _MANIFEST_TOOL_NAME,
                "description": _MANIFEST_TOOL_DESCRIPTION,
                "input_schema": _manifest_tool_schema(),
            }],
            tool_choice={"type": "tool", "name": _MANIFEST_TOOL_NAME},
            messages=[{"role": "user", "content": prompt}],
        )
    except Exception as exc:
        raise ManifestBuilderError(f"manifest agent call failed: {exc}") from exc

    for block in response.content:
        if getattr(block, "type", None) != "tool_use":
            continue
        if getattr(block, "name", None) != _MANIFEST_TOOL_NAME:
            continue
        payload = getattr(block, "input", None)
        if not isinstance(payload, dict):
            raise ManifestBuilderError(
                "manifest agent tool_use block had no input dict"
            )
        return payload

    raise ManifestBuilderError("manifest agent did not return a tool_use block")
```

Notes:
- `tool_choice={"type": "tool", "name": ...}` forces a single tool call and
  prevents free-text fallback.
- Tool input_schema is `ManifestModel.model_json_schema()`. Pydantic emits
  `$defs`/`$ref` for nested specs; Anthropic accepts standard JSON Schema.
- We accept the first matching `tool_use` block. We do not parallel-tool —
  pinning `tool_choice` to a specific name implies a single call.

### Persistence layer

```python
def _validate_and_write(payload: dict, output_path: Path) -> None:
    try:
        model = ManifestModel.model_validate(payload)
    except ValidationError as exc:
        raise ManifestBuilderError(
            f"generated manifest did not validate: {exc}"
        ) from exc
    output_path.write_text(
        yaml.safe_dump(
            model.model_dump(mode="json", exclude_none=True),
            sort_keys=False,
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
```

Validate first, dump second. The Pydantic model is the round-trip point — we
never write unvalidated payload to disk. `exclude_none=True` keeps the YAML
free of `null`s for optional fields the producer chose to omit.

## Prompt change

The current `_manifest_contract_section()` says:

> Preserve channel defaults by omitting fields the channel already owns unless
> this episode needs a specific override.

That conflicts with the tool schema: `ManifestModel.OutputSpec` requires
`resolution`, `framerate`, `format`, `codec`. The tool input schema will mark
these as required, so Claude must include them.

Resolution: flip that bullet. The replacement reads exactly:

> Fill every required field defined by the schema (including those a channel
> would normally default — `output.resolution`, `output.framerate`,
> `output.format`, `output.codec`). Channel defaults still merge at render
> time; explicit values here are harmless and make the manifest self-contained.

This is a behavior change worth noting in code review: the generated manifest
will contain output fields that channel defaults would have supplied. They are
redundant but not wrong — `merge_manifest_with_channel_defaults` already
prefers manifest-level values over channel-level ones.

## Error model

One exception type — `ManifestBuilderError` — raised at each boundary:

- `anthropic` package missing
- Anthropic API call failure (wrapped from the SDK exception)
- No `tool_use` block in response
- `tool_use` block has wrong tool name or non-dict input
- Pydantic `ValidationError` on the payload

Each error message names the failure and includes the underlying cause via
`raise ... from exc` so callers see the full chain.

## Tests

Existing test file is `tests/unit/test_manifest_builder.py`. Four tests:

1. `test_build_manifest_prompt_collects_episode_inputs` — unchanged. Prompt
   construction did not change shape.
2. `test_build_manifest_prompt_includes_schema_enums` — unchanged.
3. `test_generate_manifest_requires_agent_key` — unchanged.
4. `test_generate_manifest_writes_valid_generated_manifest` — **updated**.
   The mock currently returns a text block with YAML. It must return a
   `tool_use` block with `.input` set to a dict that validates against
   `ManifestModel`. We can derive that dict from the existing `_make_episode`
   helper (already builds a valid manifest dict).

Additional test added:

5. `test_generate_manifest_raises_when_tool_use_missing` — mock returns only
   a text block (no tool_use); assert `ManifestBuilderError` mentions
   "tool_use".

Mock shape for the new flow:

```python
fake_tool_use = Mock()
fake_tool_use.type = "tool_use"
fake_tool_use.name = "submit_manifest"
fake_tool_use.input = {<<valid ManifestModel dict>>}
fake_response = Mock(content=[fake_tool_use])
fake_client.messages.create.return_value = fake_response
```

## What gets removed

- `_call_anthropic_manifest_agent` (replaced by `_call_manifest_agent`)
- `_clean_yaml_text` (no more YAML-from-LLM)
- `_validate_generated_manifest` (folded into `_validate_and_write`)
- The fence-stripping branch in tests

## Open considerations (acknowledged, not blocking)

- **Schema size.** `ManifestModel.model_json_schema()` is sizable. It is sent
  on every call. Acceptable: tool schemas are small relative to the prompt
  context (asset inventory, whisper summary).
- **Pydantic `$defs`.** If a future Anthropic SDK update tightens schema
  validation, we may need to inline refs. Not changing today.
- **Field descriptions.** We are not enriching `ManifestModel` with
  `Field(description=...)` in this change. The prompt's schema reference
  section is the LLM's guidance. We can add descriptions later if generated
  manifests show systematic misuse of specific fields.

## Definition of done

- `manifest_builder.py` refactored along the four sections above.
- Prompt contract line flipped per "Prompt change".
- Tests updated and a new failure-mode test added; all `test_manifest_builder`
  tests pass.
- No new public API surface other than what's already exported.
