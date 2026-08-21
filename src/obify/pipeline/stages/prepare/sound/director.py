from __future__ import annotations

from typing import Any

from obify.agents import (
    AgentContractError,
    AgentInput,
    AgentRegistry,
    AgentResult,
    agent_failure_diagnostic,
    agent_trace_metadata,
    validated_intent,
)
from obify.domain import ScenePlan
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.shared.creative_brief import creative_brief_for_role
from obify.pipeline.stages.prepare.sound.prompts import (
    default_ambience_prompt,
    default_music_prompt,
    instrumental_music_prompt,
)

SOUND_DIRECTOR_PLAN_NAME = "sound-director-plan"


def build_sound_design(
    agents: AgentRegistry | None,
    context: PipelineContext,
    state: PipelineState,
    stage_name: str,
) -> tuple[dict[str, Any], dict | None]:
    if agents is None or agents.get("sound_director") is None:
        return deterministic_sound_design(state), None
    result, diagnostic = agent_sound_design(agents, context, state, stage_name)
    if diagnostic:
        return deterministic_sound_design(state, diagnostic=diagnostic), diagnostic
    return result, None


def agent_sound_design(
    agents: AgentRegistry,
    context: PipelineContext,
    state: PipelineState,
    stage_name: str,
) -> tuple[dict[str, Any], dict | None]:
    timing = state.require_timing()
    episode = state.require_episode()
    agent_input = AgentInput(
        role="sound_director",
        creative_brief=creative_brief_for_role(context, state, "sound_director"),
        task="Create a complete, voiceover-first sound design plan for the timed episode.",
        context={
            "episode_id": context.episode_id,
            "title": episode.title,
            "tone": episode.tone,
            "duration_sec": timing.duration_sec,
            "voiceover_alignment_available": state.voiceover_alignment is not None,
            "scenes": tuple(scene_sound_context(scene) for scene in state.scenes),
            "voiceover_chunks": tuple(
                {
                    "chunk_id": chunk.chunk_id,
                    "scene_ids": chunk.scene_ids,
                    "target_duration_sec": chunk.target_duration_sec,
                    "tone": chunk.tone,
                    "pace": chunk.pace,
                }
                for chunk in state.voiceover_chunks.chunks
            ) if state.voiceover_chunks is not None else (),
        },
        constraints=(
            "voiceover clarity is always highest priority",
            "create a music arc, ambience beds, and sparse SFX moments only where they help",
            "music_beds must be instrumental score beds only: no vocals, no singing, no lyrics, no spoken words",
            "all timing must fit the provided scene timeline",
            "prefer silence when sound would distract",
            "use target loudness and ducking metadata for later audio mix",
        ),
    )
    try:
        result = agents.run(agent_input)
    except Exception as exc:
        result = AgentResult(confidence=0.0)
        return {}, agent_failure_diagnostic(
            result, role="sound_director", source="sound_director_agent", error=exc,
            stage=stage_name, fallback="deterministic sound design",
        )
    try:
        intent = validated_intent(result, role="sound_director")
        design = normalize_agent_sound_design(intent, state=state)
    except AgentContractError as exc:
        return {}, agent_failure_diagnostic(
            result, role="sound_director", source="sound_director_agent", error=exc,
            stage=stage_name, fallback="deterministic sound design",
        )
    design["agent_trace"] = agent_trace_metadata(
        result, role="sound_director", source="sound_director_agent"
    )
    return design, None


def load_sound_director_plan(context: PipelineContext) -> dict[str, Any] | None:
    path = context.cache.plan_artifact(SOUND_DIRECTOR_PLAN_NAME)
    if not path.exists():
        return None
    try:
        data = context.manifests.read_json(path)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("design"), dict):
        return None
    return dict(data["design"])


def write_sound_director_plan(
    context: PipelineContext,
    design: dict[str, Any],
    *,
    stage_name: str,
    diagnostic: dict | None,
    include_music: bool,
    include_sfx: bool,
    timing_duration_sec: float,
) -> None:
    context.ensure_structure()
    context.manifests.write_json(
        context.cache.plan_artifact(SOUND_DIRECTOR_PLAN_NAME),
        {
            "kind": "obify.v2.sound_director_plan",
            "stage": stage_name,
            "source": design.get("source"),
            "design": design,
            "metadata": {
                "include_music": include_music,
                "include_sfx": include_sfx,
                "timing_duration_sec": timing_duration_sec,
                **({"diagnostic": diagnostic} if diagnostic else {}),
            },
        },
    )


