from __future__ import annotations

from dataclasses import replace

from obify.planning.models import (
    AmbienceCuePlan,
    AudioMixPlan,
    PlannedVisualClip,
    ProductionPlan,
    ScenePlan,
)


def enhance_directorial_quality(plan: ProductionPlan) -> ProductionPlan:
    """Fill missing visual direction in a plan without changing timing."""
    scenes = tuple(
        _enhance_scene(scene, index=index, scene_count=len(plan.scenes))
        for index, scene in enumerate(plan.scenes)
    )
    content_mode = _content_mode(plan)
    ambience_cues = plan.ambience_cues
    if not ambience_cues and content_mode != "news":
        ambience_cues = _default_ambience_cues(
            scenes,
            defaults=plan.defaults,
        )
    metadata = {
        **plan.metadata,
        "directorial_quality_pass": "phase_2_timeline_intent",
        "ambience_cue_count": len(ambience_cues),
    }
    return replace(plan, scenes=scenes, ambience_cues=ambience_cues, metadata=metadata)


def _content_mode(plan: ProductionPlan) -> str:
    value = plan.metadata.get("content_mode")
    return value.strip().lower() if isinstance(value, str) else ""


def _enhance_scene(scene: ScenePlan, *, index: int, scene_count: int) -> ScenePlan:
    transition_in = scene.transition_in
    if index > 0 and transition_in is None:
        transition_in = _transition_for_scene(scene)

    if scene.visual_clips:
        clips = tuple(
            _enhance_clip(
                scene,
                clip,
                index=clip_index,
                clip_count=len(scene.visual_clips),
                is_final_scene=index == scene_count - 1,
            )
            for clip_index, clip in enumerate(scene.visual_clips)
        )
        return replace(scene, visual_clips=clips, transition_in=transition_in)

    visual_ken_burns = scene.visual_ken_burns
    if scene.still is not None and visual_ken_burns is None:
        visual_ken_burns = _single_still_motion(scene, is_final_scene=index == scene_count - 1)

    visual_fit = scene.visual_fit
    if scene.still is not None and visual_fit is None:
        visual_fit = "cover"

    return replace(
        scene,
        visual_ken_burns=visual_ken_burns,
        visual_fit=visual_fit,
        transition_in=transition_in,
    )


def _enhance_clip(
    scene: ScenePlan,
    clip: PlannedVisualClip,
    *,
    index: int,
    clip_count: int,
    is_final_scene: bool,
) -> PlannedVisualClip:
    shot_type = clip.shot_type or _shot_type(scene, clip, index=index, clip_count=clip_count, is_final_scene=is_final_scene)
    camera = clip.camera or _camera_for_shot(shot_type, clip)
    grade = clip.grade or _grade_for_scene(scene, clip)
    edit = clip.edit or _edit_for_clip(
        scene,
        shot_type,
        index=index,
        clip_count=clip_count,
    )
    fit = clip.fit or ("cover" if clip.type == "still" else "trim")
    ken_burns = clip.ken_burns
    if clip.type == "still" and ken_burns is None:
        ken_burns = _ken_burns_for_camera(camera)
    return replace(
        clip,
        shot_type=shot_type,
        edit=edit,
        camera=camera,
        grade=grade,
        fit=fit,
        ken_burns=ken_burns,
    )


def _shot_type(
    scene: ScenePlan,
    clip: PlannedVisualClip,
    *,
    index: int,
    clip_count: int,
    is_final_scene: bool,
) -> str:
    text = _scene_text(scene, clip)
    if is_final_scene and index == clip_count - 1:
        return "final_hold"
    if index == 0 and _has_any(text, "wide", "establishing", "landscape", "city", "room", "courtyard", "street"):
        return "establishing"
    if _has_any(text, "hand", "hands", "object", "letter", "detail", "close still", "insert"):
        return "detail"
    if _has_any(text, "face", "eyes", "reaction", "looks", "stares", "watching"):
        return "reaction"
    if _has_any(text, "close", "portrait", "king", "woman", "man", "child", "mother"):
        return "closeup"
    if index == 0:
        return "establishing"
    return "medium"


