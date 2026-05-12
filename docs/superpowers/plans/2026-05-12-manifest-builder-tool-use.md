# Manifest Builder Tool-Use Refactor — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Switch `generate_manifest` from raw-YAML LLM output to Anthropic tool-use with `ManifestModel.model_json_schema()` as the input schema, validate the dict directly, and dump validated YAML to disk.

**Architecture:** One file (`src/obify/core/manifest_builder.py`) reorganized into four sections (public API, prompt construction, agent layer, persistence). `ManifestModel` is the single source of truth for the manifest shape; the tool input schema is derived from it via `model_json_schema()`. `tool_choice` is pinned to one tool to force structured output.

**Tech Stack:** Python 3.11, Anthropic Python SDK (`anthropic.Anthropic.messages.create` with `tools` + `tool_choice`), Pydantic v2, pyyaml, pytest.

**Spec:** `docs/superpowers/specs/2026-05-12-manifest-builder-tool-use-design.md`

---

## File Structure

- **Modify:** `src/obify/core/manifest_builder.py` — replace agent + persistence layers; flip one prompt-contract bullet.
- **Modify:** `tests/unit/test_manifest_builder.py` — rewrite one existing test to mock `tool_use`; add one new failure-mode test.

No new files. No new exports.

---

## Task 1: Refactor agent + persistence layers to tool_use

**Files:**
- Modify: `src/obify/core/manifest_builder.py`
- Modify: `tests/unit/test_manifest_builder.py`

- [ ] **Step 1: Rewrite the existing happy-path test to mock a `tool_use` block**

In `tests/unit/test_manifest_builder.py`, replace `test_generate_manifest_writes_valid_generated_manifest` with this version:

```python
def test_generate_manifest_writes_valid_generated_manifest(tmp_path: Path, monkeypatch):
    video = _make_episode(tmp_path)
    payload = {
        "version": 1,
        "title": "Test",
        "slug": "test",
        "output": {
            "resolution": "1920x1080",
            "framerate": 30,
            "format": "mp4",
            "codec": "h264",
        },
        "scenes": [
            {
                "id": "scene-01",
                "voiceover": "assets/voiceover/scene-01.mp3",
                "visuals": [
                    {"type": "still", "path": "assets/stills/shot-01.png"},
                ],
            },
        ],
    }

    fake_tool_use = Mock()
    fake_tool_use.type = "tool_use"
    fake_tool_use.name = "submit_manifest"
    fake_tool_use.input = payload
    fake_response = Mock(content=[fake_tool_use])
    fake_client = Mock()
    fake_client.messages.create.return_value = fake_response
    fake_module = Mock()
    fake_module.Anthropic.return_value = fake_client
    monkeypatch.setitem(__import__("sys").modules, "anthropic", fake_module)

    settings = Settings(agent=AgentSettings(api_key="test-key", model="test-model"))
    result = generate_manifest(video, settings)

    assert result.output_path == video / "manifest.generated.yaml"
    assert result.output_path.exists()
    call = fake_client.messages.create.call_args
    assert call.kwargs["tool_choice"] == {"type": "tool", "name": "submit_manifest"}
    assert call.kwargs["tools"][0]["name"] == "submit_manifest"
    assert "input_schema" in call.kwargs["tools"][0]
```

- [ ] **Step 2: Run the test and verify it fails**

Run: `python -m pytest tests/unit/test_manifest_builder.py::test_generate_manifest_writes_valid_generated_manifest -v --basetemp=./.pytest-tmp`

Expected: FAIL. The current implementation calls `messages.create` without `tools` / `tool_choice` and reads `response.content[*].text`, so the `Mock()` for `fake_tool_use.text` would coerce to a `Mock` object that breaks `_clean_yaml_text`'s `yaml.safe_load`. Exact error doesn't matter — only that the test does not pass.

- [ ] **Step 3: Replace the agent layer in `manifest_builder.py`**

In `src/obify/core/manifest_builder.py`:

a) Change the imports at the top of the file. Replace:

```python
from obify.core.manifest import load_manifest
```

with:

```python
from pydantic import ValidationError

from obify.core.manifest import ManifestModel
```

b) Delete the existing `_call_anthropic_manifest_agent`, `_clean_yaml_text`, and `_validate_generated_manifest` functions.

c) Replace the body of `generate_manifest` (keep its signature and `ManifestBuildResult` return) with:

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

d) Append the new agent layer and persistence layer at the bottom of the file (after `_sentence_lines`):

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

- [ ] **Step 4: Run the happy-path test and verify it passes**

Run: `python -m pytest tests/unit/test_manifest_builder.py::test_generate_manifest_writes_valid_generated_manifest -v --basetemp=./.pytest-tmp`

