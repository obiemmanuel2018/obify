import json
from pathlib import Path

import pytest
import yaml

from obify.generation import (
    AssetType,
    GenerationJob,
    GenerationJobResult,
    GenerationPipelineResult,
    GenerationPlan,
    GenerationRunResult,
    GenerationStageResult,
    JobStatus,
    check_generation_readiness,
    estimate_plan_cost,
    plan_generation,
)
from obify.core.settings import Settings
from obify.generation.cache import (
    generation_input_hash,
    load_cached_result,
    request_path,
    result_path,
)
from obify.generation.errors import GenerationExecutionError, RetryableProviderError
from obify.generation.providers.base import ProviderRegistry, ProviderResult
from obify.generation.providers import fake_provider_registry
from obify.generation.runner import RetryPolicy, run_generation_plan
from obify.generation.motion.builder import _resolve_motion_job_timing
from obify.generation.stills.prompts import still_prompt
from obify.generation.video import build_video
from obify.generation.music.builder import _resolve_music_timing
from obify.generation.sfx.builder import (
    build_sound_effects,
    _resolve_ambience_job_timing,
    _resolve_sfx_job_timing,
)
from obify.generation.timing import (
    VoiceoverTimingEntry,
    reconcile_voiceover_timing,
    write_voiceover_timing_cache,
)
from obify.core.models import AudioSettings, OutputSettings, Scene, SceneList, StillVisual, VisualClip
from obify.generation.pipeline import _summary_payload
from obify.generation.providers.fal import _image_arguments