def _camera_for_shot(shot_type: str, clip: PlannedVisualClip) -> dict[str, object]:
    if shot_type == "final_hold":
        return {"move": "locked", "intensity": "subtle", "anchor": "center", "settle_last_sec": 1.0}
    if shot_type == "establishing":
        return {"move": "slow_push", "intensity": "subtle", "anchor": "horizon"}
    if shot_type in {"closeup", "reaction"}:
        return {"move": "slow_push", "intensity": "subtle", "anchor": "face_left_third"}
    if shot_type in {"detail", "insert"}:
        return {"move": "drift", "intensity": "subtle", "anchor": "object_right"}
    if clip.type == "motion":
        return {"move": "slow_push", "intensity": "normal", "anchor": "center"}
    return {"move": "slow_push", "intensity": "subtle", "anchor": "center"}


def _grade_for_scene(scene: ScenePlan, clip: PlannedVisualClip) -> dict[str, str]:
    text = _scene_text(scene, clip)
    if _has_any(text, "fear", "king", "dark", "night", "tense", "threat", "storm", "shadow"):
        return {
            "temperature": "cool",
            "contrast": "strong",
            "saturation": "restrained",
            "vignette": "subtle",
            "grain": "fine",
        }
    if _has_any(text, "dawn", "light", "hope", "home", "warm", "sun", "mercy"):
        return {
            "temperature": "warm",
            "contrast": "soft",
            "saturation": "rich",
            "vignette": "subtle",
            "grain": "none",
        }
    if _has_any(text, "dust", "memory", "ancient", "old", "archival", "desert"):
        return {
            "temperature": "warm",
            "contrast": "soft",
            "saturation": "restrained",
            "vignette": "subtle",
            "grain": "fine",
        }
    return {
        "temperature": "neutral",
        "contrast": "normal",
        "saturation": "restrained",
        "vignette": "subtle",
        "grain": "none",
    }


def _edit_for_clip(
    scene: ScenePlan,
    shot_type: str,
    *,
    index: int,
    clip_count: int,
) -> dict[str, object]:
    text = _scene_text(scene)
    emphasis = "high" if shot_type == "final_hold" or _has_any(text, "never", "death", "fear", "king", "final") else "medium"
    cut_style = _cut_style_for_clip(text, shot_type, index=index, clip_count=clip_count)
    hold_after_sec = 0.8 if shot_type == "final_hold" else (0.3 if emphasis == "high" else 0.0)
    silence_after_sec = 0.25 if shot_type == "final_hold" else (0.1 if emphasis == "high" else 0.0)
    return {
        "emphasis": emphasis,
        "hold_after_sec": hold_after_sec,
        "silence_after_sec": silence_after_sec,
        "cut_style": cut_style,
    }


def _cut_style_for_clip(
    text: str,
    shot_type: str,
    *,
    index: int,
    clip_count: int,
) -> str:
    if shot_type == "final_hold":
        return "delayed"
    if index == 0 and _has_any(text, "meanwhile", "elsewhere", "dawn", "quiet", "memory", "hope", "prayer"):
        return "audio_first"
    if index == clip_count - 1 and _has_any(text, "revealed", "appears", "door", "opens", "truth"):
        return "picture_first"
    if _has_any(text, "sudden", "shouted", "rush", "urgent"):
        return "hard"
    return "soft"


def _transition_for_scene(scene: ScenePlan) -> str:
    text = _scene_text(scene)
    if _has_any(text, "sudden", "fear", "king", "shouted", "rush", "urgent", "threat"):
        return "cut"
    if _has_any(text, "meanwhile", "elsewhere", "across", "journey", "road", "travels", "city", "village"):
        return "slide_right"
    if _has_any(text, "revealed", "appears", "door", "curtain", "opens", "enters"):
        return "wipe_left"
    if _has_any(text, "silence", "quiet", "memory", "remember", "later", "dawn", "hope", "prayer"):
        return "fade"
    return "dissolve"


def _single_still_motion(scene: ScenePlan, *, is_final_scene: bool) -> str:
    text = _scene_text(scene)
    if is_final_scene:
        return "hold"
    if _has_any(text, "wide", "room", "courtyard", "city", "landscape"):
        return "subtle_zoom_in"
    if _has_any(text, "leaves", "walks away", "distance", "alone"):
        return "subtle_zoom_out"
    if _has_any(text, "hand", "hands", "object", "detail"):
        return "subtle_pan_right"
    return "subtle_zoom_in"