def write_sound_director_plan_from_asset_metadata(
    context: PipelineContext, state: PipelineState, stage_name: str
) -> None:
    if state.assets is None:
        return
    design = state.assets.metadata.get("sound_design")
    if not isinstance(design, dict):
        return
    timing = state.timing
    timing_duration_sec = (
        timing.duration_sec if timing is not None
        else state.assets.metadata.get("sound_timing_duration_sec", 0.0)
    )
    write_sound_director_plan(
        context, design, stage_name=stage_name, diagnostic=None,
        include_music=any(
            request.kind == "music" and request.metadata.get("stage") == stage_name
            for request in state.assets.requests
        ),
        include_sfx=any(
            request.kind == "sfx" and request.metadata.get("stage") == stage_name
            for request in state.assets.requests
        ),
        timing_duration_sec=float(timing_duration_sec or 0.0),
    )


def deterministic_sound_design(
    state: PipelineState, *, diagnostic: dict | None = None
) -> dict[str, Any]:
    episode = state.require_episode()
    timing = state.require_timing()
    scenes = [
        scene for scene in state.scenes
        if scene.actual_duration_sec is not None and scene.actual_duration_sec > 0
    ]
    design: dict[str, Any] = {
        "source": "deterministic_sound_design",
        "music_beds": (
            ({
                "id": "music-001", "start_sec": 0.0, "end_sec": timing.duration_sec,
                "prompt": default_music_prompt(title=episode.title, tone=episode.tone),
                "mood": episode.tone or "cinematic documentary", "duck_under_voiceover": True,
                "target_lufs": -24, "required": True,
            },) if timing.duration_sec > 0 else ()
        ),
        "ambience_beds": tuple({
            "scene_id": scene.scene_id, "start_sec": scene_start(scene),
            "end_sec": scene_end(scene), "prompt": default_ambience_prompt(scene),
            "mood": scene.role, "duck_under_voiceover": True, "target_lufs": -30,
            "required": False,
        } for scene in scenes),
        "sfx_moments": (),
        "mix_notes": default_mix_notes(),
    }
    if diagnostic:
        design["diagnostic"] = diagnostic
    return design


def normalize_agent_sound_design(intent: dict[str, Any], *, state: PipelineState) -> dict[str, Any]:
    if "prompt" in intent and not any(
        key in intent for key in ("music_beds", "ambience_beds", "sfx_moments")
    ):
        return legacy_prompt_sound_design(intent, state=state)
    design = {
        "source": "sound_director_agent",
        "music_beds": tuple(
            normalize_music_bed(item, index=index, state=state)
            for index, item in enumerate(list_of_dicts(intent.get("music_beds")), start=1)
        ),
        "ambience_beds": tuple(
            normalize_ambience_bed(item, state=state)
            for item in list_of_dicts(intent.get("ambience_beds"))
        ),
        "sfx_moments": tuple(
            normalize_sfx_moment(item, state=state)
            for item in list_of_dicts(intent.get("sfx_moments"))
        ),
        "mix_notes": default_mix_notes(),
    }
    if not design["music_beds"] and not design["ambience_beds"] and not design["sfx_moments"]:
        raise AgentContractError("sound_director agent must return music_beds, ambience_beds, or sfx_moments.")
    return design


def legacy_prompt_sound_design(intent: dict[str, Any], *, state: PipelineState) -> dict[str, Any]:
    design = deterministic_sound_design(state)
    prompt = string_or_none(intent.get("prompt"))
    if prompt:
        design["source"] = "sound_director_agent_legacy_prompt"
        music_beds = list(list_of_dicts(design.get("music_beds")))
        if music_beds:
            music_beds[0] = {**music_beds[0], "prompt": prompt}
            design["music_beds"] = tuple(music_beds)
    return design


def normalize_music_bed(item: dict[str, Any], *, index: int, state: PipelineState) -> dict[str, Any]:
    timing = state.require_timing()
    scene = scene_by_id(state, string_or_none(item.get("scene_id")))
    if scene is not None:
        start_sec, end_sec = bed_times(item, scene=scene)
    else:
        start_sec = float_or_default(item.get("start_sec"), default=0.0)
        end_sec = float_or_default(item.get("end_sec"), default=timing.duration_sec)
    if end_sec <= start_sec:
        end_sec = timing.duration_sec if timing.duration_sec > start_sec else start_sec + 1.0
    prompt = string_or_none(item.get("prompt"))
    if not prompt:
        raise AgentContractError("music_beds[%s] is missing prompt." % index)
    return {
        "id": f"music-{index:03d}", "scene_id": scene.scene_id if scene else string_or_none(item.get("scene_id")),
        "start_sec": round(max(0.0, start_sec), 3),
        "end_sec": round(min(max(end_sec, start_sec + 0.5), max(timing.duration_sec, start_sec + 0.5)), 3),
        "prompt": instrumental_music_prompt(prompt), "mood": string_or_none(item.get("mood")),
        "duck_under_voiceover": True, "target_lufs": -24.0, "required": True,
    }


