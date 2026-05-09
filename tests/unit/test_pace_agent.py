import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from obify.core.models import Scene, StillVisual, VisualClip
from obify.core.pace.agent import (
    compute_durations,
    AgentResponseError,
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


def test_build_prompt_includes_descriptions_and_transcript():
    scene = _scene(["Pharaoh on throne", "Shiphrah listening"])
    transcription = _t([(0.0, 0.4, "Pharaoh"), (0.4, 0.8, "spoke")])
    prompt = _build_prompt(scene, transcription, scene_duration=10.0)
    assert "Pharaoh on throne" in prompt
    assert "Shiphrah listening" in prompt
    assert "Pharaoh" in prompt
    assert "0.0" in prompt or "0.00" in prompt


def test_parse_response_returns_durations():
    scene = _scene(["a", "b", "c"])
    response_json = """
    [
      {"visual": 0, "start": 0.0, "end": 3.0},
      {"visual": 1, "start": 3.0, "end": 5.5},
      {"visual": 2, "start": 5.5, "end": 10.0}
    ]
    """
    durations = _parse_response(response_json, scene, scene_duration=10.0)
    assert durations == pytest.approx([3.0, 2.5, 4.5])


def test_parse_response_extracts_json_from_surrounding_text():
    scene = _scene(["a", "b"])
    response = '''
    Sure, here is the alignment:
    ```json
    [
      {"visual": 0, "start": 0.0, "end": 4.0},
      {"visual": 1, "start": 4.0, "end": 10.0}
    ]
    ```
    '''
    durations = _parse_response(response, scene, scene_duration=10.0)
    assert durations == pytest.approx([4.0, 6.0])


def test_parse_response_raises_on_invalid_json():
    scene = _scene(["a"])
    with pytest.raises(AgentResponseError, match="not valid JSON"):
        _parse_response("not json at all", scene, scene_duration=10.0)


def test_parse_response_raises_on_missing_visual():
    scene = _scene(["a", "b", "c"])
    response_json = '[{"visual": 0, "start": 0, "end": 5}, {"visual": 1, "start": 5, "end": 10}]'
    with pytest.raises(AgentResponseError, match="missing"):
        _parse_response(response_json, scene, scene_duration=10.0)


def test_parse_response_raises_on_non_monotonic():
    scene = _scene(["a", "b"])
    response_json = '[{"visual": 0, "start": 5, "end": 10}, {"visual": 1, "start": 0, "end": 5}]'
    with pytest.raises(AgentResponseError, match="not monotonic|out of order"):
        _parse_response(response_json, scene, scene_duration=10.0)


def test_compute_durations_calls_anthropic_and_caches(tmp_path):
    scene = _scene(["pharaoh", "midwife"])
    transcription = _t([(0.0, 0.4, "Pharaoh"), (5.0, 5.4, "midwife")])
    settings = _settings_with_key(tmp_path)
    fake_response = MagicMock()
    fake_response.content = [MagicMock(text='[{"visual":0,"start":0,"end":5},'
                                            '{"visual":1,"start":5,"end":10}]')]
    fake_client = MagicMock()
    fake_client.messages.create.return_value = fake_response

    with patch("obify.core.pace.agent._anthropic_client", return_value=fake_client), \
         patch("obify.core.pace.agent._cache_path",
               return_value=tmp_path / "cache.json"):
        durations1 = compute_durations(scene, transcription,
                                        scene_duration=10.0, settings=settings)
        durations2 = compute_durations(scene, transcription,
                                        scene_duration=10.0, settings=settings)

    assert durations1 == pytest.approx([5.0, 5.0])
    assert durations2 == pytest.approx([5.0, 5.0])
    assert fake_client.messages.create.call_count == 1


def test_compute_durations_invalidates_cache_when_descriptions_change(tmp_path):
    settings = _settings_with_key(tmp_path)
    transcription = _t([(0.0, 0.4, "x")])
    fake_response = MagicMock()
    fake_response.content = [MagicMock(text='[{"visual":0,"start":0,"end":10}]')]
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