def _default_ambience_cues(
    scenes: tuple[ScenePlan, ...],
    *,
    defaults: dict[str, object],
) -> tuple[AmbienceCuePlan, ...]:
    cues: list[AmbienceCuePlan] = []
    provider = _default_provider(defaults, "sfx")
    model = _default_model(defaults, "sfx")
    for index, scene in enumerate(scenes):
        if _should_skip_ambience(scene):
            continue
        prompt = _ambience_prompt(scene)
        cues.append(
            AmbienceCuePlan(
                id=f"{scene.id}_ambience",
                output=f"assets/sfx/{scene.id}_ambience.mp3",
                prompt=prompt,
                start_scene_id=scene.id,
                end_scene_id=scene.id,
                starts_before_scene_sec=0.6 if index > 0 else 0.0,
                ends_after_scene_sec=0.8,
                provider=provider,
                model=model,
                mix=AudioMixPlan(
                    role="ambient",
                    base_gain_db=-18.0,
                    duck_under_voiceover=True,
                    ducked_gain_db=-28.0,
                    fade_in_sec=1.0,
                    fade_out_sec=1.5,
                    priority="background",
                ),
            )
        )
    return tuple(cues)


def _should_skip_ambience(scene: ScenePlan) -> bool:
    intent = (scene.audio_intent or "").strip().lower()
    return intent == "silence"


def _ambience_prompt(scene: ScenePlan) -> str:
    text = _scene_text(scene)
    if _has_any(text, "night", "dark", "fear", "threat", "king", "tense"):
        return "Sparse night room tone with low air, distant foot movement, and restrained tension under narration."
    if _has_any(text, "dawn", "light", "hope", "home", "warm", "mercy"):
        return "Warm dawn ambience with soft air, distant life, and gentle natural room tone under narration."
    if _has_any(text, "road", "journey", "village", "street", "city"):
        return "Distant village road ambience, light wind, soft footsteps, and restrained outdoor texture under narration."
    if _has_any(text, "water", "jar", "cup", "well", "brook"):
        return "Subtle water and clay vessel ambience with small natural movement, clean and quiet beneath narration."
    if _has_any(text, "room", "court", "courtyard", "door"):
        return "Quiet interior ambience with soft air, faint distant movement, and cinematic restraint under narration."
    return "Restrained location ambience, soft air tone, and subtle natural texture under narration."


def _default_provider(defaults: dict[str, object], asset_key: str) -> str | None:
    spec = _generation_default(defaults, asset_key)
    value = spec.get("provider")
    return value if isinstance(value, str) and value else None


def _default_model(defaults: dict[str, object], asset_key: str) -> str | None:
    spec = _generation_default(defaults, asset_key)
    value = spec.get("model")
    return value if isinstance(value, str) and value else None


def _generation_default(defaults: dict[str, object], asset_key: str) -> dict[str, object]:
    generation = defaults.get("generation") if isinstance(defaults, dict) else {}
    if not isinstance(generation, dict):
        return {}
    generation_defaults = generation.get("defaults") or {}
    if not isinstance(generation_defaults, dict):
        return {}
    spec = generation_defaults.get(asset_key) or {}
    return spec if isinstance(spec, dict) else {}


def _ken_burns_for_camera(camera: dict[str, object]) -> str:
    move = camera.get("move")
    intensity = camera.get("intensity")
    if move == "locked":
        return "hold"
    if move == "pull_back":
        return "dramatic_zoom_out" if intensity == "dramatic" else "subtle_zoom_out"
    if move in {"pan", "drift"}:
        if camera.get("anchor") == "horizon":
            return "dramatic_pan_down" if intensity == "dramatic" else "subtle_pan_down"
        return "dramatic_pan_right" if intensity == "dramatic" else "subtle_pan_right"
    if move == "settle":
        return "zoom_in_hold"
    if move == "orbit":
        return "pan_up_left"
    if move == "dolly_zoom":
        return "zoom_in_hold"
    if move == "rack_focus":
        return "hold"
    return "dramatic_zoom_in" if intensity == "dramatic" else "subtle_zoom_in"


def _scene_text(scene: ScenePlan, clip: PlannedVisualClip | None = None) -> str:
    parts = [
        scene.title,
        scene.audio_intent,
        scene.voiceover.text if scene.voiceover else None,
        scene.still.prompt if scene.still else None,
        scene.motion.prompt if scene.motion else None,
    ]
    if clip is not None:
        parts.extend(
            [
                clip.asset.prompt,
                clip.source_asset.prompt if clip.source_asset else None,
                clip.anchor,
            ]
        )
    return " ".join(part for part in parts if isinstance(part, str)).lower()


def _has_any(text: str, *needles: str) -> bool:
    return any(needle in text for needle in needles)