def normalize_ambience_bed(item: dict[str, Any], *, state: PipelineState) -> dict[str, Any]:
    scene = scene_by_id(state, string_or_none(item.get("scene_id")))
    start_sec, end_sec = bed_times(item, scene=scene)
    prompt = string_or_none(item.get("prompt"))
    if not prompt:
        raise AgentContractError("ambience_beds item is missing prompt.")
    return {
        "scene_id": scene.scene_id if scene else string_or_none(item.get("scene_id")),
        "start_sec": start_sec, "end_sec": end_sec, "prompt": prompt,
        "mood": string_or_none(item.get("mood")), "duck_under_voiceover": True,
        "target_lufs": -30.0, "required": False,
    }


def normalize_sfx_moment(item: dict[str, Any], *, state: PipelineState) -> dict[str, Any]:
    prompt = string_or_none(item.get("prompt"))
    if not prompt:
        raise AgentContractError("sfx_moments item is missing prompt.")
    scene = scene_by_id(state, string_or_none(item.get("scene_id")))
    duration_sec = float_or_default(item.get("duration_sec"), default=1.2)
    return {
        "scene_id": scene.scene_id if scene else string_or_none(item.get("scene_id")),
        "start_sec": moment_start_sec(item, scene=scene, duration_sec=duration_sec),
        "duration_sec": max(0.2, duration_sec), "time_hint": string_or_none(item.get("time_hint")),
        "anchor_text": string_or_none(item.get("anchor_text")), "prompt": prompt,
        "mood": string_or_none(item.get("mood")), "duck_under_voiceover": False,
        "target_lufs": -19.0, "mix_priority": "accent",
        "intent": string_or_none(item.get("mood")), "required": False,
    }


def default_mix_notes() -> dict[str, Any]:
    return {
        "voice_priority": "highest", "music_lufs": -24, "ambience_lufs": -30,
        "sfx_lufs": -19,
        "avoid": ("vocals", "singing", "lyrics", "spoken words", "busy percussion", "sharp transients under narration"),
    }


def scene_sound_context(scene: ScenePlan) -> dict[str, Any]:
    return {
        "scene_id": scene.scene_id, "title": scene.title, "role": scene.role,
        "narration": scene.narration, "start_sec": scene_start(scene),
        "end_sec": scene_end(scene), "duration_sec": scene.actual_duration_sec,
    }


def scene_by_id(state: PipelineState, scene_id: str | None) -> ScenePlan | None:
    if scene_id:
        for scene in state.scenes:
            if scene.scene_id == scene_id:
                return scene
    return None


def scene_start(scene: ScenePlan) -> float:
    return float_or_default(scene.metadata.get("start_sec"), default=0.0)


def scene_end(scene: ScenePlan) -> float:
    default = scene_start(scene) + max(0.5, float(scene.actual_duration_sec or 0.5))
    return float_or_default(scene.metadata.get("end_sec"), default=default)


def bed_times(item: dict[str, Any], *, scene: ScenePlan | None) -> tuple[float, float]:
    start_sec = scene_start(scene) if scene else 0.0
    end_sec = scene_end(scene) if scene else start_sec + 5.0
    if end_sec <= start_sec:
        end_sec = start_sec + 0.5
    return round(max(0.0, start_sec), 3), round(end_sec, 3)


def moment_start_sec(item: dict[str, Any], *, scene: ScenePlan | None, duration_sec: float) -> float:
    if scene is None:
        return 0.0
    scene_start_sec = scene_start(scene)
    scene_end_sec = scene_end(scene)
    hint = (string_or_none(item.get("time_hint")) or "middle").lower()
    if hint in {"opening", "start", "beginning"}:
        return scene_start_sec + 0.5
    if hint in {"ending", "end", "close"}:
        return max(scene_start_sec, scene_end_sec - duration_sec - 0.2)
    return max(scene_start_sec, scene_start_sec + ((scene_end_sec - scene_start_sec) / 2.0) - (duration_sec / 2.0))


def agent_metadata(design: dict[str, Any]) -> dict[str, Any]:
    metadata: dict[str, Any] = {}
    if isinstance(design.get("agent_trace"), dict):
        metadata["agent_trace"] = design["agent_trace"]
    if isinstance(design.get("diagnostic"), dict):
        metadata["agent_diagnostics"] = (design["diagnostic"],)
    return metadata


def list_of_dicts(value: object) -> tuple[dict[str, Any], ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(dict(item) for item in value if isinstance(item, dict))


def string_or_none(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def float_or_default(value: object, *, default: float) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str) and value.strip():
        try:
            return float(value)
        except ValueError:
            return default
    return default