Expected: PASS.

- [ ] **Step 5: Run the full `test_manifest_builder` file**

Run: `python -m pytest tests/unit/test_manifest_builder.py -v --basetemp=./.pytest-tmp`

Expected: all four existing tests pass (the prompt-construction tests and the api-key requirement test should be unaffected).

- [ ] **Step 6: Commit**

```bash
git add src/obify/core/manifest_builder.py tests/unit/test_manifest_builder.py
git commit -m "refactor(manifest_builder): structured tool_use response for generate_manifest

ManifestModel.model_json_schema() is the tool input schema. tool_choice
forces a single submit_manifest call. Validate-then-dump replaces the
prior write-then-load round-trip and the markdown-fence cleanup."
```

---

## Task 2: Add failure-mode test for missing tool_use block

**Files:**
- Modify: `tests/unit/test_manifest_builder.py`

- [ ] **Step 1: Add the failure-mode test**

Append to `tests/unit/test_manifest_builder.py`:

```python
def test_generate_manifest_raises_when_tool_use_missing(tmp_path: Path, monkeypatch):
    video = _make_episode(tmp_path)

    fake_text_block = Mock()
    fake_text_block.type = "text"
    fake_text_block.text = "I refuse to use the tool."
    fake_response = Mock(content=[fake_text_block])
    fake_client = Mock()
    fake_client.messages.create.return_value = fake_response
    fake_module = Mock()
    fake_module.Anthropic.return_value = fake_client
    monkeypatch.setitem(__import__("sys").modules, "anthropic", fake_module)

    settings = Settings(agent=AgentSettings(api_key="test-key", model="test-model"))
    try:
        generate_manifest(video, settings)
    except ManifestBuilderError as exc:
        assert "tool_use" in str(exc)
    else:
        raise AssertionError("expected ManifestBuilderError")
```

- [ ] **Step 2: Run the new test and verify it passes**

Run: `python -m pytest tests/unit/test_manifest_builder.py::test_generate_manifest_raises_when_tool_use_missing -v --basetemp=./.pytest-tmp`

Expected: PASS. The agent layer raises `ManifestBuilderError("manifest agent did not return a tool_use block")` when no `tool_use` block is present.

- [ ] **Step 3: Commit**

```bash
git add tests/unit/test_manifest_builder.py
git commit -m "test(manifest_builder): cover missing tool_use response path"
```

---

## Task 3: Flip the channel-defaults prompt directive

**Files:**
- Modify: `src/obify/core/manifest_builder.py`

The tool schema (mirroring `ManifestModel`) requires all `output` subfields. The current contract bullet tells Claude to omit channel-default-owned fields, which would now produce schema-rejected tool calls. Flip the directive so the prompt and schema agree.

- [ ] **Step 1: Update the contract bullet**

In `src/obify/core/manifest_builder.py`, in `_manifest_contract_section`, replace this exact line:

```
- Preserve channel defaults by omitting fields the channel already owns unless
  this episode needs a specific override.
```

with:

```
- Fill every required field defined by the schema (including those a channel
  would normally default — `output.resolution`, `output.framerate`,
  `output.format`, `output.codec`). Channel defaults still merge at render
  time; explicit values here are harmless and make the manifest self-contained.
```

- [ ] **Step 2: Run the full test file**

Run: `python -m pytest tests/unit/test_manifest_builder.py -v --basetemp=./.pytest-tmp`

Expected: all five tests pass. The prompt assertions in `test_build_manifest_prompt_collects_episode_inputs` and `test_build_manifest_prompt_includes_schema_enums` do not reference the old or new bullet, so they are unaffected.

- [ ] **Step 3: Commit**

```bash
git add src/obify/core/manifest_builder.py
git commit -m "prompt(manifest_builder): require every schema field, not omit channel defaults

The tool input schema is ManifestModel.model_json_schema(), so optional
omission would fail tool validation. Channel defaults still merge at
render time; explicit values are harmless."
```

---

## Task 4: Run the full repo test suite and verify no regressions

**Files:**
- (none modified — verification only)

- [ ] **Step 1: Run the full unit test suite**

Run: `python -m pytest tests/unit -q --basetemp=./.pytest-tmp`

Expected: every test passes. If a test elsewhere imported `_call_anthropic_manifest_agent`, `_clean_yaml_text`, or `_validate_generated_manifest` (the removed helpers), it will fail here — fix by removing the import and adapting to the new path. No such imports are expected based on the current codebase.

- [ ] **Step 2: If integration tests exist and are runnable locally, run them**

Run: `python -m pytest tests/integration -q --basetemp=./.pytest-tmp` (skip if absent or requires network).

Expected: pass, or unchanged from main.

---
