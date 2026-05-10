import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from obify.core.models import MotionVisual, Scene, StillVisual, VisualClip
from obify.core.pace.agent import (
    compute_durations,
    AgentResponseError,
    _alignment_tool_schema,
    _build_prompt,
    _parse_response,
    _cache_path,
)
from obify.core.settings import Settings, AgentSettings
from obify.core.transcription import Transcription, Word


def _scene(descriptions: list[str]) -> Scene:
    return Scene(
        id="s",
        start_sec=0.0,
        duration_sec=10.0,
        voiceover_path=Path("/vo.mp3"),
        visuals=[
            VisualClip(visual=StillVisual(path=Path(f"/{i}.png")), description=d)
            for i, d in enumerate(descriptions)
        ],
        transition_in=None,
        pace="agent",
    )


def _t(words: list[tuple[float, float, str]]) -> Transcription:
    return Transcription(words=[Word(start=s, end=e, text=t) for s, e, t in words])


def _settings_with_key(tmp_path) -> Settings:
    return Settings(agent=AgentSettings(api_key="sk-test", model="claude-sonnet-4-6"))


def _tool_use_response(visuals: list[dict]) -> MagicMock:
    """Build a fake Anthropic response with a single tool_use content block."""
    fake_block = MagicMock()
    fake_block.type = "tool_use"
    fake_block.input = {"visuals": visuals}
    fake_response = MagicMock()
    fake_response.content = [fake_block]
    return fake_response


def test_build_prompt_includes_descriptions_and_transcript():
    scene = _scene(["Pharaoh on throne", "Shiphrah listening"])
    transcription = _t([(0.0, 0.4, "Pharaoh"), (0.4, 0.8, "spoke.")])
    prompt = _build_prompt(scene, transcription, scene_duration=10.0)
    assert "Pharaoh on throne" in prompt
    assert "Shiphrah listening" in prompt
    assert "Pharaoh" in prompt
    assert "0.0" in prompt or "0.00" in prompt
    assert "Sentence / narration beats" in prompt


def test_parse_response_returns_durations():
    scene = _scene(["a", "b", "c"])
    data = {"visuals": [
        {"start": 0.0, "end": 3.0, "ken_burns": "slow_zoom_in"},
        {"start": 3.0, "end": 5.5, "ken_burns": "subtle_zoom_out"},
        {"start": 5.5, "end": 10.0, "ken_burns": "pan_left"},
    ]}
    result = _parse_response(data, scene, scene_duration=10.0)
    assert result.durations == pytest.approx([3.0, 2.5, 4.5])


def test_parse_response_raises_on_missing_visual():
    scene = _scene(["a", "b", "c"])
    data = {"visuals": [
        {"start": 0, "end": 5, "ken_burns": None},
        {"start": 5, "end": 10, "ken_burns": None},
    ]}
    with pytest.raises(AgentResponseError, match="missing"):
        _parse_response(data, scene, scene_duration=10.0)


def test_parse_response_raises_on_non_monotonic():
    scene = _scene(["a", "b"])
    data = {"visuals": [
        {"start": 5, "end": 10, "ken_burns": None},
        {"start": 0, "end": 5, "ken_burns": None},
    ]}
    with pytest.raises(AgentResponseError, match="first visual|contiguous"):
        _parse_response(data, scene, scene_duration=10.0)


def test_parse_response_raises_on_gap():
    scene = _scene(["a", "b"])
    data = {"visuals": [
        {"start": 0, "end": 4, "ken_burns": None},
        {"start": 5, "end": 10, "ken_burns": None},
    ]}
    with pytest.raises(AgentResponseError, match="not contiguous"):
        _parse_response(data, scene, scene_duration=10.0)


def test_parse_response_raises_when_last_clip_does_not_cover_scene():
    scene = _scene(["a", "b"])
    data = {"visuals": [
        {"start": 0, "end": 4, "ken_burns": None},
        {"start": 4, "end": 9, "ken_burns": None},
    ]}
    with pytest.raises(AgentResponseError, match="last visual"):
        _parse_response(data, scene, scene_duration=10.0)


def test_compute_durations_calls_anthropic_and_caches(tmp_path):
    scene = _scene(["pharaoh", "midwife"])
    transcription = _t([(0.0, 0.4, "Pharaoh"), (5.0, 5.4, "midwife")])
    settings = _settings_with_key(tmp_path)
    fake_response = _tool_use_response([
        {"start": 0, "end": 5, "ken_burns": None},
        {"start": 5, "end": 10, "ken_burns": None},
    ])
    fake_client = MagicMock()
    fake_client.messages.create.return_value = fake_response

    with patch("obify.core.pace.agent._anthropic_client", return_value=fake_client), \
         patch("obify.core.pace.agent._cache_path",
               return_value=tmp_path / "cache.json"):
        result1 = compute_durations(scene, transcription,
                                     scene_duration=10.0, settings=settings)
        result2 = compute_durations(scene, transcription,
                                     scene_duration=10.0, settings=settings)

    assert result1.durations == pytest.approx([5.0, 5.0])
    assert result2.durations == pytest.approx([5.0, 5.0])
    assert fake_client.messages.create.call_count == 1


