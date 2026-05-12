from pathlib import Path
from unittest.mock import Mock

import yaml

from obify.core.manifest_builder import (
    ManifestBuilderError,
    MOTION_FIT_VALUES,
    MUSIC_EXTEND_TO_VALUES,
    STILL_FIT_VALUES,
    TRANSITION_IN_VALUES,
    build_manifest_prompt,
    generate_manifest,
)
from obify.core.models import KEN_BURNS_VARIANTS
from obify.core.settings import AgentSettings, Settings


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
    assert "Response format" in prompt


def test_build_manifest_prompt_includes_schema_enums(tmp_path: Path):
    video = _make_episode(tmp_path)

    prompt = build_manifest_prompt(video)

    for value in TRANSITION_IN_VALUES:
        assert f"`{value}`" in prompt
    for value in KEN_BURNS_VARIANTS:
        assert f"`{value}`" in prompt
    for value in STILL_FIT_VALUES:
        assert f"`{value}`" in prompt
    for value in MOTION_FIT_VALUES:
        assert f"`{value}`" in prompt
    for value in MUSIC_EXTEND_TO_VALUES:
        assert f"`{value}`" in prompt
    assert "Root fields" in prompt
    assert "Still visual fields" in prompt
    assert "Motion visual fields" in prompt
    assert "Music and audio rules" in prompt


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
