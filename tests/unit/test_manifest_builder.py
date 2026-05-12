import sys
from pathlib import Path
from unittest.mock import Mock

import yaml

from obify.core.manifest_builder import (
    ManifestBuilderError,
    build_manifest_prompt,
    generate_manifest,
)
from obify.core.settings import AgentSettings, Settings
from obify.core.transcription import Transcription


def _make_episode(base: Path) -> Path:
    (base / "assets" / "voiceover").mkdir(parents=True)
    (base / "assets" / "stills").mkdir(parents=True)
    (base / "assets" / "music").mkdir(parents=True)
    (base / "cache" / "whisper").mkdir(parents=True)
    (base / "assets" / "voiceover" / "prompt.md").write_text("Voice prompt", encoding="utf-8")
    (base / "assets" / "stills" / "prompt.md").write_text("Still prompt", encoding="utf-8")
    (base / "assets" / "music" / "prompt.md").write_text("Music prompt", encoding="utf-8")
    (base / "assets" / "voiceover" / "scene-01.mp3").write_bytes(b"x")
    (base / "assets" / "stills" / "shot-01.png").write_bytes(b"x")
    (base / "assets" / "music" / "cue.mp3").write_bytes(b"x")
    (base / "cache" / "whisper" / "scene-01.mp3.transcription.json").write_text(
        '{"audio_hash":"x","words":[{"start":0.0,"end":0.5,"text":"Hello."}]}',
        encoding="utf-8",
    )
    (base / "manifest.yaml").write_text(
        yaml.safe_dump({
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
                    "visual": {"type": "still", "path": "assets/stills/shot-01.png"},
                },
            ],
        }, sort_keys=False),
        encoding="utf-8",
    )
    return base


class _FakeStream:
    """Minimal stand-in for `anthropic.Messages.stream(...)`'s context manager."""

    def __init__(self, events, final_message):
        self._events = events
        self._final = final_message

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __iter__(self):
        return iter(self._events)

    def get_final_message(self):
        return self._final


def _install_fake_anthropic(monkeypatch, *, content_blocks, events=()):
    fake_response = Mock(content=list(content_blocks))
    fake_stream = _FakeStream(events=list(events), final_message=fake_response)
    fake_client = Mock()
    fake_client.messages.stream.return_value = fake_stream
    fake_module = Mock()
    fake_module.Anthropic.return_value = fake_client
    monkeypatch.setitem(sys.modules, "anthropic", fake_module)
    return fake_client


def _install_fake_transcribe(monkeypatch):
    """Replace transcription.transcribe with a no-op that records its calls.

    Returns the list of (audio_path, cache_dir) tuples for assertion.
    """
    calls: list[tuple[Path, Path | None]] = []

    def fake_transcribe(audio, *, cache_dir=None, **kwargs):
        calls.append((Path(audio), cache_dir))
        return Transcription(words=[])

    monkeypatch.setattr("obify.core.transcription.transcribe", fake_transcribe)
    return calls


def _install_fake_audit(monkeypatch, *, errors: list[str] | None = None):
    """Replace manifest_audit.audit_manifest with a stub.

    Defaults to a passing report. Pass `errors=[...]` to simulate audit
    failures (each string becomes one error-level issue).
    """
    from obify.core.manifest_audit import ManifestAuditIssue, ManifestAuditReport

    error_msgs = list(errors or [])

    def fake_audit(manifest_path):
        return ManifestAuditReport(
            video_dir=Path(manifest_path).parent,
            manifest_path=Path(manifest_path),
            total_duration_sec=0.0,
            issues=[ManifestAuditIssue(level="error", message=m) for m in error_msgs],
        )

    monkeypatch.setattr("obify.core.manifest_audit.audit_manifest", fake_audit)


def _tool_use_block(payload: dict, *, block_id: str = "toolu_test") -> Mock:
    block = Mock()
    block.type = "tool_use"
    block.id = block_id
    block.name = "submit_manifest"
    block.input = payload
    return block


def _install_fake_anthropic_sequence(monkeypatch, *, content_block_lists):
    """Make `messages.stream(...)` return a different fake stream per call.

    Each item in ``content_block_lists`` becomes the ``content`` of one
    streamed response, in order.
    """
    streams = [
        _FakeStream(events=[], final_message=Mock(content=list(blocks)))
        for blocks in content_block_lists
    ]
    fake_client = Mock()
    fake_client.messages.stream.side_effect = streams
    fake_module = Mock()
    fake_module.Anthropic.return_value = fake_client
    monkeypatch.setitem(sys.modules, "anthropic", fake_module)
    return fake_client


