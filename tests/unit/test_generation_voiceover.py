from pathlib import Path

import pytest
import yaml

from obify.generation import AssetType, JobStatus
from obify.generation.planner import plan_generation
from obify.generation.providers import fake_provider_registry
from obify.generation.voiceover import build_voiceovers
from obify.generation.voiceover.validation import VoiceoverValidationError


def _write_voiceover_manifest(
    video_dir: Path,
    *,
    text: str | None = "Hello world.",
    provider: str = "fake",
    model: str | None = None,
    direction: str | None = None,
) -> None:
    (video_dir / "assets" / "voiceover").mkdir(parents=True)
    voice_generation = {"provider": provider, "text": text}
    if model:
        voice_generation["model"] = model
    if direction:
        voice_generation["voiceover_direction"] = direction
    if text is None:
        del voice_generation["text"]
    (video_dir / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "Voiceover",
                "slug": "voiceover",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "scene-01",
                        "voiceover": {
                            "type": "generated",
                            "output": "assets/voiceover/scene-01.mp3",
                            "generation": voice_generation,
                        },
                        "visual": {
                            "type": "still",
                            "path": "assets/stills/scene-01.png",
                        },
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )


def test_build_voiceovers_dry_run_only_plans_voiceover_jobs(tmp_path: Path):
    _write_voiceover_manifest(tmp_path)

    result = build_voiceovers(tmp_path, dry_run=True)

    assert len(result.plan.jobs) == 1
    assert result.run.results[0].status == JobStatus.PENDING
    assert not (tmp_path / "cache" / "generation").exists()


def test_build_voiceovers_with_fake_provider_writes_output(tmp_path: Path):
    _write_voiceover_manifest(tmp_path)

    result = build_voiceovers(
        tmp_path,
        providers=fake_provider_registry(),
        provider_override="fake",
    )

    assert result.run.ok
    assert result.run.results[0].status == JobStatus.SUCCEEDED
    output = tmp_path / "assets" / "voiceover" / "scene-01.mp3"
    assert output.exists()
    assert output.stat().st_size > 0


def test_build_voiceovers_rejects_missing_text(tmp_path: Path):
    _write_voiceover_manifest(tmp_path, text=None)

    with pytest.raises(VoiceoverValidationError, match="generation.text"):
        build_voiceovers(
            tmp_path,
            providers=fake_provider_registry(),
            provider_override="fake",
        )


def test_voiceover_direction_compiles_for_elevenlabs_v3(tmp_path: Path):
    _write_voiceover_manifest(
        tmp_path,
        text="She stood at the gate. Then she waited.",
        provider="elevenlabs",
        model="eleven_v3",
        direction="tone: serious, intimate\npause after: She stood at the gate. 0.8s",
    )

    plan = plan_generation(tmp_path)
    job = plan.jobs_for(AssetType.VOICEOVER)[0]

    assert job.prompt == "[serious] [softly] She stood at the gate. [pause] Then she waited."
    assert job.params["voiceover_text"] == "She stood at the gate. Then she waited."
    assert job.params["voiceover_direction_mode"] == "elevenlabs_audio_tags"


def test_voiceover_direction_compiles_natural_pause_wording(tmp_path: Path):
    _write_voiceover_manifest(
        tmp_path,
        text="Two sticks. Enough for one small fire.",
        provider="elevenlabs",
        model="eleven_v3",
        direction="Measured, deliberate. Pause 0.5s after 'Two sticks.'",
    )

    plan = plan_generation(tmp_path)
    job = plan.jobs_for(AssetType.VOICEOVER)[0]

    assert job.prompt == "Two sticks. [pause] Enough for one small fire."
    assert job.params["voiceover_direction_mode"] == "elevenlabs_audio_tags"


def test_voiceover_direction_compiles_symbolic_sentence_pause(tmp_path: Path):
    _write_voiceover_manifest(
        tmp_path,
        text="She stops. The street goes silent.",
        provider="elevenlabs",
        model="eleven_multilingual_v2",
        direction="tone: restrained\npause after first sentence: 1.0s",
    )

    plan = plan_generation(tmp_path)
    job = plan.jobs_for(AssetType.VOICEOVER)[0]

    assert job.prompt == "She stops.\n\n The street goes silent."
    assert job.params["voiceover_direction_mode"] == "plain_text_pauses"


def test_voiceover_direction_places_pause_after_sentence_punctuation(tmp_path: Path):
    _write_voiceover_manifest(
        tmp_path,
        text="She stops.",
        provider="elevenlabs",
        model="eleven_v3",
        direction="Pause 1.0s after 'She stops.' Let the silence hold.",
    )

    plan = plan_generation(tmp_path)
    job = plan.jobs_for(AssetType.VOICEOVER)[0]

    assert job.prompt == "She stops. [pause]"


def test_voiceover_jobs_include_adjacent_scene_context(tmp_path: Path):
    (tmp_path / "assets" / "voiceover").mkdir(parents=True)
    (tmp_path / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "Voiceover",
                "slug": "voiceover",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "scene-01",
                        "voiceover": {
                            "type": "generated",
                            "output": "assets/voiceover/scene-01.mp3",
                            "generation": {
                                "provider": "elevenlabs",
                                "text": "First scene narration.",
                            },
                        },
                        "visual": {
                            "type": "still",
                            "path": "assets/stills/scene-01.png",
                        },
                    },
                    {
                        "id": "scene-02",
                        "voiceover": {
                            "type": "generated",
                            "output": "assets/voiceover/scene-02.mp3",
                            "generation": {
                                "provider": "elevenlabs",
                                "text": "Second scene narration.",
                            },
                        },
                        "visual": {
                            "type": "still",
                            "path": "assets/stills/scene-02.png",
                        },
                    },
                    {
                        "id": "scene-03",
                        "voiceover": {
                            "type": "generated",
                            "output": "assets/voiceover/scene-03.mp3",
                            "generation": {
                                "provider": "elevenlabs",
                                "text": "Third scene narration.",
                            },
                        },
                        "visual": {
                            "type": "still",
                            "path": "assets/stills/scene-03.png",
                        },
                    },
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    jobs = plan_generation(tmp_path).jobs_for(AssetType.VOICEOVER)

    assert jobs[0].params["next_text"] == "Second scene narration."
    assert "previous_text" not in jobs[0].params
    assert jobs[1].params["previous_text"] == "First scene narration."
    assert jobs[1].params["next_text"] == "Third scene narration."
    assert jobs[2].params["previous_text"] == "Second scene narration."
    assert "next_text" not in jobs[2].params
