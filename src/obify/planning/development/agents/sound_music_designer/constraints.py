from __future__ import annotations

from typing import Any

from obify.core.settings import PlanningSettings


def constraints(settings: PlanningSettings) -> dict[str, Any]:
    audio_strategy = settings.development.audio_strategy
    return {
        "audio_strategy": {
            "music": {
                "target_tracks": audio_strategy.music.target_tracks,
            },
            "sfx": {
                "target_cues": audio_strategy.sfx.target_cues,
            },
            "budget_semantics": {
                "null": "uncapped; use only when the episode truly benefits from more cues",
                "0": "disabled; produce no cues of that type",
                "positive_integer": "hard maximum count; choose the strongest cues only",
            },
        },
        "audio": {
            "cue_layers": {
                "ambience": "Continuous location beds keyed by scene ids",
                "sfx": "Discrete motivated actions keyed by visual clip ids",
                "music_arcs": "Score or music beds keyed by scene ids",
            },
            "supported_mix_roles": [
                "score",
                "music",
                "ambience",
                "ambient",
                "foley",
                "foreground",
                "transition",
                "hit",
            ],
            "rules": [
                "Use only canonical ids already present in locked artifacts: scene_01 style scene ids and scene_01_clip_01 style clip ids.",
                "Do not use beat ids, scene-b1 ids, titles, or bare scene numbers in any reference field.",
                "Put continuous room tone, wind, crowd beds, night tone, water beds, or location texture in ambience.",
                "Put one-shot actions, handling, impacts, doors, footsteps, or object sounds in sfx.",
                "Ambience cues must use scene IDs through start_scene_id/end_scene_id, not clip ids.",
                "SFX must use start_clip_id/end_clip_id, not bare scene ids.",
                "Use starts_before_scene_sec and ends_after_scene_sec for J-cut/L-cut ambience when motivated.",
            ],
        }
    }