def _input_json_delta_event(chunk: str) -> Mock:
    delta = Mock()
    delta.type = "input_json_delta"
    delta.partial_json = chunk
    event = Mock()
    event.type = "content_block_delta"
    event.delta = delta
    return event


def _valid_payload() -> dict:
    return {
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


def test_build_manifest_prompt_collects_episode_inputs(tmp_path: Path):
    video = _make_episode(tmp_path)

    prompt = build_manifest_prompt(video)

    assert prompt.startswith("You are the senior producer")
    assert "Voice prompt" in prompt
    assert "Set `duration_sec` on every visual" in prompt
    assert "Set `ken_burns`" in prompt
    assert "Do not include `pace` fields" in prompt
    assert "Still prompt" in prompt
    assert "Music prompt" in prompt
    assert "assets/stills/shot-01.png" in prompt
    assert "0.00-0.50: Hello." in prompt
    assert "audio total:" in prompt
    assert "Response format" in prompt


def test_generate_manifest_requires_agent_key(tmp_path: Path):
    video = _make_episode(tmp_path)

    try:
        generate_manifest(video, Settings())
    except ManifestBuilderError as exc:
        assert "api_key" in str(exc)
    else:
        raise AssertionError("expected ManifestBuilderError")


def test_generate_manifest_writes_valid_generated_manifest(tmp_path: Path, monkeypatch):
    video = _make_episode(tmp_path)
    _install_fake_transcribe(monkeypatch)
    _install_fake_audit(monkeypatch)
    fake_client = _install_fake_anthropic(
        monkeypatch,
        content_blocks=[_tool_use_block(_valid_payload())],
    )

    settings = Settings(agent=AgentSettings(api_key="test-key", model="test-model"))
    result = generate_manifest(video, settings)

    assert result.output_path == video / "manifest.generated.yaml"
    assert result.output_path.exists()
    call = fake_client.messages.stream.call_args
    assert call.kwargs["tool_choice"] == {"type": "tool", "name": "submit_manifest"}
    assert call.kwargs["tools"][0]["name"] == "submit_manifest"
    assert "input_schema" in call.kwargs["tools"][0]


def test_generate_manifest_raises_when_tool_use_missing(tmp_path: Path, monkeypatch):
    video = _make_episode(tmp_path)
    _install_fake_transcribe(monkeypatch)
    _install_fake_audit(monkeypatch)
    fake_text_block = Mock()
    fake_text_block.type = "text"
    fake_text_block.text = "I refuse to use the tool."
    _install_fake_anthropic(monkeypatch, content_blocks=[fake_text_block])

    settings = Settings(agent=AgentSettings(api_key="test-key", model="test-model"))
    try:
        generate_manifest(video, settings)
    except ManifestBuilderError as exc:
        assert "tool_use" in str(exc)
    else:
        raise AssertionError("expected ManifestBuilderError")


def test_generate_manifest_emits_status_stages(tmp_path: Path, monkeypatch):
    """status_cb receives the transcribe/prompt/agent/validating stages in
    order, plus streamed-char milestones during the Claude call."""
    video = _make_episode(tmp_path)
    _install_fake_transcribe(monkeypatch)
    _install_fake_audit(monkeypatch)
    events = [
        _input_json_delta_event("x" * 1200),  # crosses the 1000-char milestone
        _input_json_delta_event("y" * 1200),  # crosses the 2000-char milestone
    ]
    _install_fake_anthropic(
        monkeypatch,
        content_blocks=[_tool_use_block(_valid_payload())],
        events=events,
    )

    settings = Settings(agent=AgentSettings(api_key="test-key", model="test-model"))
    statuses: list[str] = []
    generate_manifest(video, settings, status_cb=statuses.append)

    assert any(s.startswith("transcribing") for s in statuses)
    prompt_idx = statuses.index("building prompt")
    assert any(s.startswith("transcribing") for s in statuses[:prompt_idx])
    assert any(s.startswith("calling Claude") for s in statuses)
    drafting = [s for s in statuses if "drafting" in s]
    assert len(drafting) >= 2  # one milestone per accumulated 1000 chars
    assert any("validating" in s for s in statuses)
    assert any("auditing" in s for s in statuses)


def test_generate_manifest_auto_transcribes_each_voiceover(tmp_path: Path, monkeypatch):
    """Every .mp3 in assets/voiceover/ is fed to transcription.transcribe()
    with the per-video Whisper cache directory, so users do not need to run
    `obify transcribe` separately."""
    video = _make_episode(tmp_path)
    (video / "assets" / "voiceover" / "scene-02.mp3").write_bytes(b"y")
    transcribe_calls = _install_fake_transcribe(monkeypatch)
    _install_fake_audit(monkeypatch)
    _install_fake_anthropic(
        monkeypatch,
        content_blocks=[_tool_use_block(_valid_payload())],
    )

    settings = Settings(agent=AgentSettings(api_key="test-key", model="test-model"))
    generate_manifest(video, settings)

    audio_names = sorted(call[0].name for call in transcribe_calls)
    assert audio_names == ["scene-01.mp3", "scene-02.mp3"]
    expected_cache_dir = video / "cache" / "whisper"
    assert all(call[1] == expected_cache_dir for call in transcribe_calls)


def test_generate_manifest_retries_on_validation_error(tmp_path: Path, monkeypatch):
    """If Pydantic rejects the first tool_use payload, generate_manifest
    replays the failed call as a tool_use turn, sends back a tool_result
    with the validation error, and uses the corrected second response."""
    video = _make_episode(tmp_path)
    _install_fake_transcribe(monkeypatch)
    _install_fake_audit(monkeypatch)

    invalid_payload = _valid_payload()
    # subtle_pan_up is not in the ken_burns enum — Claude invented it.
    invalid_payload["scenes"][0]["visuals"][0]["ken_burns"] = "subtle_pan_up"

    fake_client = _install_fake_anthropic_sequence(
        monkeypatch,
        content_block_lists=[
            [_tool_use_block(invalid_payload, block_id="toolu_001")],
            [_tool_use_block(_valid_payload(), block_id="toolu_002")],
        ],
    )

    settings = Settings(agent=AgentSettings(api_key="test-key", model="test-model"))
    statuses: list[str] = []
    result = generate_manifest(video, settings, status_cb=statuses.append)

    assert result.output_path.exists()
    assert fake_client.messages.stream.call_count == 2

    retry_messages = fake_client.messages.stream.call_args_list[1].kwargs["messages"]
    assert len(retry_messages) == 3
    assert retry_messages[1]["role"] == "assistant"
    assert retry_messages[1]["content"][0]["type"] == "tool_use"
    assert retry_messages[1]["content"][0]["id"] == "toolu_001"
    assert retry_messages[2]["role"] == "user"
    tool_result = retry_messages[2]["content"][0]
    assert tool_result["type"] == "tool_result"
    assert tool_result["tool_use_id"] == "toolu_001"
    assert tool_result["is_error"] is True
    assert "ken_burns" in tool_result["content"]
    assert "subtle_pan_up" in tool_result["content"]

    assert any("validation failed" in s for s in statuses)


def test_generate_manifest_raises_after_max_retries(tmp_path: Path, monkeypatch):
    """If every attempt (initial + retries) returns an invalid payload,
    surface a single ManifestBuilderError after the cap."""
    video = _make_episode(tmp_path)
    _install_fake_transcribe(monkeypatch)
    _install_fake_audit(monkeypatch)

    invalid_payload = _valid_payload()
    invalid_payload["scenes"][0]["visuals"][0]["ken_burns"] = "subtle_pan_up"

    fake_client = _install_fake_anthropic_sequence(
        monkeypatch,
        content_block_lists=[
            [_tool_use_block(invalid_payload, block_id=f"toolu_{i:03d}")]
            for i in range(3)  # initial + 2 retries
        ],
    )

    settings = Settings(agent=AgentSettings(api_key="test-key", model="test-model"))
    try:
        generate_manifest(video, settings)
    except ManifestBuilderError as exc:
        assert "did not validate" in str(exc)
        assert "3 attempts" in str(exc)
    else:
        raise AssertionError("expected ManifestBuilderError")

    assert fake_client.messages.stream.call_count == 3


def test_generate_manifest_raises_on_audit_failure(tmp_path: Path, monkeypatch):
    """If audit returns error-level issues, the final manifest is not
    written and the draft survives for inspection."""
    video = _make_episode(tmp_path)
    _install_fake_transcribe(monkeypatch)
    _install_fake_audit(
        monkeypatch,
        errors=[
            "scene 02-ident visual durations total 15.00s, "
            "but voiceover is 5.44s",
        ],
    )
    _install_fake_anthropic(
        monkeypatch,
        content_blocks=[_tool_use_block(_valid_payload())],
    )

    settings = Settings(agent=AgentSettings(api_key="test-key", model="test-model"))
    try:
        generate_manifest(video, settings)
    except ManifestBuilderError as exc:
        assert "failed audit" in str(exc)
        assert "02-ident" in str(exc)
    else:
        raise AssertionError("expected ManifestBuilderError")

    # The final name must NOT exist; the draft survives for inspection.
    assert not (video / "manifest.generated.yaml").exists()
    assert (video / "manifest.generated.draft.yaml").exists()
