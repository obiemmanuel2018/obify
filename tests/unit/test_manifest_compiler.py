from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from obify.core.settings import AudioMixFloorSettings, AudioMixLoudnessFloorSettings
from obify.core.manifest import ManifestModel, load_manifest
from obify.planning import (
    ManifestCompileError,
    PlannedAsset,
    ProductionPlan,
    ScenePlan,
    build_production_plan,
    load_plan_json,
    manifest_dict_from_plan,
    parse_duration_hint,
    write_manifest_from_plan,
    write_plan_json,
)


def _write_project(video: Path, *, content_mode: str = "documentary") -> None:
    channel = video.parents[1]
    channel.mkdir(parents=True, exist_ok=True)
    (channel / "channel.yaml").write_text(
        yaml.safe_dump(
            {
                "name": "The Footnoted",
                "content_mode": content_mode,
                "defaults": {
                    "output": {
                        "resolution": "1920x1080",
                        "framerate": 30,
                        "format": "mp4",
                        "codec": "h264",
                        "style": "documentary",
                    },
                    "generation": {
                        "defaults": {
                            "voiceover": {
                                "provider": "elevenlabs",
                                "model": "eleven_v3",
                            },
                            "stills": {"provider": "fal", "model": "openai/gpt-image-2"},
                            "motion": {
                                "provider": "fal",
                                "model": "fal-ai/kling-video/v2.1/master/image-to-video",
                            },
                            "video": {
                                "provider": "fal",
                                "model": "bytedance/seedance-2.0/text-to-video",
                                "resolution": "720p",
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
    purpose: Carry the opening tension.
---

## Scene 01: Cold Open
duration: 25s
characters: shiphrah, puah

Voiceover:
The king thought fear would be enough.

Voiceover TTS:
[serious] The king thought fear would be enough. [short pause]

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


def test_parse_duration_hint():
    assert parse_duration_hint("25s") == 25
    assert parse_duration_hint("1:05") == 65
    assert parse_duration_hint("01:05") == 65
    assert parse_duration_hint("1:02:03") == 3723
    assert parse_duration_hint("1m 30s") == 90
    assert parse_duration_hint("2 minutes") == 120
    assert parse_duration_hint("4.5") == 4.5
    assert parse_duration_hint(None) is None


def test_manifest_dict_from_plan_cleans_renderer_title_card_prefixes():
    plan = ProductionPlan(
        version=1,
        title="Episode",
        slug="episode",
        source_script="script.md",
        defaults={},
        scenes=(
            ScenePlan(
                id="scene_01",
                title="The Headline: Control Follows the Company",
                duration="10s",
                voiceover=PlannedAsset(
                    kind="voiceover",
                    output="assets/voiceover/scene_01.mp3",
                    text="Narration.",
                ),
                still=PlannedAsset(
                    kind="still",
                    output="assets/stills/scene_01.png",
                    prompt="A newsroom visual.",
                ),
            ),
        ),
    )

    data = manifest_dict_from_plan(plan)

    assert data["scenes"][0]["title_card"] == "Control Follows the Company"


def test_manifest_dict_from_plan_preserves_presentation_hints():
    plan = ProductionPlan(
        version=1,
        title="Episode",
        slug="episode",
        source_script="script.md",
        defaults={},
        scenes=(
            ScenePlan(
                id="scene_01",
                title="Rates Reprice the Market",
                duration="10s",
                voiceover=PlannedAsset(
                    kind="voiceover",
                    output="assets/voiceover/scene_01.mp3",
                    text="Bond yields moved after policy guidance.",
                ),
                still=PlannedAsset(
                    kind="still",
                    output="assets/stills/scene_01.png",
                    prompt="A realistic trading desk without readable text.",
                ),
                metadata={
                    "presentation": {
                        "profile": "macro",
                        "supporting_line": "Bond yields move",
                        "highlight": "2.1% inflation path",
                        "highlight_kind": "number",
                    }
                },
            ),
        ),
    )

    data = manifest_dict_from_plan(plan)
    manifest = ManifestModel.model_validate(data)

    presentation = data["scenes"][0]["presentation"]
    assert presentation["profile"] == "macro"
    assert presentation["supporting_line"] == "Bond yields move"
    assert presentation["highlight"] == "2.1% inflation path"
    assert manifest.scenes[0].presentation is not None
    assert manifest.scenes[0].presentation.profile == "finance"


def test_manifest_dict_from_plan_compiles_generated_assets(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    plan = build_production_plan(video, planner="deterministic")

    data = manifest_dict_from_plan(plan)

    assert data["title"] == "Episode 01"
    assert data["output"]["style"] == "documentary"
    scene = data["scenes"][0]
    assert scene["characters"] == ["shiphrah", "puah"]
    assert scene["voiceover"]["type"] == "generated"
    assert scene["voiceover"]["generation"]["provider"] == "elevenlabs"
    assert scene["voiceover"]["generation"]["tts_text"] == "[serious] The king thought fear would be enough. [short pause]"
    assert "tone: serious" in scene["voiceover"]["generation"]["voiceover_direction"]
    assert scene["still"]["generation"]["provider"] == "fal"
    assert scene["still"]["characters"] == ["shiphrah", "puah"]
    assert scene["visual"]["type"] == "generated_motion"
    assert scene["visual"]["generation"]["model"] == "fal-ai/kling-video/v2.1/master/image-to-video"
    assert scene["visual"]["duration"] == 25
    assert data["audio"]["music"][0]["generation"]["provider"] == "elevenlabs_music"
    assert data["audio"]["music"][0]["start_scene_id"] == "scene_01"
    assert "end_scene_id" not in data["audio"]["music"][0]
    assert "start_sec" not in data["audio"]["music"][0]
    assert "duration_sec" not in data["audio"]["music"][0]
    assert data["audio"]["music"][0]["loop"] is True
    assert data["audio"]["music"][0]["mix"]["base_gain_db"] == -8.0
    assert data["audio"]["music"][0]["mix"]["ducked_gain_db"] == -22.0
    assert data["audio"]["music"][1]["path"] == "assets/music/scene_01.mp3"
    assert data["audio"]["music"][1]["role"] == "bed"
    assert data["audio"]["sound_effects"][0]["generation"]["provider"] == "elevenlabs_sfx"
    assert data["audio"]["sound_effects"][0]["start_clip_id"] == "scene_01_clip_01"
    assert data["audio"]["sound_effects"][0]["mix"]["base_gain_db"] == -12.0
    assert data["audio"]["sound_effects"][0]["mix"]["ducked_gain_db"] == -26.0
    assert "scene_id" not in data["audio"]["sound_effects"][0]
    assert data["audio"]["ambience"][0]["path"] == "assets/sfx/scene_01_ambience.mp3"
    assert data["audio"]["ambience"][0]["start_scene_id"] == "scene_01"
    assert data["audio"]["ambience"][0]["ends_after_scene_sec"] == 0.8
    assert data["audio"]["ambience"][0]["generation"]["provider"] == "elevenlabs_sfx"


def test_manifest_dict_from_plan_resolves_music_arc_scene_id_separator(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """---
title: Arc Scene References
music_arcs:
  - id: underscore-arc
    prompt: Low sustained strings.
    start_scene_id: scene_01
    end_scene_id: scene_02
    purpose: Carry both scenes.
---

## Scene 01: First
duration: 1:05

Voiceover:
First narration.

Visual:
First visual.

## Scene 02: Second
duration: 0:55

Voiceover:
Second narration.

Visual:
Second visual.
""",
        encoding="utf-8",
    )
    plan = build_production_plan(video, planner="deterministic")

    data = manifest_dict_from_plan(plan)

    arc = data["audio"]["music"][0]
    assert arc["path"] == "assets/music/underscore-arc.mp3"
    assert arc["start_scene_id"] == "scene_01"
    assert arc["end_scene_id"] == "scene_02"
    assert "start_sec" not in arc
    assert "duration_sec" not in arc


def test_manifest_dict_from_plan_compiles_top_level_sfx_cues(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """---
title: Clip SFX
sfx_cues:
  - id: sfx-sticks
    prompt: Brittle sticks lifted from dust.
    start_clip_id: scene_01_clip_01
---

## Scene 01: Sticks
duration: 5s

Voiceover:
She gathered sticks.

Visual Clips:
  - id: scene_01_clip_01
    type: still
    prompt: Widow gathering sticks near the gate.
    duration: 5s
""",
        encoding="utf-8",
    )
    plan = build_production_plan(video, planner="deterministic")

    data = manifest_dict_from_plan(plan)

    cue = data["audio"]["sound_effects"][0]
    assert cue["path"] == "assets/sfx/sfx-sticks.mp3"
    assert cue["start_clip_id"] == "scene_01_clip_01"
    assert "end_clip_id" not in cue
    assert "scene_id" not in cue
    assert cue["generation"]["provider"] == "elevenlabs_sfx"
    assert cue["generation"]["prompt"] == "Brittle sticks lifted from dust."


def test_manifest_dict_from_plan_compiles_ambience_cues(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """---
title: Ambience Episode
---

## Scene 01: Night Room
duration: 5s

Voiceover:
The dark room held its breath.

Visual:
A dark room at night.

## Scene 02: Dawn Door
duration: 5s

Voiceover:
Dawn light warmed the doorway.

Visual:
Warm dawn at the doorway.
""",
        encoding="utf-8",
    )
    plan = build_production_plan(video, planner="deterministic")

    data = manifest_dict_from_plan(plan)

    ambience = data["audio"]["ambience"]
    assert len(ambience) == 2
    assert ambience[0]["path"] == "assets/sfx/scene_01_ambience.mp3"
    assert ambience[0]["start_scene_id"] == "scene_01"
    assert ambience[0]["ends_after_scene_sec"] == 0.8
    assert ambience[1]["start_scene_id"] == "scene_02"
    assert ambience[1]["starts_before_scene_sec"] == 0.6
    assert ambience[1]["mix"]["ducked_gain_db"] == -20.0
    assert "Warm dawn ambience" in ambience[1]["generation"]["prompt"]


def test_manifest_dict_from_plan_skips_default_ambience_for_news(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video, content_mode="news")
    (video / "script.md").write_text(
        """---
title: News Silence
music_arcs:
  - id: opening-bed
    prompt: Sparse, restrained bed.
    start_scene_id: scene_01
    end_scene_id: scene_01
    purpose: Keep the opening restrained.
sfx_cues:
  - id: click
    prompt: Short UI click.
    start_clip_id: scene_01_clip_01
---

## Scene 01: Overnight Update
duration: 5s

Voiceover:
The company moved abroad overnight.

Visual:
A clean newsroom desk.
""",
        encoding="utf-8",
    )
    plan = build_production_plan(video, planner="deterministic")

    data = manifest_dict_from_plan(plan)

    assert plan.metadata["content_mode"] == "news"
    assert plan.ambience_cues == ()
    assert "ambience" not in data["audio"]


def test_manifest_dict_from_plan_compensates_too_quiet_sound_design(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """---
title: Loudness Floor Episode
music_arcs:
  - id: low-score
    prompt: Low strings under narration.
    start_scene_id: scene_01
    end_scene_id: scene_01
    mix:
      role: score
      base_gain_db: -30
      duck_under_voiceover: true
      ducked_gain_db: -36
sfx_cues:
  - id: low-foley
    prompt: Soft sandals in dust.
    start_clip_id: scene_01_clip_01
    mix:
      role: foley
      base_gain_db: -30
      duck_under_voiceover: true
      ducked_gain_db: -36
      priority: background
ambience_cues:
  - id: low-air
    prompt: Sparse room tone.
    start_scene_id: scene_01
    mix:
      role: ambience
      base_gain_db: -30
      duck_under_voiceover: true
      ducked_gain_db: -36
---

## Scene 01: Room
duration: 5s

Voiceover:
The room held its breath.

Visual Clips:
  - id: scene_01_clip_01
    type: still
    prompt: A quiet room in shadow.
    duration: 5s
""",
        encoding="utf-8",
    )
    plan = build_production_plan(video, planner="deterministic")

    data = manifest_dict_from_plan(plan)

    assert data["audio"]["music"][0]["mix"]["base_gain_db"] == -16.0
    assert data["audio"]["music"][0]["mix"]["ducked_gain_db"] == -22.0
    assert data["audio"]["sound_effects"][0]["mix"]["base_gain_db"] == -20.0
    assert data["audio"]["sound_effects"][0]["mix"]["ducked_gain_db"] == -26.0
    assert data["audio"]["ambience"][0]["mix"]["base_gain_db"] == -14.0
    assert data["audio"]["ambience"][0]["mix"]["ducked_gain_db"] == -20.0


def test_manifest_dict_from_plan_uses_configured_mix_floors(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """---
title: Configured Floors Episode
music_arcs:
  - id: low-score
    prompt: Low strings under narration.
    start_scene_id: scene_01
    end_scene_id: scene_01
    mix:
      role: score
      base_gain_db: -30
      duck_under_voiceover: true
      ducked_gain_db: -36
---

## Scene 01: Room
duration: 5s

Voiceover:
The room held its breath.

Visual:
A quiet room in shadow.
""",
        encoding="utf-8",
    )
    plan = build_production_plan(video, planner="deterministic")
    floors = AudioMixLoudnessFloorSettings(
        music=AudioMixFloorSettings(base_gain_db=-12.0, ducked_gain_db=-18.0)
    )

    data = manifest_dict_from_plan(plan, audio_mix_floors=floors)

    assert data["audio"]["music"][0]["mix"]["base_gain_db"] == -12.0
    assert data["audio"]["music"][0]["mix"]["ducked_gain_db"] == -18.0


def test_manifest_dict_from_plan_reuses_identical_scene_audio(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """---
title: Reused Audio
---

## Scene 01: First
duration: 10s

Voiceover:
First narration.

Visual:
First visual.

Music:
Sparse, tense strings.

SFX:
Low room tone.

## Scene 02: Second
duration: 10s

Voiceover:
Second narration.

Visual:
Second visual.

Music:
Sparse, tense strings.

SFX:
Low room tone.
""",
        encoding="utf-8",
    )
    plan = build_production_plan(video, planner="deterministic")

    data = manifest_dict_from_plan(plan)

    assert [cue["path"] for cue in data["audio"]["music"]] == [
        "assets/music/scene_01.mp3",
        "assets/music/scene_01.mp3",
    ]
    assert [cue["path"] for cue in data["audio"]["sound_effects"]] == [
        "assets/sfx/scene_01.mp3",
        "assets/sfx/scene_01.mp3",
    ]
    assert data["audio"]["music"][1]["start_scene_id"] == "scene_02"
    assert data["audio"]["sound_effects"][1]["start_clip_id"] == "scene_02_clip_01"
    assert "scene_id" not in data["audio"]["sound_effects"][1]


def test_write_manifest_from_plan_writes_loadable_manifest(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    plan = build_production_plan(video, planner="deterministic")
    scene = plan.scenes[0]
    voiceover = replace(
        scene.voiceover,
        voiceover_direction="Begin spare and quiet: 'She walks home again.' — then let it breathe.",
    )
    plan = replace(plan, scenes=(replace(scene, voiceover=voiceover), *plan.scenes[1:]))
    manifest_path = video / "manifest.yaml"

    write_manifest_from_plan(plan, manifest_path)

    raw_manifest = manifest_path.read_text(encoding="utf-8")
    assert "—" in raw_manifest
    assert "\\u2014" not in raw_manifest
    data = yaml.safe_load(raw_manifest)
    for key in ("music", "sound_effects", "ambience"):
        for cue in data.get("audio", {}).get(key, []):
            assert "duration_sec" not in cue
            if "generation" in cue:
                assert "duration_sec" not in cue["generation"]
    manifest = load_manifest(manifest_path)
    assert manifest.slug == "episode-01"
    assert manifest.scenes[0].voiceover.output == "assets/voiceover/scene_01.mp3"
    assert manifest.scenes[0].visuals[0].type == "generated_motion"
    assert manifest.audio.music[0].path == "assets/music/scene_01.mp3"


def test_plan_json_round_trips_before_compiling(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    plan = build_production_plan(video, planner="deterministic")
    plan_path = video / "cache" / "planning" / "plan.json"

    write_plan_json(plan, plan_path)
    loaded = load_plan_json(plan_path)

    assert loaded.scenes[0].motion.output == "assets/motion/scene_01.mp4"


def test_script_compile_preserves_unicode_in_plan_and_manifest(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-04"
    _write_project(video)
    (video / "script.md").write_text(
        """---
title: Widow of Zarephath
---

## Scene 01: The Empty Jar
duration: 7s

Voiceover:
The widow's jar was nearly empty — but her story wasn't finished.

Visual Clips:
  - type: still
    prompt: A clay jar — almost empty, morning light on worn hands.
    duration: 7s
    anchor: jar was nearly empty
""",
        encoding="utf-8",
    )
    plan = build_production_plan(video, planner="deterministic")
    plan_path = video / "cache" / "planning" / "plan.json"
    manifest_path = video / "manifest.yaml"

    write_plan_json(plan, plan_path)
    write_manifest_from_plan(load_plan_json(plan_path), manifest_path)

    raw_plan = plan_path.read_text(encoding="utf-8")
    raw_manifest = manifest_path.read_text(encoding="utf-8")
    assert "—" in raw_plan
    assert "—" in raw_manifest
    assert "\\u2014" not in raw_plan
    assert "\\u2014" not in raw_manifest
    assert "wasn't" in raw_plan
    assert "wasn't" in raw_manifest


def test_compile_requires_visual_asset(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """## Scene 01: Cold Open

Voiceover:
Only narration.
""",
        encoding="utf-8",
    )
    plan = build_production_plan(video, planner="deterministic")

    with pytest.raises(ManifestCompileError, match="needs a visual"):
        manifest_dict_from_plan(plan)


def test_manifest_dict_from_plan_allows_scene_without_voiceover(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """## Scene 01: Silent Hold
duration: 8s

Audio Intent:
music_only

Visual:
A quiet doorway at dawn.

Music:
Sparse, tense strings.
""",
        encoding="utf-8",
    )
    plan = build_production_plan(video, planner="deterministic")

    data = manifest_dict_from_plan(plan)

    assert "voiceover" not in data["scenes"][0]
    assert data["scenes"][0]["visual"]["duration_sec"] == 8
    assert data["audio"]["music"][0]["start_scene_id"] == "scene_01"
    assert data["audio"]["music"][0]["mix"]["base_gain_db"] == -3.0
    assert data["audio"]["music"][0]["mix"]["duck_under_voiceover"] is False
    assert "scene_id" not in data["audio"]["music"][0]


def test_manifest_dict_from_plan_supports_generated_visual_clips(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """## Scene 01: Sequence
duration: 7s

Voiceover:
The courtyard held its breath.

Visual Clips:
  - type: still
    prompt: Wide establishing still of the empty courtyard.
    duration: 4s
  - type: still
    prompt: Close still of waiting hands in torchlight.
    duration: 3s
""",
        encoding="utf-8",
    )
    plan = build_production_plan(video, planner="deterministic")

    data = manifest_dict_from_plan(plan)

    assert "visual" not in data["scenes"][0]
    assert len(data["scenes"][0]["visuals"]) == 2
    assert data["scenes"][0]["visuals"][0]["type"] == "generated_still"
    assert data["scenes"][0]["visuals"][0]["output"] == "assets/stills/scene_01_clip_01.png"
    assert data["scenes"][0]["visuals"][1]["duration_sec"] == 3


def test_manifest_dict_from_plan_preserves_visual_grammar(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """## Scene 01: Still Grammar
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
    plan = build_production_plan(video, planner="deterministic")

    data = manifest_dict_from_plan(plan)

    assert data["scenes"][0]["visual"]["ken_burns"] == "subtle_zoom_in"
    assert data["scenes"][0]["visual"]["fit"] == "contain"
    assert data["scenes"][0]["transition_in"] == "fade"
    assert data["scenes"][1]["transition_in"] == "dissolve"
    assert data["scenes"][1]["visuals"][0]["ken_burns"] == "pan_right"
    assert data["scenes"][1]["visuals"][0]["fit"] == "cover"
    assert data["scenes"][1]["visuals"][1]["ken_burns"] == "hold"
    assert data["scenes"][1]["visuals"][1]["fit"] == "contain"
    assert ManifestModel.model_validate(data).scenes[1].visuals[1].fit == "contain"


def test_manifest_dict_from_plan_supports_motion_visual_clip(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """## Scene 01: Lift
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
    plan = build_production_plan(video, planner="deterministic")

    data = manifest_dict_from_plan(plan)

    clip = data["scenes"][0]["visuals"][0]
    assert clip["type"] == "generated_motion"
    assert clip["source"] == "assets/stills/scene_01_clip_01.png"
    assert clip["output"] == "assets/motion/scene_01_clip_01.mp4"
    assert clip["generation"]["prompt"] == "Slow push toward the opening window light."
    assert clip["source_generation"]["prompt"] == "Sunlit room seen from the doorway, cinematic still source."
    assert clip["anchor"] == "The light opened"


def test_manifest_dict_from_plan_supports_source_video_visual_clip(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """## Scene 01: Interview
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
    plan = build_production_plan(video, planner="deterministic")

    data = manifest_dict_from_plan(plan)

    clip = data["scenes"][0]["visuals"][0]
    assert clip["type"] == "video"
    assert clip["path"] == "assets/video/interview.mp4"
    assert clip["fit"] == "trim"
    assert clip["duration"] == 5
    assert "generation" not in clip


def test_manifest_dict_from_plan_supports_generated_video_visual_clip(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """## Scene 01: Market
duration: 5s

Voiceover:
The market opened before dawn.

Visual Clips:
  - type: video
    prompt: Cinematic dawn market street.
    motion: Slow handheld movement through the street.
    fit: trim
    duration: 5s
""",
        encoding="utf-8",
    )
    plan = build_production_plan(video, planner="deterministic")

    data = manifest_dict_from_plan(plan)

    clip = data["scenes"][0]["visuals"][0]
    assert clip["type"] == "generated_video"
    assert clip["source"] == "assets/stills/scene_01_clip_01.png"
    assert clip["output"] == "assets/video/scene_01_clip_01.mp4"
    assert clip["fit"] == "trim"
    assert clip["duration"] == 5
    assert clip["generation"]["provider"] == "fal"
    assert clip["generation"]["model"] == "bytedance/seedance-2.0/text-to-video"
    assert clip["generation"]["prompt"] == "Slow handheld movement through the street."
    assert clip["source_generation"]["prompt"] == "Cinematic dawn market street."
    assert clip["characters"] == []
    assert data["generation"]["defaults"]["video"] == {
        "provider": "fal",
        "model": "bytedance/seedance-2.0/text-to-video",
        "resolution": "720p",
    }
