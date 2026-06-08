from pathlib import Path

import json
import yaml
from obify.planning import (
    build_planning_context,
    build_production_plan,
    write_plan_json,
)


def _write_project(video: Path) -> None:
    channel = video.parents[1]
    channel.mkdir(parents=True, exist_ok=True)
    (channel / "channel.yaml").write_text(
        yaml.safe_dump(
            {
                "name": "The Footnoted",
                "defaults": {
                    "generation": {
                        "defaults": {
                            "voiceover": {
                                "provider": "elevenlabs",
                                "model": "eleven_multilingual_v2",
                            },
                            "stills": {"provider": "fal", "model": "openai/gpt-image-2"},
                            "motion": {
                                "provider": "fal",
                                "model": "fal-ai/kling-video/v2.1/master/image-to-video",
                            },
                            "music": {"provider": "elevenlabs_music", "model": "music_v1"},
                            "sfx": {
                                "provider": "elevenlabs_sfx",
                                "model": "eleven_text_to_sound_v2",
                            },
                        },
                    },
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    video.mkdir(parents=True, exist_ok=True)
    (video / "obify.yaml").write_text(
        yaml.safe_dump({"title": "Episode 01", "slug": "episode-01"}, sort_keys=False),
        encoding="utf-8",
    )
    (video / "script.md").write_text(
        """---
title: Shiphrah and Puah
music_arcs:
  - id: opening-bed
    prompt: Sparse, tense strings.
    start_scene_id: scene_01
    end_scene_id: scene_01
    purpose: Carry tension across the opening beat.
---

## Scene 01: Cold Open
duration: 25s

Voiceover:
The king thought fear would be enough.

Voiceover Direction:
tone: serious, intimate
pause after: The king thought fear would be enough. 0.8s

Visual:
A dark royal court, torchlight, tense atmosphere.

Motion:
Slow push toward the empty throne.

Music:
Sparse, tense strings.

SFX:
Low room tone, distant footsteps.
""",
        encoding="utf-8",
    )


def test_build_production_plan_from_script_and_project_config(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)

    plan = build_production_plan(video)

    assert plan.version == 1
    assert plan.title == "Episode 01"
    assert plan.slug == "episode-01"
    assert plan.source_script == "script.md"
    assert len(plan.scenes) == 1
    scene = plan.scenes[0]
    assert scene.id == "scene_01"
    assert scene.voiceover.output == "assets/voiceover/scene_01.mp3"
    assert "tone: serious" in scene.voiceover.voiceover_direction
    assert scene.voiceover.provider == "elevenlabs"
    assert scene.voiceover.model == "eleven_multilingual_v2"
    assert scene.still.output == "assets/stills/scene_01.png"
    assert scene.still.provider == "fal"
    assert scene.motion.output == "assets/motion/scene_01.mp4"
    assert scene.motion.source == "assets/stills/scene_01.png"
    assert scene.motion.model == "fal-ai/kling-video/v2.1/master/image-to-video"
    assert scene.music.output == "assets/music/scene_01.mp3"
    assert scene.sfx.output == "assets/sfx/scene_01.mp3"
    assert plan.music_arcs[0].output == "assets/music/opening-bed.mp3"
    assert plan.music_arcs[0].provider == "elevenlabs_music"
    assert plan.metadata["planner_mode"] == "script"


def test_build_planning_context_supports_script_planning(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    context = build_planning_context(video)

    assert context.script.title == "Shiphrah and Puah"


def test_write_plan_json_drops_none_values(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    plan = build_production_plan(video)
    path = video / "cache" / "planning" / "plan.json"

    write_plan_json(plan, path)

    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["title"] == "Episode 01"
    assert data["scenes"][0]["voiceover"]["output"] == "assets/voiceover/scene_01.mp3"
    assert "source" not in data["scenes"][0]["voiceover"]


def test_build_production_plan_accepts_relative_video_path(monkeypatch, tmp_path: Path):
    root = tmp_path / "workspace"
    video = root / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    monkeypatch.chdir(root)

    plan = build_production_plan(
        Path("channels") / "the-footnoted" / "videos" / "episode-01",
    )

    assert plan.source_script == "script.md"


def test_build_production_plan_supports_visual_clips(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """---
title: Visual Clip Episode
---

## Scene 01: Sequence
duration: 7s

Voiceover:
The courtyard held its breath.

Visual Clips:
  - type: still
    prompt: Wide establishing still of the empty courtyard.
    duration: 4s
    shot_type: establishing
    camera:
      move: locked
      intensity: subtle
      anchor: horizon
    grade:
      temperature: warm
      contrast: soft
      saturation: rich
      vignette: subtle
      grain: fine
    edit:
      emphasis: high
      hold_after_sec: 0.4
      silence_after_sec: 0.1
      cut_style: delayed
  - type: still
    prompt: Close still of waiting hands in torchlight.
    duration: 3s
""",
        encoding="utf-8",
    )

    plan = build_production_plan(video)

    scene = plan.scenes[0]
    assert len(scene.visual_clips) == 2
    assert scene.still is None
    assert scene.visual_clips[0].asset.output == "assets/stills/scene_01_clip_01.png"
    assert scene.visual_clips[0].shot_type == "establishing"
    assert scene.visual_clips[0].camera == {
        "move": "locked",
        "intensity": "subtle",
        "anchor": "horizon",
    }
    assert scene.visual_clips[0].grade["temperature"] == "warm"
    assert scene.visual_clips[0].edit["cut_style"] == "delayed"
    assert scene.visual_clips[1].duration == "3s"


def test_build_production_plan_adds_directorial_quality_defaults(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """---
title: Directorial Episode
---

## Scene 01: Threat
duration: 8s

Voiceover:
The king thought fear would be enough.

Visual Clips:
  - type: still
    prompt: Wide establishing still of the dark royal court.
    duration: 4s
  - type: still
    prompt: Close still of waiting hands in torchlight.
    duration: 4s

## Scene 02: Dawn
duration: 8s

Voiceover:
At dawn, hope returned quietly.

Visual Clips:
  - type: still
    prompt: Warm dawn light crossing the doorway.
    duration: 8s
""",
        encoding="utf-8",
    )

    plan = build_production_plan(video)

    first_scene = plan.scenes[0]
    assert plan.metadata["directorial_quality_pass"] == "phase_2_timeline_intent"
    assert first_scene.visual_clips[0].shot_type == "establishing"
    assert first_scene.visual_clips[0].camera == {
        "move": "slow_push",
        "intensity": "subtle",
        "anchor": "horizon",
    }
    assert first_scene.visual_clips[0].grade["temperature"] == "cool"
    assert first_scene.visual_clips[1].shot_type == "detail"
    assert first_scene.visual_clips[1].ken_burns == "subtle_pan_right"
    assert plan.scenes[1].transition_in == "fade"
    assert plan.scenes[1].visual_clips[0].grade["temperature"] == "warm"
    assert plan.ambience_cues[0].start_scene_id == "scene_01"
    assert plan.ambience_cues[0].output == "assets/sfx/scene_01_ambience.mp3"
    assert plan.ambience_cues[1].starts_before_scene_sec == 0.6


def test_build_production_plan_preserves_script_authored_ambience_cues(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """---
title: Agentic Ambience Episode
ambience_cues:
  - id: gate-bed
    prompt: Dry city-gate air under the whole choice.
    start_scene_id: scene_01
    end_scene_id: scene_02
    starts_before_scene_sec: 0.4
    ends_after_scene_sec: 0.9
    mix:
      role: ambience
      base_gain_db: -19
      duck_under_voiceover: true
      ducked_gain_db: -29
---

## Scene 01: Gate
duration: 5s

Voiceover:
She waited at the gate.

Visual:
A quiet city gate.

## Scene 02: Door
duration: 5s

Voiceover:
The door opened.

Visual:
A doorway in warm light.
""",
        encoding="utf-8",
    )

    plan = build_production_plan(video)

    assert len(plan.ambience_cues) == 1
    assert plan.ambience_cues[0].id == "gate-bed"
    assert plan.ambience_cues[0].output == "assets/sfx/gate-bed.mp3"
    assert plan.ambience_cues[0].start_scene_id == "scene_01"
    assert plan.ambience_cues[0].end_scene_id == "scene_02"
    assert plan.ambience_cues[0].starts_before_scene_sec == 0.4
    assert plan.ambience_cues[0].mix.ducked_gain_db == -29


def test_build_production_plan_adds_richer_transition_defaults(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """---
title: Transition Episode
---

## Scene 01: Room
duration: 5s

Voiceover:
She waited in the room.

Visual:
A quiet room before the journey.

## Scene 02: Road
duration: 5s

Voiceover:
Meanwhile, across the road, the village came into view.

Visual:
A wide road leading toward the village.

## Scene 03: Door
duration: 5s

Voiceover:
The door opened, and the truth was revealed.

Visual:
A doorway opening into warm light.
""",
        encoding="utf-8",
    )

    plan = build_production_plan(video)

    assert plan.scenes[1].transition_in == "slide_right"
    assert plan.scenes[2].transition_in == "wipe_left"


def test_build_production_plan_adds_timeline_edit_intent(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """---
title: Timeline Intent Episode
---

## Scene 01: Memory
duration: 8s

Voiceover:
In quiet memory, the door opened and the truth was revealed.

Visual Clips:
  - type: still
    prompt: Quiet room before dawn.
    duration: 4s
  - type: still
    prompt: Door opening into warm light.
    duration: 4s

## Scene 02: Final
duration: 5s

Voiceover:
The final silence stayed.

Visual Clips:
  - type: still
    prompt: Wide final image in stillness.
    duration: 5s
""",
        encoding="utf-8",
    )

    plan = build_production_plan(video)

    first = plan.scenes[0].visual_clips[0]
    second = plan.scenes[0].visual_clips[1]
    final = plan.scenes[1].visual_clips[0]
    assert first.edit["cut_style"] == "audio_first"
    assert second.edit["cut_style"] == "picture_first"
    assert final.shot_type == "final_hold"
    assert final.edit["hold_after_sec"] == 0.8
    assert final.edit["silence_after_sec"] == 0.25


def test_build_production_plan_preserves_visual_grammar(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """---
title: Visual Grammar Episode
---

## Scene 01: Still Grammar
duration: 7s

Voiceover:
The courtyard held its breath.

Visual:
A wide still of the empty courtyard.

Ken Burns:
subtle_zoom_in

Fit:
contain

Transition In:
fade

## Scene 02: Clip Grammar
duration: 7s

Voiceover:
The doorway waited. Then it opened.

Visual Clips:
  - type: still
    prompt: Wide establishing still of the closed doorway.
    duration: 4s
    ken_burns: pan_right
    fit: cover
  - type: still
    prompt: Close still of the open doorway.
    duration: 3s
    ken_burns: hold
    fit: contain

Transition In:
dissolve
""",
        encoding="utf-8",
    )

    plan = build_production_plan(video)

    assert plan.scenes[0].visual_ken_burns == "subtle_zoom_in"
    assert plan.scenes[0].visual_fit == "contain"
    assert plan.scenes[0].transition_in == "fade"
    assert plan.scenes[1].transition_in == "dissolve"
    assert plan.scenes[1].visual_clips[0].ken_burns == "pan_right"
    assert plan.scenes[1].visual_clips[0].fit == "cover"


def test_build_production_plan_preserves_voice_timing_metadata(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """---
title: Voice Timing Episode
---

## Scene 01: Timed
duration: 7s

Voiceover:
The doorway waited. Then it opened.

Visual Clips:
  - type: still
    prompt: Wide establishing still of the closed doorway.
    anchor: The doorway waited
  - type: still
    prompt: Close still of the open doorway.
    anchor: Then it opened
""",
        encoding="utf-8",
    )

    plan = build_production_plan(video)

    scene = plan.scenes[0]
    assert scene.visual_clips[1].anchor == "Then it opened"


def test_build_production_plan_supports_motion_visual_clip(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """---
title: Motion Clip Episode
---

## Scene 01: Lift
duration: 5s

Voiceover:
The light opened over the room.

Visual Clips:
  - type: motion
    prompt: Sunlit room seen from the doorway, cinematic still source.
    motion: Slow push toward the opening window light.
    duration: 5s
    anchor: The light opened
""",
        encoding="utf-8",
    )

    plan = build_production_plan(video)

    clip = plan.scenes[0].visual_clips[0]
    assert plan.scenes[0].still is None
    assert clip.type == "motion"
    assert clip.source_asset is not None
    assert clip.source_asset.output == "assets/stills/scene_01_clip_01.png"
    assert clip.asset.output == "assets/motion/scene_01_clip_01.mp4"
    assert clip.anchor == "The light opened"


def test_build_production_plan_supports_source_video_visual_clip(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """---
title: Source Video Clip Episode
---

## Scene 01: Interview
duration: 5s

Voiceover:
The witness described the room.

Visual Clips:
  - type: video
    prompt: Interview footage of the witness.
    source_path: assets/video/interview.mp4
    fit: trim
    duration: 5s
""",
        encoding="utf-8",
    )

    plan = build_production_plan(video)

    clip = plan.scenes[0].visual_clips[0]
    assert clip.type == "video"
    assert clip.source_path == "assets/video/interview.mp4"
    assert clip.asset.kind == "video"
    assert clip.asset.output == "assets/video/interview.mp4"
    assert clip.source_asset is None


def test_build_production_plan_supports_generated_video_visual_clip(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """---
title: Generated Video Clip Episode
---

## Scene 01: Market
duration: 5s

Voiceover:
The market opened before dawn.

Visual Clips:
  - type: video
    prompt: Cinematic dawn market street.
    motion: Slow handheld movement through the street.
    fit: trim
    duration: 5s
    ideal_media_type: video
    selection_reason: This beat needs real environmental movement.
    fallback_media_type: motion
    cost_priority: high
""",
        encoding="utf-8",
    )

    plan = build_production_plan(video)

    clip = plan.scenes[0].visual_clips[0]
    assert clip.type == "video"
    assert clip.source_path is None
    assert clip.asset.kind == "video"
    assert clip.asset.output == "assets/video/scene_01_clip_01.mp4"
    assert clip.asset.source == "assets/stills/scene_01_clip_01.png"
    assert clip.asset.prompt == "Slow handheld movement through the street."
    assert clip.source_asset is not None
    assert clip.source_asset.output == "assets/stills/scene_01_clip_01.png"
    assert clip.source_asset.prompt == "Cinematic dawn market street."
    assert clip.ideal_media_type == "video"
    assert clip.selection_reason == "This beat needs real environmental movement."
    assert clip.fallback_media_type == "motion"
    assert clip.cost_priority == "high"