def test_compute_durations_invalidates_cache_when_descriptions_change(tmp_path):
    settings = _settings_with_key(tmp_path)
    transcription = _t([(0.0, 0.4, "x")])
    fake_response = _tool_use_response([
        {"start": 0, "end": 10, "ken_burns": None},
    ])
    fake_client = MagicMock()
    fake_client.messages.create.return_value = fake_response

    with patch("obify.core.pace.agent._anthropic_client", return_value=fake_client), \
         patch("obify.core.pace.agent._cache_path",
               return_value=tmp_path / "cache.json"):
        compute_durations(_scene(["original"]), transcription, 10.0, settings)
        compute_durations(_scene(["different"]), transcription, 10.0, settings)

    assert fake_client.messages.create.call_count == 2


def test_compute_durations_raises_when_no_api_key(tmp_path):
    settings = Settings(agent=AgentSettings(api_key=None))
    scene = _scene(["x"])
    transcription = _t([(0.0, 0.4, "x")])
    with pytest.raises(AgentResponseError, match="api_key"):
        compute_durations(scene, transcription, 10.0, settings)


def test_compute_durations_raises_when_no_tool_use_block(tmp_path):
    """If model returns text instead of using the tool, raise a clear error."""
    settings = _settings_with_key(tmp_path)
    scene = _scene(["a"])
    transcription = _t([(0.0, 1.0, "x")])

    fake_block = MagicMock()
    fake_block.type = "text"  # not tool_use
    fake_response = MagicMock()
    fake_response.content = [fake_block]
    fake_client = MagicMock()
    fake_client.messages.create.return_value = fake_response

    with patch("obify.core.pace.agent._anthropic_client", return_value=fake_client), \
         patch("obify.core.pace.agent._cache_path",
               return_value=tmp_path / "cache.json"):
        with pytest.raises(AgentResponseError, match="no tool_use block"):
            compute_durations(scene, transcription, 10.0, settings)


def test_parse_response_extracts_ken_burns():
    scene = _scene(["a", "b"])
    data = {"visuals": [
        {"start": 0, "end": 5, "ken_burns": "slow_zoom_in"},
        {"start": 5, "end": 10, "ken_burns": "dramatic_zoom_out"},
    ]}
    result = _parse_response(data, scene, scene_duration=10.0)
    assert result.durations == pytest.approx([5.0, 5.0])
    assert result.ken_burns == ["slow_zoom_in", "dramatic_zoom_out"]


def test_parse_response_tolerates_null_ken_burns():
    """Motion clips get null ken_burns, which is valid."""
    scene = _scene(["a", "b"])
    data = {"visuals": [
        {"start": 0, "end": 5, "ken_burns": "slow_zoom_in"},
        {"start": 5, "end": 10, "ken_burns": None},
    ]}
    result = _parse_response(data, scene, scene_duration=10.0)
    assert result.ken_burns == ["slow_zoom_in", None]


def test_parse_response_rejects_unknown_ken_burns():
    """Defensive check — schema's enum should already block, but our parser also validates."""
    scene = _scene(["a"])
    data = {"visuals": [{"start": 0, "end": 10, "ken_burns": "crazy_spin"}]}
    with pytest.raises(AgentResponseError, match="unknown ken_burns"):
        _parse_response(data, scene, scene_duration=10.0)


def test_prompt_includes_ken_burns_guidance():
    scene = _scene(["a"])
    transcription = _t([(0.0, 1.0, "x")])
    prompt = _build_prompt(scene, transcription, 1.0)
    # Sentiment guidance is in the prompt body
    assert "subtle_*" in prompt or "subtle_" in prompt
    assert "dramatic_" in prompt
    assert "submit_alignment" in prompt


def test_alignment_tool_schema_lists_all_ken_burns_variants():
    from obify.core.models import KEN_BURNS_VARIANTS
    schema = _alignment_tool_schema()
    enum = schema["input_schema"]["properties"]["visuals"]["items"]["properties"]["ken_burns"]["enum"]
    for v in KEN_BURNS_VARIANTS:
        assert v in enum
    assert None in enum  # null sentinel for motion clips


def test_prompt_tags_visual_type():
    """Stills and motion clips are tagged so the agent knows which need ken_burns."""
    scene = Scene(
        id="s",
        start_sec=0.0,
        duration_sec=10.0,
        voiceover_path=Path("/vo.mp3"),
        visuals=[
            VisualClip(visual=StillVisual(path=Path("/0.png")),
                       description="still beat"),
            VisualClip(visual=MotionVisual(path=Path("/1.mp4")),
                       description="motion beat"),
        ],
        transition_in=None,
        pace="agent",
    )
    prompt = _build_prompt(scene, _t([(0.0, 1.0, "x")]), 10.0)
    assert "(still)" in prompt
    assert "(motion)" in prompt
