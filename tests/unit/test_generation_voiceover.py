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
    tts_text: str | None = None,
    provider: str = "fake",
    model: str | None = None,
    direction: str | None = None,
) -> None:
    (video_dir / "assets" / "voiceover").mkdir(parents=True)
    voice_generation = {"provider": provider, "text": text}
    if model:
        voice_generation["model"] = model
    if tts_text:
        voice_generation["tts_text"] = tts_text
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


def test_voiceover_direction_is_ignored_without_tts_text(tmp_path: Path):
    _write_voiceover_manifest(
        tmp_path,
        text="She stood at the gate. Then she waited.",
        provider="elevenlabs",
        model="eleven_v3",
        direction="tone: serious, intimate\npause after: She stood at the gate. 0.8s",
    )

    plan = plan_generation(tmp_path)
    job = plan.jobs_for(AssetType.VOICEOVER)[0]

    assert job.prompt == "She stood at the gate. Then she waited."
    assert job.params["voiceover_text"] == "She stood at the gate. Then she waited."
    assert job.params["voiceover_prompt_mode"] == "clean_text"


def test_voiceover_tts_text_is_preferred_over_direction_compilation(tmp_path: Path):
    _write_voiceover_manifest(
        tmp_path,
        text="The buyer test is expanding again. Starting this month, three more markets will require verification before checkout.",
        tts_text="[focused] The buyer test is expanding again. Starting this month... three more markets will require verification before checkout.",
        provider="elevenlabs",
        model="eleven_v3",
        direction="tone: serious",
    )

    plan = plan_generation(tmp_path)
    job = plan.jobs_for(AssetType.VOICEOVER)[0]

    assert job.prompt == "[focused] The buyer test is expanding again. Starting this month... three more markets will require verification before checkout."
    assert job.params["voiceover_text"] == "The buyer test is expanding again. Starting this month, three more markets will require verification before checkout."
    assert job.params["voiceover_tts"] == job.prompt
    assert job.params["voiceover_prompt_mode"] == "tts_text"


def test_invalid_voiceover_tts_text_falls_back_to_clean_text(tmp_path: Path):
    _write_voiceover_manifest(
        tmp_path,
        text="The buyer test is expanding again.",
        tts_text="[standing] The buyer test is expanding again.",
        provider="elevenlabs",
        model="eleven_v3",
        direction="tone: serious",
    )

    plan = plan_generation(tmp_path)
    job = plan.jobs_for(AssetType.VOICEOVER)[0]

    assert job.prompt == "The buyer test is expanding again."
    assert "non-vocal tag [standing]" in job.params["voiceover_tts_rejected"]
    assert job.params["voiceover_prompt_mode"] == "clean_text"


def test_voiceover_tts_text_that_changes_words_falls_back_to_clean_text(tmp_path: Path):
    _write_voiceover_manifest(
        tmp_path,
        text="The buyer test is expanding again.",
        tts_text="[focused] The buyer test is expanding again today.",
        provider="elevenlabs",
        model="eleven_text_to_sound_v2",
    )

    plan = plan_generation(tmp_path)
    job = plan.jobs_for(AssetType.VOICEOVER)[0]

    assert job.prompt == "The buyer test is expanding again."
    assert job.params["voiceover_tts_rejected"] == "voiceover_tts changes the clean voiceover words"
    assert job.params["voiceover_prompt_mode"] == "clean_text"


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