def _write_generated_manifest(video_dir: Path) -> None:
    (video_dir / "assets" / "stills").mkdir(parents=True)
    (video_dir / "assets" / "motion").mkdir(parents=True)
    (video_dir / "assets" / "voiceover").mkdir(parents=True)
    (video_dir / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "Generated Video",
                "slug": "generated-video",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "generation": {
                    "defaults": {
                        "stills": {"provider": "fal", "model": "flux-pro"},
                        "motion": {
                            "provider": "fal",
                            "model": "wan-2.7-i2v",
                            "duration": 5,
                            "resolution": "720p",
                        },
                        "voiceover": {"provider": "elevenlabs", "voice": "warm_male"},
                    }
                },
                "scenes": [
                    {
                        "id": "scene-01",
                        "still": {
                            "type": "generated",
                            "output": "assets/stills/scene-01.png",
                            "generation": {"prompt": "premium sneaker"},
                        },
                        "voiceover": {
                            "type": "generated",
                            "output": "assets/voiceover/scene-01.mp3",
                            "generation": {"text": "Meet the sneaker."},
                        },
                        "visual": {
                            "type": "generated_motion",
                            "source": "assets/stills/scene-01.png",
                            "output": "assets/motion/scene-01.mp4",
                            "generation": {"preset": "slow_product_push"},
                        },
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )


def test_plan_generation_detects_generated_assets(tmp_path: Path):
    _write_generated_manifest(tmp_path)

    plan = plan_generation(tmp_path)

    assert [job.asset_type for job in plan.jobs] == [
        AssetType.STILL,
        AssetType.VOICEOVER,
        AssetType.MOTION,
    ]
    assert all(job.status == JobStatus.PENDING for job in plan.jobs)
    motion = plan.jobs_for(AssetType.MOTION)[0]
    assert motion.provider == "fal"
    assert motion.model == "wan-2.7-i2v"
    assert "duration_sec" not in motion.params
    assert "timing_source" not in motion.params
    assert motion.params["clip_id"] == "scene-01_clip_01"
    assert motion.params["resolution"] == "720p"


def test_plan_generation_attaches_template_direction_to_visual_jobs(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    direction_dir = tmp_path / "cache" / "ae" / "directing"
    direction_dir.mkdir(parents=True)
    (direction_dir / "template-brief.json").write_text(
        json.dumps(
            {
                "version": 1,
                "template": {"id": "cinematic-doc"},
                "render_mode": "hybrid",
            }
        ),
        encoding="utf-8",
    )
    (direction_dir / "scene-slot-plan.json").write_text(
        json.dumps(
            {
                "version": 1,
                "scenes": [
                    {
                        "scene_id": "scene-01",
                        "script_intent": "Meet the sneaker.",
                        "must_preserve": ["the sneaker is the subject"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (direction_dir / "visual-style-briefs.json").write_text(
        json.dumps(
            {
                "version": 1,
                "briefs": [
                    {
                        "scene_id": "scene-01",
                        "script_intent": "Meet the sneaker.",
                        "must_preserve": ["the sneaker is the subject"],
                        "template_slots": ["hero-image"],
                        "visual_requirements": {
                            "safe_areas": {
                                "hero-image": {
                                    "left": 0.1,
                                    "top": 0.1,
                                    "right": 0.9,
                                    "bottom": 0.9,
                                }
                            },
                            "palette": ["charcoal", "muted gold"],
                            "negative_space": "leave empty left side for title",
                            "visual_style": "cinematic product documentary",
                        },
                        "prompt_guidance": "charcoal palette, empty left side for title",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (direction_dir / "typography-plan.json").write_text(
        json.dumps({"version": 1, "scenes": [{"scene_id": "scene-01", "title_card_copy": "Meet"}]}),
        encoding="utf-8",
    )
    (direction_dir / "motion-plan.json").write_text(
        json.dumps(
            {
                "version": 1,
                "scenes": [
                    {
                        "scene_id": "scene-01",
                        "motion_pace": "slow",
                        "generated_motion_guidance": "slow push, preserve product shape",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    plan = plan_generation(tmp_path)
    still = plan.jobs_for(AssetType.STILL)[0]
    motion = plan.jobs_for(AssetType.MOTION)[0]

    assert still.params["template_direction"]["template"]["id"] == "cinematic-doc"
    assert still.params["template_adaptation"]["slot"] == "hero-image"
    assert still.params["template_adaptation"]["script_intent"] == "Meet the sneaker."
    assert still.params["template_adaptation"]["must_preserve"] == ["the sneaker is the subject"]
    assert still.params["template_adaptation"]["safe_areas"]["hero-image"]["left"] == 0.1
    assert "charcoal palette" in still_prompt(still)
    assert "Safe-area constraints" in still_prompt(still)
    assert "do not add unsupported characters" in still_prompt(still)
    assert motion.params["template_adaptation"]["motion"]["motion_pace"] == "slow"


def test_generation_readiness_warns_for_incomplete_template_adaptation(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    direction_dir = tmp_path / "cache" / "ae" / "directing"
    direction_dir.mkdir(parents=True)
    (direction_dir / "template-brief.json").write_text(
        json.dumps({"version": 1, "template": {"id": "cinematic-doc"}, "render_mode": "hybrid"}),
        encoding="utf-8",
    )
    (direction_dir / "visual-style-briefs.json").write_text(
        json.dumps({"version": 1, "briefs": [{"scene_id": "scene-01", "prompt_guidance": "match template"}]}),
        encoding="utf-8",
    )

    report = check_generation_readiness(
        tmp_path,
        settings=Settings(),
        provider_override="fake",
    )
    messages = [issue.message for issue in report.warnings]

    assert any("missing script intent" in message for message in messages)
    assert any("missing safe-area" in message for message in messages)
    assert any("missing palette" in message for message in messages)


def test_plan_generation_detects_generated_video_clip(tmp_path: Path):
    (tmp_path / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "Generated Video",
                "slug": "generated-video",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "generation": {
                    "defaults": {
                        "stills": {
                            "provider": "fal",
                            "model": "openai/gpt-image-2",
                        },
                        "motion": {
                            "provider": "fal",
                            "model": "fal-ai/kling-video/v2.1/master/image-to-video",
                        },
                        "video": {
                            "provider": "fal",
                            "model": "bytedance/seedance-2.0/text-to-video",
                            "duration": 8,
                            "resolution": "720p",
                        }
                    }
                },
                "scenes": [
                        {
                            "id": "scene-01",
                            "voiceover": None,
                            "duration_sec": 8,
                            "visuals": [
                            {
                                "id": "scene-01_clip_01",
                                "type": "generated_video",
                                "source": "assets/stills/scene-01-keyframe.png",
                                "output": "assets/video/scene-01.mp4",
                                "characters": ["witness"],
                                "source_generation": {
                                    "prompt": "Cinematic dawn market street.",
                                },
                                "generation": {
                                    "prompt": "Slow handheld movement through the street.",
                                },
                            }
                        ],
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    plan = plan_generation(tmp_path)

    still = plan.jobs_for(AssetType.STILL)[0]
    assert still.output_path == (tmp_path / "assets" / "stills" / "scene-01-keyframe.png").resolve()
    assert still.prompt == "Cinematic dawn market street."
    assert still.provider == "fal"
    assert still.model == "openai/gpt-image-2"

    video = plan.jobs_for(AssetType.VIDEO)[0]
    assert video.asset_type == AssetType.VIDEO
    assert video.provider == "fal"
    assert video.model == "fal-ai/kling-video/v2.1/master/image-to-video"
    assert video.output_path == (tmp_path / "assets" / "video" / "scene-01.mp4").resolve()
    assert video.source_path == (tmp_path / "assets" / "stills" / "scene-01-keyframe.png").resolve()
    assert video.prompt == "Slow handheld movement through the street."
    assert video.params["clip_id"] == "scene-01_clip_01"
    assert video.params["generation_mode"] == "image_to_video"
    assert video.params["resolution"] == "720p"


def test_build_video_includes_generated_keyframe_still_job(tmp_path: Path):
    (tmp_path / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "Generated Video",
                "slug": "generated-video",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "generation": {
                    "defaults": {
                        "stills": {"provider": "fake"},
                        "video": {"provider": "fake"},
                    }
                },
                "scenes": [
                    {
                        "id": "scene-01",
                        "voiceover": None,
                        "duration_sec": 8,
                        "visuals": [
                            {
                                "id": "scene-01_clip_01",
                                "type": "generated_video",
                                "source": "assets/stills/scene-01-keyframe.png",
                                "output": "assets/video/scene-01.mp4",
                                "source_generation": {
                                    "prompt": "Cinematic dawn market street.",
                                },
                                "generation": {
                                    "prompt": "Slow handheld movement through the street.",
                                },
                            }
                        ],
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    result = build_video(tmp_path, dry_run=True, providers=fake_provider_registry())

    assert [job.asset_type for job in result.plan.jobs] == [AssetType.STILL, AssetType.VIDEO]
    assert result.plan.jobs[0].output_path == (
        tmp_path / "assets" / "stills" / "scene-01-keyframe.png"
    ).resolve()
    assert result.plan.jobs[1].source_path == result.plan.jobs[0].output_path


def test_estimate_plan_cost_prices_fal_keyframe_video_by_seconds():
    job = GenerationJob(
        scene_id="scene-01",
        asset_type=AssetType.VIDEO,
        output_path=Path("assets/video/scene-01.mp4"),
        provider="fal",
        model="fal-ai/kling-video/v2.1/master/image-to-video",
        source_path=Path("assets/stills/scene-01.png"),
        params={"duration_sec": 8, "generation_mode": "image_to_video"},
    )

    estimate = estimate_plan_cost(GenerationPlan(video_dir=Path("."), jobs=[job]))

    line = estimate.lines[0]
    assert line.asset_type == AssetType.VIDEO
    assert line.unit_label == "second"
    assert round(line.total_usd, 2) == 2.24


def test_plan_generation_adds_depthflow_motion_intent(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    manifest_path = tmp_path / "manifest.yaml"
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    data["generation"]["defaults"]["motion"]["provider"] = "depthflow"
    data["generation"]["defaults"]["motion"]["model"] = "cinematic-parallax"
    data["scenes"][0]["visual"]["generation"]["preset"] = "pan_right"
    data["scenes"][0]["visual"]["camera"] = {
        "move": "slow_push",
        "intensity": "dramatic",
        "anchor": "face_left_third",
    }
    manifest_path.write_text(yaml.safe_dump(data), encoding="utf-8")

    motion = plan_generation(tmp_path).jobs_for(AssetType.MOTION)[0]

    assert motion.provider == "depthflow"
    assert motion.model == "cinematic-parallax"
    assert motion.params["motion_intent"] == {
        "source": "camera",
        "move": "push",
        "direction": "in",
        "intensity": "dramatic",
        "anchor": "face_left_third",
        "settle_last_sec": 0.0,
        "zoom_scale": 1.35,
        "parallax_strength": 0.75,
    }


def test_plan_generation_maps_depthflow_preset_to_ken_burns_intent(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    manifest_path = tmp_path / "manifest.yaml"
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    data["generation"]["defaults"]["motion"]["provider"] = "depthflow"
    data["generation"]["defaults"]["motion"]["model"] = "cinematic-parallax"
    data["scenes"][0]["visual"]["generation"]["preset"] = "zoom_out_hold"
    manifest_path.write_text(yaml.safe_dump(data), encoding="utf-8")

    motion = plan_generation(tmp_path).jobs_for(AssetType.MOTION)[0]

    assert motion.params["motion_intent"]["source"] == "ken_burns"
    assert motion.params["motion_intent"]["move"] == "pull"
    assert motion.params["motion_intent"]["direction"] == "out"
    assert motion.params["motion_intent"]["settle_last_sec"] == 1.0


def test_plan_generation_adds_depthflow_motion_for_generated_still_ken_burns(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    manifest_path = tmp_path / "manifest.yaml"
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    data["generation"]["defaults"]["motion"]["provider"] = "depthflow"
    data["generation"]["defaults"]["motion"]["model"] = "cinematic-parallax"
    data["scenes"][0]["visual"] = {
        "id": "scene-01-main",
        "type": "generated_still",
        "output": "assets/stills/scene-01-main.png",
        "ken_burns": "subtle_pan_right",
        "generation": {"prompt": "premium sneaker detail"},
    }
    manifest_path.write_text(yaml.safe_dump(data), encoding="utf-8")

    plan = plan_generation(tmp_path)
    motion = plan.jobs_for(AssetType.MOTION)[0]

    assert motion.provider == "depthflow"
    assert motion.model == "cinematic-parallax"
    assert motion.source_path == tmp_path / "assets" / "stills" / "scene-01-main.png"
    assert motion.output_path == tmp_path / "assets" / "motion" / "scene-01-main.mp4"
    assert motion.preset == "subtle_pan_right"
    assert motion.params["clip_id"] == "scene-01-main"
    assert motion.params["source_visual_type"] == "generated_still"
    assert motion.params["motion_intent"]["source"] == "ken_burns"
    assert motion.params["motion_intent"]["direction"] == "right"


def test_plan_generation_adds_fal_motion_for_generated_still_ken_burns(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    manifest_path = tmp_path / "manifest.yaml"
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    data["generation"]["defaults"]["motion"]["provider"] = "fal"
    data["generation"]["defaults"]["motion"]["model"] = "fal-ai/kling-video/v2.1/master/image-to-video"
    data["scenes"][0]["visual"] = {
        "id": "scene-01-main",
        "type": "generated_still",
        "output": "assets/stills/scene-01-main.png",
        "ken_burns": "pan_right_settle",
        "generation": {"prompt": "winter coastline keyframe"},
    }
    manifest_path.write_text(yaml.safe_dump(data), encoding="utf-8")

    plan = plan_generation(tmp_path)
    motion = plan.jobs_for(AssetType.MOTION)[0]

    assert motion.provider == "fal"
    assert motion.model == "fal-ai/kling-video/v2.1/master/image-to-video"
    assert motion.source_path == tmp_path / "assets" / "stills" / "scene-01-main.png"
    assert motion.prompt == "winter coastline keyframe"
    assert motion.params["motion_intent"]["source"] == "ken_burns"
    assert motion.params["motion_intent"]["move"] == "pan"
    assert motion.params["motion_intent"]["direction"] == "right"
    assert motion.params["motion_intent"]["settle_last_sec"] == 1.0


def test_resolve_motion_job_timing_uses_visual_clip_window():
    job = GenerationJob(
        scene_id="scene-01",
        asset_type=AssetType.MOTION,
        output_path=Path("scene-01.mp4"),
        provider="fal",
        params={"clip_id": "scene-01-clip-02"},
    )

    resolved = _resolve_motion_job_timing(
        job,
        {
            "scene-01-clip-01": (0.0, 2.0),
            "scene-01-clip-02": (2.0, 3.5),
        },
    )

    assert resolved.params["start_sec"] == 2.0
    assert resolved.params["duration_sec"] == 3.5
    assert resolved.params["timing_source"] == "measured_visual_clip"


def test_resolve_motion_job_timing_requires_clip_id():
    job = GenerationJob(
        scene_id="scene-01",
        asset_type=AssetType.MOTION,
        output_path=Path("scene-01.mp4"),
        provider="fal",
        params={},
    )

    with pytest.raises(ValueError, match="requires clip_id"):
        _resolve_motion_job_timing(job, {})


def test_generation_cache_keys_include_clip_id_for_multi_clip_motion(tmp_path: Path):
    first = GenerationJob(
        scene_id="scene-01",
        asset_type=AssetType.MOTION,
        output_path=tmp_path / "assets" / "motion" / "scene-01-a.mp4",
        params={"clip_id": "scene-01-clip-01"},
    )
    second = GenerationJob(
        scene_id="scene-01",
        asset_type=AssetType.MOTION,
        output_path=tmp_path / "assets" / "motion" / "scene-01-b.mp4",
        params={"clip_id": "scene-01-clip-02"},
    )

    assert request_path(tmp_path, first) != request_path(tmp_path, second)
    assert result_path(tmp_path, first) != result_path(tmp_path, second)


def test_plan_generation_detects_generated_music(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    manifest_path = tmp_path / "manifest.yaml"
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    data["generation"]["defaults"]["music"] = {"provider": "fake", "model": "music-test"}
    data["audio"] = {
        "music": [
            {
                "path": "assets/music/main-bed.mp3",
                "role": "bed",
                "duration_sec": 8,
                "generation": {"prompt": "Warm instrumental bed"},
            }
        ]
    }
    (tmp_path / "assets" / "music").mkdir(parents=True)
    manifest_path.write_text(yaml.safe_dump(data), encoding="utf-8")

    music = plan_generation(tmp_path).jobs_for(AssetType.MUSIC)[0]

    assert music.scene_id == "music-01"
    assert music.provider == "fake"
    assert music.model == "music-test"
    assert music.prompt == "Warm instrumental bed"
    assert music.params["role"] == "bed"
    assert music.params["duration_sec"] == 8


def test_plan_generation_uses_measured_scene_range_for_bed_music(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    (tmp_path / "assets" / "voiceover" / "scene-01.mp3").write_bytes(b"voice")
    manifest_path = tmp_path / "manifest.yaml"
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    data["generation"]["defaults"]["music"] = {"provider": "fake", "model": "music-test"}
    data["scenes"].append(
        {
            "id": "scene-02",
            "voiceover": {
                "type": "generated",
                "output": "assets/voiceover/scene-02.mp3",
                "generation": {"text": "Second scene."},
            },
            "visual": {"type": "still", "path": "assets/stills/scene-01.png"},
        }
    )
    data["audio"] = {
        "music": [
            {
                "path": "assets/music/main-bed.mp3",
                "role": "bed",
                "start_scene_id": "scene-02",
                "generation": {"prompt": "Warm instrumental bed"},
            }
        ]
    }
    (tmp_path / "assets" / "music").mkdir(parents=True)
    manifest_path.write_text(yaml.safe_dump(data), encoding="utf-8")
    write_voiceover_timing_cache(
        tmp_path,
        [
            VoiceoverTimingEntry(
                scene_id="scene-01",
                voiceover="assets/voiceover/scene-01.mp3",
                duration_sec=12.5,
            ),
            VoiceoverTimingEntry(
                scene_id="scene-02",
                voiceover="assets/voiceover/scene-02.mp3",
                duration_sec=7.25,
            ),
        ],
    )

    music = plan_generation(tmp_path).jobs_for(AssetType.MUSIC)[0]

    assert music.params["start_sec"] == 12.5
    assert music.params["duration_sec"] == 7.25
    assert music.params["timing_source"] == "measured_voiceover"
    assert music.params["start_scene_id"] == "scene-02"
    assert music.params["end_scene_id"] == "scene-02"
    assert music.params["loop"] is True


def test_resolve_music_timing_overrides_stale_scene_range_duration(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    manifest_path = tmp_path / "manifest.yaml"
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    data["generation"]["defaults"]["music"] = {"provider": "fake", "model": "music-test"}
    data["scenes"].append(
        {
            "id": "scene-02",
            "voiceover": {
                "type": "generated",
                "output": "assets/voiceover/scene-02.mp3",
                "generation": {"text": "Second scene."},
            },
            "visual": {"type": "still", "path": "assets/stills/scene-01.png"},
        }
    )
    data["audio"] = {
        "music": [
            {
                "path": "assets/music/main-bed.mp3",
                "role": "bed",
                "start_scene_id": "scene-01",
                "end_scene_id": "scene-02",
                "duration_sec": 375.0,
                "generation": {"prompt": "Warm instrumental bed"},
            }
        ]
    }
    (tmp_path / "assets" / "music").mkdir(parents=True)
    manifest_path.write_text(yaml.safe_dump(data), encoding="utf-8")

    job = plan_generation(tmp_path).jobs_for(AssetType.MUSIC)[0]
    resolved = _resolve_music_timing(
        tmp_path,
        [job],
        voiceover_durations={"scene-01": 12.5, "scene-02": 7.25},
    )[0]

    assert resolved.params["start_sec"] == 0.0
    assert resolved.params["duration_sec"] == 19.75
    assert resolved.params["timing_source"] == "measured_voiceover"


def test_reconcile_voiceover_timing_reports_stale_cache(tmp_path: Path):
    voiceover = tmp_path / "assets" / "voiceover" / "scene-01.mp3"
    still = tmp_path / "assets" / "stills" / "scene-01.png"
    voiceover.parent.mkdir(parents=True)
    still.parent.mkdir(parents=True)
    voiceover.write_bytes(b"voice")
    still.write_bytes(b"image")
    write_voiceover_timing_cache(
        tmp_path,
        [
            VoiceoverTimingEntry(
                scene_id="scene-01",
                voiceover="assets/voiceover/scene-01.mp3",
                duration_sec=12.0,
            )
        ],
    )
    scene_list = SceneList(
        title="Timing",
        slug="timing",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=[
            Scene(
                id="scene-01",
                start_sec=0,
                duration_sec=6.0,
                voiceover_path=voiceover,
                visuals=[VisualClip(visual=StillVisual(path=still), duration_sec=6.0)],
                transition_in=None,
            )
        ],
        audio=AudioSettings(),
        intro=None,
        outro=None,
    )

    report = reconcile_voiceover_timing(tmp_path, scene_list)

    assert not report.ok
    assert report.issues[0].scene_id == "scene-01"
    assert "differs from measured scene duration" in report.issues[0].message


def test_plan_generation_detects_generated_sound_effects(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    manifest_path = tmp_path / "manifest.yaml"
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    data["generation"]["defaults"]["sfx"] = {
        "provider": "elevenlabs_sfx",
        "model": "eleven_text_to_sound_v2",
    }
    data["audio"] = {
        "sound_effects": [
            {
                "path": "assets/sfx/impact.mp3",
                "duration_sec": 2,
                "start_clip_id": "scene-01_clip_01",
                "mix": {"role": "hit", "base_gain_db": -8},
                "prompt_influence": 0.4,
                "generation": {"prompt": "cinematic impact braam"},
            }
        ]
    }
    (tmp_path / "assets" / "sfx").mkdir(parents=True)
    manifest_path.write_text(yaml.safe_dump(data), encoding="utf-8")

    sfx = plan_generation(tmp_path).jobs_for(AssetType.SFX)[0]

    assert sfx.scene_id == "sfx-01"
    assert sfx.provider == "elevenlabs_sfx"
    assert sfx.model == "eleven_text_to_sound_v2"
    assert sfx.prompt == "cinematic impact braam"
    assert "duration_sec" not in sfx.params
    assert "duration_sec_hint" not in sfx.params
    assert sfx.params["start_clip_id"] == "scene-01_clip_01"
    assert sfx.params["prompt_influence"] == 0.4


def test_plan_generation_detects_generated_ambience(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    manifest_path = tmp_path / "manifest.yaml"
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    data["generation"]["defaults"]["sfx"] = {
        "provider": "elevenlabs_sfx",
        "model": "eleven_text_to_sound_v2",
    }
    data["audio"] = {
        "ambience": [
            {
                "path": "assets/sfx/scene-01-ambience.mp3",
                "start_scene_id": "scene-01",
                "starts_before_scene_sec": 0.6,
                "ends_after_scene_sec": 0.8,
                "mix": {"role": "ambient", "base_gain_db": -18, "ducked_gain_db": -28},
                "generation": {"prompt": "quiet room tone"},
            }
        ]
    }
    (tmp_path / "assets" / "sfx").mkdir(parents=True)
    manifest_path.write_text(yaml.safe_dump(data), encoding="utf-8")

    ambience = plan_generation(tmp_path).jobs_for(AssetType.SFX)[0]

    assert ambience.scene_id == "ambience-01"
    assert ambience.provider == "elevenlabs_sfx"
    assert ambience.prompt == "quiet room tone"
    assert ambience.params["audio_layer"] == "ambience"
    assert ambience.params["start_scene_id"] == "scene-01"
    assert ambience.params["starts_before_scene_sec"] == 0.6
    assert ambience.params["ends_after_scene_sec"] == 0.8


def test_resolve_sfx_job_timing_caps_elevenlabs_sound_effect_duration():
    job = GenerationJob(
        scene_id="sfx-01",
        asset_type=AssetType.SFX,
        output_path=Path("impact.mp3"),
        provider="elevenlabs_sfx",
        params={
            "start_clip_id": "scene-01-clip-01",
            "end_clip_id": "scene-01-clip-01",
        },
    )

    resolved = _resolve_sfx_job_timing(job, {"scene-01-clip-01": (0.0, 65.0)})

    assert resolved.params["duration_sec"] == 30.0
    assert resolved.params["timing_source"] == "measured_visual_clip"


def test_resolve_sfx_job_timing_floors_elevenlabs_sound_effect_duration():
    job = GenerationJob(
        scene_id="sfx-01",
        asset_type=AssetType.SFX,
        output_path=Path("impact.mp3"),
        provider="elevenlabs_sfx",
        params={
            "start_clip_id": "scene-01-clip-01",
            "end_clip_id": "scene-01-clip-01",
        },
    )

    resolved = _resolve_sfx_job_timing(job, {"scene-01-clip-01": (0.0, 0.25)})

    assert resolved.params["duration_sec"] == 0.5


def test_resolve_sfx_job_timing_spans_start_to_end_clip():
    job = GenerationJob(
        scene_id="sfx-01",
        asset_type=AssetType.SFX,
        output_path=Path("impact.mp3"),
        provider="elevenlabs_sfx",
        params={
            "start_clip_id": "scene-01-clip-02",
            "end_clip_id": "scene-01-clip-03",
        },
    )

    resolved = _resolve_sfx_job_timing(
        job,
        {
            "scene-01-clip-01": (0.0, 2.0),
            "scene-01-clip-02": (2.0, 3.0),
            "scene-01-clip-03": (5.0, 4.0),
        },
    )

    assert resolved.params["start_sec"] == 2.0
    assert resolved.params["duration_sec"] == 7.0


def test_resolve_sfx_job_timing_requires_start_clip_id():
    job = GenerationJob(
        scene_id="sfx-01",
        asset_type=AssetType.SFX,
        output_path=Path("impact.mp3"),
        provider="elevenlabs_sfx",
        params={},
    )

    with pytest.raises(ValueError, match="requires start_clip_id"):
        _resolve_sfx_job_timing(job, {})


def test_resolve_ambience_job_timing_uses_scene_range():
    job = GenerationJob(
        scene_id="ambience-01",
        asset_type=AssetType.SFX,
        output_path=Path("ambience.mp3"),
        provider="elevenlabs_sfx",
        params={
            "audio_layer": "ambience",
            "start_scene_id": "scene-02",
            "end_scene_id": "scene-03",
            "starts_before_scene_sec": 0.6,
            "ends_after_scene_sec": 0.8,
        },
    )

    resolved = _resolve_ambience_job_timing(
        job,
        {
            "scene-01": (0.0, 2.0),
            "scene-02": (2.0, 3.0),
            "scene-03": (5.0, 4.0),
        },
    )

    assert resolved.params["start_sec"] == 1.4
    assert resolved.params["duration_sec"] == 8.4
    assert resolved.params["timing_source"] == "measured_scene_range"


def test_build_sound_effects_aligns_to_generated_visual_without_existing_still(tmp_path: Path):
    (tmp_path / "assets" / "voiceover").mkdir(parents=True)
    (tmp_path / "assets" / "sfx").mkdir(parents=True)
    (tmp_path / "assets" / "voiceover" / "scene-01.mp3").write_bytes(
        (
            "obify fake generation\n"
            + json.dumps(
                {
                    "asset_type": "voiceover",
                    "prompt": "Widow gathers sticks at the gate.",
                }
            )
        ).encode("utf-8")
    )
    (tmp_path / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "Generated SFX",
                "slug": "generated-sfx",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "generation": {
                    "defaults": {
                        "stills": {"provider": "fake"},
                        "voiceover": {"provider": "fake"},
                        "sfx": {"provider": "fake"},
                    }
                },
                "scenes": [
                    {
                        "id": "scene_01",
                        "voiceover": {
                            "type": "generated",
                            "output": "assets/voiceover/scene-01.mp3",
                            "generation": {"text": "Widow gathers sticks at the gate."},
                        },
                        "visual": {
                            "id": "scene_01_clip_01",
                            "type": "generated_still",
                            "output": "assets/stills/scene_01_clip_01.png",
                            "generation": {"prompt": "A widow near a dry city gate"},
                        },
                    }
                ],
                "audio": {
                    "sound_effects": [
                        {
                            "path": "assets/sfx/sticks.mp3",
                            "start_clip_id": "scene_01_clip_01",
                            "mix": {"role": "foley", "base_gain_db": -12},
                            "generation": {"prompt": "Dry sticks gathered softly"},
                        }
                    ]
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    result = build_sound_effects(
        tmp_path,
        providers=fake_provider_registry(),
        provider_override="fake",
    )

    sfx = result.plan.jobs[0]
    assert sfx.params["start_sec"] == 0.0
    assert sfx.params["duration_sec"] > 0
    assert sfx.params["timing_source"] == "measured_visual_clip"
    assert (tmp_path / "assets" / "sfx" / "sticks.mp3").exists()
    assert not (tmp_path / "assets" / "stills" / "scene_01_clip_01.png").exists()


def test_build_sound_effects_generates_scene_timed_ambience(tmp_path: Path):
    (tmp_path / "assets" / "voiceover").mkdir(parents=True)
    (tmp_path / "assets" / "sfx").mkdir(parents=True)
    (tmp_path / "assets" / "voiceover" / "scene-01.mp3").write_bytes(
        (
            "obify fake generation\n"
            + json.dumps(
                {
                    "asset_type": "voiceover",
                    "prompt": "The room stayed quiet.",
                }
            )
        ).encode("utf-8")
    )
    (tmp_path / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "Generated Ambience",
                "slug": "generated-ambience",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "generation": {
                    "defaults": {
                        "stills": {"provider": "fake"},
                        "voiceover": {"provider": "fake"},
                        "sfx": {"provider": "fake"},
                    }
                },
                "scenes": [
                    {
                        "id": "scene_01",
                        "voiceover": {
                            "type": "generated",
                            "output": "assets/voiceover/scene-01.mp3",
                            "generation": {"text": "The room stayed quiet."},
                        },
                        "visual": {
                            "type": "still",
                            "path": "assets/stills/scene_01.png",
                        },
                    }
                ],
                "audio": {
                    "ambience": [
                        {
                            "path": "assets/sfx/room-tone.mp3",
                            "start_scene_id": "scene_01",
                            "ends_after_scene_sec": 0.8,
                            "mix": {"role": "ambience", "base_gain_db": -18},
                            "generation": {"prompt": "Quiet room tone."},
                        }
                    ]
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    result = build_sound_effects(
        tmp_path,
        providers=fake_provider_registry(),
        provider_override="fake",
    )

    ambience = result.plan.jobs[0]
    assert ambience.params["audio_layer"] == "ambience"
    assert ambience.params["start_sec"] == 0.0
    assert ambience.params["duration_sec"] > 0
    assert ambience.params["timing_source"] == "measured_scene_range"
    assert (tmp_path / "assets" / "sfx" / "room-tone.mp3").exists()


def test_plan_generation_ignores_sfx_duration_hint(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    manifest_path = tmp_path / "manifest.yaml"
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    data["generation"]["defaults"]["sfx"] = {
        "provider": "elevenlabs_sfx",
        "model": "eleven_text_to_sound_v2",
    }
    data["audio"] = {
        "sound_effects": [
            {
                "path": "assets/sfx/impact.mp3",
                "duration_sec": 65,
                "start_clip_id": "scene-01_clip_01",
                "mix": {"role": "hit", "base_gain_db": -8},
                "generation": {"prompt": "cinematic impact braam"},
            }
        ]
    }
    (tmp_path / "assets" / "sfx").mkdir(parents=True)
    manifest_path.write_text(yaml.safe_dump(data), encoding="utf-8")

    sfx = plan_generation(tmp_path).jobs_for(AssetType.SFX)[0]

    assert "duration_sec" not in sfx.params
    assert "duration_sec_hint" not in sfx.params
    assert "timing_source" not in sfx.params
    assert sfx.params["start_clip_id"] == "scene-01_clip_01"


def test_plan_generation_reuses_duplicate_audio_prompts(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    manifest_path = tmp_path / "manifest.yaml"
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    data["generation"]["defaults"]["music"] = {"provider": "fake", "model": "music-test"}
    data["audio"] = {
        "music": [
            {
                "path": "assets/music/scene-01.mp3",
                "duration_sec": 8,
                "generation": {"prompt": "Warm instrumental bed"},
            },
            {
                "path": "assets/music/scene-02.mp3",
                "duration_sec": 8,
                "generation": {"prompt": "  warm   instrumental bed  "},
            },
        ]
    }
    (tmp_path / "assets" / "music").mkdir(parents=True)
    manifest_path.write_text(yaml.safe_dump(data), encoding="utf-8")

    jobs = plan_generation(tmp_path).jobs_for(AssetType.MUSIC)

    assert [job.status for job in jobs] == [JobStatus.PENDING, JobStatus.CACHED]
    assert jobs[1].params["reuse_from_scene_id"] == "music-01"
    assert jobs[1].params["reuse_from_output_path"] == str(jobs[0].output_path)
    estimate = estimate_plan_cost(GenerationPlan(video_dir=tmp_path, jobs=jobs))
    assert estimate.total_usd == 0.25


def test_run_generation_plan_copies_reused_audio_output(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    manifest_path = tmp_path / "manifest.yaml"
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    data["generation"]["defaults"]["music"] = {"provider": "fake", "model": "music-test"}
    data["audio"] = {
        "music": [
            {
                "path": "assets/music/scene-01.mp3",
                "duration_sec": 8,
                "generation": {"prompt": "Warm instrumental bed"},
            },
            {
                "path": "assets/music/scene-02.mp3",
                "duration_sec": 8,
                "generation": {"prompt": "Warm instrumental bed"},
            },
        ]
    }
    (tmp_path / "assets" / "music").mkdir(parents=True)
    manifest_path.write_text(yaml.safe_dump(data), encoding="utf-8")
    plan = GenerationPlan(
        video_dir=tmp_path,
        jobs=plan_generation(tmp_path).jobs_for(AssetType.MUSIC),
    )

    result = run_generation_plan(plan, providers=fake_provider_registry())

    assert [item.status for item in result.results] == [JobStatus.SUCCEEDED, JobStatus.CACHED]
    assert (tmp_path / "assets" / "music" / "scene-01.mp3").exists()
    assert (tmp_path / "assets" / "music" / "scene-02.mp3").read_bytes() == (
        tmp_path / "assets" / "music" / "scene-01.mp3"
    ).read_bytes()


def test_plan_generation_uses_channel_generation_defaults(tmp_path: Path):
    channel = tmp_path / "channels" / "brand"
    video = channel / "videos" / "episode"
    video.mkdir(parents=True)
    (video / "assets" / "stills").mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        yaml.safe_dump(
            {
                "defaults": {
                    "generation": {
                        "defaults": {
                            "stills": {
                                "provider": "fal",
                                "model": "openai/gpt-image-2",
                                "reference_model": "openai/gpt-image-2/edit",
                            }
                        }
                    }
                }
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    (video / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "Generated Video",
                "slug": "generated-video",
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
                        "still": {
                            "type": "generated",
                            "output": "assets/stills/scene-01.png",
                            "generation": {"prompt": "premium sneaker"},
                        },
                        "visual": {
                            "type": "still",
                            "path": "assets/stills/scene-01.png",
                            "duration_sec": 5,
                        },
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    still = plan_generation(video).jobs_for(AssetType.STILL)[0]

    assert still.provider == "fal"
    assert still.model == "openai/gpt-image-2"
    assert still.params["reference_model"] == "openai/gpt-image-2/edit"


def test_plan_generation_skips_existing_outputs(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    (tmp_path / "assets" / "stills" / "scene-01.png").write_bytes(b"image")

    plan = plan_generation(tmp_path)

    still = plan.jobs_for(AssetType.STILL)[0]
    assert still.status == JobStatus.SKIPPED
    assert still.reason == "output already exists"


def test_estimate_plan_cost_counts_only_pending_jobs(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    (tmp_path / "assets" / "voiceover" / "scene-01.mp3").write_bytes(b"audio")

    estimate = estimate_plan_cost(plan_generation(tmp_path))

    assert estimate.total_usd == 0.55


def test_estimate_plan_cost_uses_provider_model_units(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    manifest_path = tmp_path / "manifest.yaml"
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    data["generation"]["defaults"]["stills"]["model"] = "openai/gpt-image-2"
    data["generation"]["defaults"]["motion"]["model"] = (
        "fal-ai/kling-video/v2.1/master/image-to-video"
    )
    manifest_path.write_text(yaml.safe_dump(data), encoding="utf-8")

    estimate = estimate_plan_cost(plan_generation(tmp_path))

    lines = {(line.asset_type, line.provider): line for line in estimate.lines}
    assert lines[(AssetType.STILL, "fal")].unit_label == "megapixel"
    assert lines[(AssetType.STILL, "fal")].total_usd == 0.003
    assert lines[(AssetType.MOTION, "fal")].unit_label == "second"
    assert round(lines[(AssetType.MOTION, "fal")].total_usd, 2) == 1.4


def test_generation_readiness_allows_motion_source_planned_by_still(
    tmp_path: Path,
    monkeypatch,
):
    _write_generated_manifest(tmp_path)
    manifest_path = tmp_path / "manifest.yaml"
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    data["generation"]["defaults"]["motion"]["model"] = (
        "fal-ai/kling-video/v2.1/master/image-to-video"
    )
    data["scenes"][0]["visual"]["generation"]["prompt"] = "slow cinematic push"
    manifest_path.write_text(yaml.safe_dump(data), encoding="utf-8")
    monkeypatch.setenv("FAL_KEY", "test-key")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")

    report = check_generation_readiness(
        tmp_path,
        settings=Settings(),
        providers=fake_provider_registry(),
        provider_override="fake",
    )

    assert report.ok
    assert report.asset_counts == {"motion": 1, "still": 1, "voiceover": 1}
    assert report.status_counts == {"pending": 3}


def test_generation_readiness_reports_missing_video_source_image(tmp_path: Path):
    (tmp_path / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "Missing Video Source",
                "slug": "missing-video-source",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "generation": {
                    "defaults": {
                        "video": {"provider": "fake"},
                    }
                },
                "scenes": [
                    {
                        "id": "scene-01",
                        "visuals": [
                            {
                                "type": "generated_video",
                                "source": "assets/stills/missing-keyframe.png",
                                "output": "assets/video/scene-01.mp4",
                                "generation": {
                                    "prompt": "Slow handheld movement.",
                                },
                            }
                        ],
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    report = check_generation_readiness(
        tmp_path,
        settings=Settings(),
        providers=fake_provider_registry(),
        provider_override="fake",
    )

    assert not report.ok
    assert any(
        issue.asset_type == AssetType.VIDEO
        and "video source image is missing" in issue.message
        for issue in report.errors
    )


def test_generation_readiness_allows_depthflow_motion_without_prompt(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    manifest_path = tmp_path / "manifest.yaml"
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    data["generation"]["defaults"]["motion"] = {
        "provider": "depthflow",
        "model": "cinematic-parallax",
        "resolution": "720p",
    }
    data["scenes"][0]["visual"]["generation"] = {}
    manifest_path.write_text(yaml.safe_dump(data), encoding="utf-8")
    (tmp_path / "assets" / "stills" / "scene-01.png").write_bytes(b"still")
    (tmp_path / "assets" / "voiceover" / "scene-01.mp3").write_bytes(b"voice")

    providers = ProviderRegistry()
    providers.register_video("depthflow", object())

    report = check_generation_readiness(
        tmp_path,
        settings=Settings(),
        providers=providers,
    )

    assert report.ok


def test_generation_readiness_reports_missing_api_key(tmp_path: Path, monkeypatch):
    _write_generated_manifest(tmp_path)
    monkeypatch.delenv("FAL_KEY", raising=False)
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)

    report = check_generation_readiness(tmp_path, settings=Settings())

    assert not report.ok
    assert any("FAL_KEY" in issue.message for issue in report.errors)
    assert any("ELEVENLABS_API_KEY" in issue.message for issue in report.errors)


def test_generation_readiness_blocks_unapproved_character_locked_still(
    tmp_path: Path,
):
    _write_generated_manifest(tmp_path)
    manifest_path = tmp_path / "manifest.yaml"
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    data["scenes"][0]["characters"] = ["shiphrah"]
    data["scenes"][0]["still"]["characters"] = ["shiphrah"]
    manifest_path.write_text(yaml.safe_dump(data), encoding="utf-8")
    (tmp_path / "inputs" / "references").mkdir(parents=True)
    (tmp_path / "inputs" / "references" / "characters.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "characters": [
                    {"id": "shiphrah", "lock_strength": "high", "approved": False}
                ],
            }
        ),
        encoding="utf-8",
    )

    report = check_generation_readiness(
        tmp_path,
        settings=Settings(),
        providers=fake_provider_registry(),
        provider_override="fake",
    )

    assert not report.ok
    assert any(
        issue.asset_type == AssetType.STILL
        and "character references must be approved" in issue.message
        for issue in report.errors
    )


def test_generation_summary_includes_character_lock_metadata(tmp_path: Path):
    job = GenerationJob(
        scene_id="scene-01",
        asset_type=AssetType.STILL,
        output_path=tmp_path / "assets" / "stills" / "scene-01.png",
        provider="fake",
        model="fake",
        prompt="reference-locked still",
        status=JobStatus.PENDING,
        params={
            "characters": ["shiphrah"],
            "character_lock_strength": "high",
            "character_reference_images": ["assets/references/characters/shiphrah/approved.png"],
            "character_references_approved": True,
        },
    )
    payload = _summary_payload(
        GenerationPipelineResult(
            stages=[
                GenerationStageResult(
                    name="stills",
                    run=GenerationRunResult(
                        results=[
                            GenerationJobResult(
                                job=job,
                                status=JobStatus.CACHED,
                            )
                        ]
                    ),
                )
            ]
        ),
        run_id="generation-test",
    )

    lock = payload["jobs"][0]["character_lock"]
    assert lock == {
        "characters": ["shiphrah"],
        "lock_strength": "high",
        "reference_image_count": 1,
        "approved": True,
    }


def test_generation_summary_includes_template_adaptation_metadata(tmp_path: Path):
    job = GenerationJob(
        scene_id="scene-01",
        asset_type=AssetType.STILL,
        output_path=tmp_path / "assets" / "stills" / "scene-01.png",
        provider="fake",
        model="fake",
        prompt="scene still",
        status=JobStatus.PENDING,
        params={
            "template_direction": {
                "template": {"id": "cinematic-doc"},
                "render_mode": "hybrid",
                "visual_style_brief": {
                    "script_intent": "A tense royal court introduces Pharaoh's command.",
                    "must_preserve": ["royal court", "tense atmosphere"],
                    "template_slots": ["hero-image"],
                    "visual_requirements": {
                        "safe_areas": {"hero-image": {"left": 0.4, "right": 1.0}},
                        "palette": ["charcoal", "muted gold"],
                        "negative_space": "left 40 percent for title",
                    },
                },
            }
        },
    )

    payload = _summary_payload(
        GenerationPipelineResult(
            stages=[
                GenerationStageResult(
                    name="stills",
                    run=GenerationRunResult(
                        results=[GenerationJobResult(job=job, status=JobStatus.CACHED)]
                    ),
                )
            ]
        ),
        run_id="generation-test",
    )

    adaptation = payload["jobs"][0]["template_adaptation"]
    assert adaptation["template_id"] == "cinematic-doc"
    assert adaptation["slot"] == "hero-image"
    assert adaptation["script_intent"].startswith("A tense royal court")
    assert adaptation["safe_areas"]["hero-image"]["left"] == 0.4


def test_fal_image_arguments_use_template_adapted_still_prompt(tmp_path: Path):
    job = GenerationJob(
        scene_id="scene-01",
        asset_type=AssetType.STILL,
        output_path=tmp_path / "assets" / "stills" / "scene-01.png",
        provider="fal",
        prompt="A royal court.",
        params={
            "template_direction": {
                "template": {"id": "cinematic-doc"},
                "visual_style_brief": {
                    "prompt_guidance": "leave left 40 percent empty for title typography",
                },
            },
            "template_adaptation": {
                "safe_areas": {"hero-image": {"left": 0.4, "right": 1.0}},
                "palette": ["charcoal", "muted gold"],
                "negative_space": "left 40 percent for title",
                "avoid_rules": ["do not add unsupported characters"],
            },
        },
    )

    args = _image_arguments(job, default_size="landscape_16_9")

    assert "A royal court" in args["prompt"]
    assert "left 40 percent" in args["prompt"]
    assert "Safe-area constraints" in args["prompt"]
    assert "muted gold" in args["prompt"]


def test_generation_readiness_skips_existing_output_api_key_check(
    tmp_path: Path,
    monkeypatch,
):
    _write_generated_manifest(tmp_path)
    (tmp_path / "assets" / "stills" / "scene-01.png").write_bytes(b"image")
    monkeypatch.delenv("FAL_KEY", raising=False)

    report = check_generation_readiness(tmp_path, settings=Settings())

    assert not any(
        issue.asset_type == AssetType.STILL and "FAL_KEY" in issue.message
        for issue in report.errors
    )


def test_estimate_plan_cost_uses_elevenlabs_music_minutes(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    manifest_path = tmp_path / "manifest.yaml"
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    data["generation"]["defaults"]["music"] = {
        "provider": "elevenlabs_music",
        "model": "music_v1",
    }
    data["audio"] = {
        "music": [
            {
                "path": "assets/music/main-bed.mp3",
                "role": "bed",
                "duration_sec": 30,
                "generation": {"prompt": "Warm instrumental bed"},
            }
        ]
    }
    manifest_path.write_text(yaml.safe_dump(data), encoding="utf-8")

    estimate = estimate_plan_cost(plan_generation(tmp_path))

    music = [
        line
        for line in estimate.lines
        if line.asset_type == AssetType.MUSIC and line.provider == "elevenlabs_music"
    ][0]
    assert music.unit_label == "minute"
    assert music.quantity == 0.5
    assert music.total_usd == 0.15


def test_estimate_plan_cost_uses_elevenlabs_sfx_generation_before_timing_resolution(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    manifest_path = tmp_path / "manifest.yaml"
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    data["generation"]["defaults"]["sfx"] = {
        "provider": "elevenlabs_sfx",
        "model": "eleven_text_to_sound_v2",
    }
    data["audio"] = {
        "sound_effects": [
            {
                "path": "assets/sfx/impact.mp3",
                "duration_sec": 5,
                "start_clip_id": "scene-01_clip_01",
                "mix": {"role": "hit", "base_gain_db": -8},
                "generation": {"prompt": "impact"},
            }
        ]
    }
    manifest_path.write_text(yaml.safe_dump(data), encoding="utf-8")

    estimate = estimate_plan_cost(plan_generation(tmp_path))

    sfx = [
        line
        for line in estimate.lines
        if line.asset_type == AssetType.SFX and line.provider == "elevenlabs_sfx"
    ][0]
    assert sfx.unit_label == "generation"
    assert sfx.quantity is None
    assert sfx.total_usd == 0.018


def test_generation_input_hash_changes_when_source_changes(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    source = tmp_path / "assets" / "stills" / "scene-01.png"
    source.write_bytes(b"first")
    motion = plan_generation(tmp_path).jobs_for(AssetType.MOTION)[0]

    first_hash = generation_input_hash(motion, video_dir=tmp_path)
    source.write_bytes(b"second")
    second_hash = generation_input_hash(motion, video_dir=tmp_path)

    assert first_hash != second_hash


def test_run_generation_plan_dry_run_does_not_write_cache(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    plan = plan_generation(tmp_path)

    result = run_generation_plan(plan, dry_run=True)

    assert result.ok
    assert all(item.status == JobStatus.PENDING for item in result.results)
    assert not (tmp_path / "cache" / "generation").exists()


def test_run_generation_plan_writes_request_and_result_metadata(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    plan = plan_generation(tmp_path)

    result = run_generation_plan(plan)

    assert result.ok
    for job_result in result.results:
        assert request_path(tmp_path, job_result.job).exists()
        cached = load_cached_result(result_path(tmp_path, job_result.job))
        assert cached is not None
        assert cached.input_hash == job_result.input_hash
        assert cached.status == JobStatus.PENDING.value


def test_run_generation_plan_skips_existing_outputs_without_force(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    output = tmp_path / "assets" / "motion" / "scene-01.mp4"
    output.write_bytes(b"video")
    plan = plan_generation(tmp_path)

    result = run_generation_plan(plan)

    motion = [
        item for item in result.results if item.job.asset_type == AssetType.MOTION
    ][0]
    assert motion.status == JobStatus.SKIPPED


def test_run_generation_plan_force_marks_existing_output_pending(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    output = tmp_path / "assets" / "motion" / "scene-01.mp4"
    output.write_bytes(b"video")
    plan = plan_generation(tmp_path, include_existing=False)

    result = run_generation_plan(plan, force=True)

    motion = [
        item for item in result.results if item.job.asset_type == AssetType.MOTION
    ][0]
    assert motion.status == JobStatus.PENDING


def test_run_generation_plan_executes_fake_provider(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    (tmp_path / "assets" / "stills" / "scene-01.png").write_bytes(b"source")
    plan = plan_generation(tmp_path, include_existing=False)

    result = run_generation_plan(
        plan,
        force=True,
        providers=fake_provider_registry(),
        provider_override="fake",
    )

    assert result.ok
    assert all(item.status == JobStatus.SUCCEEDED for item in result.results)
    for job in plan.jobs:
        assert job.output_path.exists()
        cached = load_cached_result(result_path(tmp_path, job))
        assert cached is not None
        assert cached.status == JobStatus.SUCCEEDED.value
        assert cached.provider_job_id is not None


def test_run_generation_plan_raises_provider_failure(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    manifest_path = tmp_path / "manifest.yaml"
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    del data["scenes"][0]["still"]
    manifest_path.write_text(yaml.safe_dump(data), encoding="utf-8")
    plan = plan_generation(tmp_path, include_existing=False)

    with pytest.raises(GenerationExecutionError, match="source image not found"):
        run_generation_plan(
            plan,
            providers=fake_provider_registry(),
            provider_override="fake",
        )

    motion = plan.jobs_for(AssetType.MOTION)[0]
    cached = load_cached_result(result_path(tmp_path, motion))
    assert cached is not None
    assert cached.status == JobStatus.FAILED.value
    assert cached.error and "source image not found" in cached.error


def test_run_generation_plan_retries_retryable_provider_failure(tmp_path: Path):
    plan = _single_still_plan(tmp_path, provider="flaky")

    provider = _FlakyImageProvider(failures_before_success=1)
    registry = ProviderRegistry()
    registry.register_image("flaky", provider)

    result = run_generation_plan(
        plan,
        providers=registry,
        retry_policy=RetryPolicy(max_attempts=2, initial_delay_sec=0),
    )

    assert result.ok
    assert result.results[0].status == JobStatus.SUCCEEDED
    assert result.results[0].attempts == 2
    cached = load_cached_result(result_path(tmp_path, result.results[0].job))
    assert cached is not None
    assert cached.attempts == 2


def test_run_generation_plan_raises_after_retry_limit(tmp_path: Path):
    plan = _single_still_plan(tmp_path, provider="flaky")

    provider = _FlakyImageProvider(failures_before_success=5)
    registry = ProviderRegistry()
    registry.register_image("flaky", provider)

    with pytest.raises(GenerationExecutionError, match="temporary provider failure"):
        run_generation_plan(
            plan,
            providers=registry,
            retry_policy=RetryPolicy(max_attempts=3, initial_delay_sec=0),
        )

    cached = load_cached_result(result_path(tmp_path, plan.jobs[0]))
    assert cached is not None
    assert cached.status == JobStatus.FAILED.value
    assert cached.attempts == 3
    assert provider.calls == 3


class _FlakyImageProvider:
    def __init__(self, *, failures_before_success: int) -> None:
        self.failures_before_success = failures_before_success
        self.calls = 0

    def generate_image(self, job, *, progress_callback=None) -> ProviderResult:
        del progress_callback
        self.calls += 1
        if self.calls <= self.failures_before_success:
            raise RetryableProviderError("temporary provider failure")
        job.output_path.write_bytes(b"image")
        return ProviderResult(output_path=str(job.output_path), provider_job_id="retry-ok")


def _single_still_plan(video_dir: Path, *, provider: str) -> GenerationPlan:
    output = video_dir / "assets" / "stills" / "s1.png"
    output.parent.mkdir(parents=True)
    return GenerationPlan(
        video_dir=video_dir,
        jobs=[
            GenerationJob(
                scene_id="s1",
                asset_type=AssetType.STILL,
                output_path=output,
                provider=provider,
                prompt="Product still",
            )
        ],
    )
