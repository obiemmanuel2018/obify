from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from obify.agents import AgentContractError, AgentInput, AgentRegistry, AgentResult, agent_failure_diagnostic, validated_intent
from obify.agents.runtime import agent_fallback_policy, agent_timeout_sec, run_agent_with_timeout
from obify.domain import AssetPlan, AssetRequest, Clip, SceneBeat, ScenePlan, TemplateDirection
from obify.pipeline.context import PipelineContext
from obify.pipeline.stage_cache import (
    asset_requests_match_stage_cache,
    asset_request_stage_cache_fingerprint,
    cached_asset_requests_for_stage,
    merge_cached_asset_requests_for_stage,
    stage_cache_enabled,
    stamp_asset_requests_for_stage,
)
from obify.pipeline.state import PipelineState
from obify.research import evidence_packet_for_role


class VisualStageError(RuntimeError):
    """Raised when required visual direction cannot be trusted."""


@dataclass(frozen=True)
class VisualStage:
    """Turn timed scenes and beats into image/video asset requests."""

    agents: AgentRegistry | None = None
    name: str = "visual"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        existing = state.assets or AssetPlan()
        input_fingerprint = asset_request_stage_cache_fingerprint(context, state, self.name)
        existing_stage_requests = tuple(
            request for request in existing.requests if request.metadata.get("stage") == self.name
        )
        if existing_stage_requests and (
            not stage_cache_enabled(context.settings)
            or asset_requests_match_stage_cache(existing_stage_requests, input_fingerprint=input_fingerprint)
        ):
            _raise_if_agent_fallback_blocked(context.settings, _diagnostics_from_requests(existing_stage_requests))
            return state
        cached_requests = cached_asset_requests_for_stage(
            context,
            stage_name=self.name,
            input_fingerprint=input_fingerprint,
        )
        if cached_requests:
            _raise_if_agent_fallback_blocked(context.settings, _diagnostics_from_requests(cached_requests))
            plan = merge_cached_asset_requests_for_stage(
                existing,
                stage_name=self.name,
                cached_requests=cached_requests,
                metadata={
                    "visual_request_count": len(cached_requests),
                    "visual_cache_status": "reused",
                },
            )
            return state.with_assets(plan).with_artifact(
                "visual_stage_cache",
                {
                    "status": "reused",
                    "stage": self.name,
                    "fingerprint": input_fingerprint,
                    "request_count": len(cached_requests),
                },
            )

        episode = state.require_episode()
        timing = state.require_timing()
        configured_character_ids = _configured_character_ids(context.settings)
        if state.clips is not None and state.clips.clips:
            scene_clip_intents, diagnostics, agent_call_count = self._agent_intents_for_clip_plan(context, state)
            built_requests = []
            for index, clip in enumerate(state.clips.clips, start=1):
                scene = _scene_for_clip(state.scenes, clip)
                agent_intent = scene_clip_intents.get(clip.clip_id)
                diagnostic = _diagnostic_for_scene(diagnostics, clip.scene_id)
                built_requests.append(
                    _request_from_clip(
                        clip=clip,
                        index=index,
                        scene=scene,
                        tone=episode.tone,
                        language=episode.language,
                        agent_intent=agent_intent,
                        agent_diagnostic=diagnostic,
                        template_direction=_template_direction(state, clip.scene_id),
                        configured_character_ids=configured_character_ids,
                    )
                )
            requests = tuple(built_requests)
            visual_source = "clip_plan"
        else:
            built_requests = []
            diagnostics = []
            agent_call_count = 0
            for index, (scene, beat) in enumerate(_iter_visual_beats(state.scenes), start=1):
                agent_intent, diagnostic = self._agent_intent(context, scene, beat, state=state)
                if self.agents is not None and self.agents.get("visual_director") is not None:
                    agent_call_count += 1
                if diagnostic:
                    diagnostics.append(diagnostic)
                built_requests.append(
                    _request_from_beat(
                        scene=scene,
                        beat=beat,
                        index=index,
                        tone=episode.tone,
                        language=episode.language,
                        agent_intent=agent_intent,
                        agent_diagnostic=diagnostic,
                        template_direction=_template_direction(state, scene.scene_id),
                        configured_character_ids=configured_character_ids,
                    )
                )
            requests = tuple(built_requests)
            visual_source = "scene_beats"
        plan = AssetPlan(
            requests=(
                *(request for request in existing.requests if request.metadata.get("stage") != self.name),
                *requests,
            ),
            assets=existing.assets,
            metadata={
                **existing.metadata,
                "stage": self.name,
                "visual_source": visual_source,
                "timing_duration_sec": timing.duration_sec,
                "request_count": len(requests),
                "visual_request_count": len(requests),
                "visual_agent_call_count": agent_call_count,
                **({"agent_diagnostics": tuple(diagnostics)} if diagnostics else {}),
            },
        )
        _raise_if_agent_fallback_blocked(context.settings, diagnostics)
        plan = stamp_asset_requests_for_stage(plan, stage_name=self.name, input_fingerprint=input_fingerprint)
        return state.with_assets(plan)

    def _agent_intent(
        self,
        context: PipelineContext,
        scene: ScenePlan,
        beat: SceneBeat,
        *,
        state: PipelineState,
    ) -> tuple[dict[str, Any] | None, dict | None]:
        agent = self.agents.get("visual_director") if self.agents is not None else None
        if agent is None:
            return None, None
        agent_input = AgentInput(
            role="visual_director",
            task="Create visual generation intent for a timed scene beat.",
            context={
                "scene_id": scene.scene_id,
                "scene_title": scene.title,
                "scene_role": scene.role,
                "beat_id": beat.beat_id,
                "beat_description": beat.description,
                "narration": scene.narration,
                "start_sec": beat.start_sec,
                "end_sec": beat.end_sec,
                "character_ids": beat.metadata.get("character_ids") or beat.metadata.get("visible_characters") or (),
                "source_path": beat.metadata.get("source_path"),
                "selected_existing_media": beat.metadata.get("selected_existing_media"),
                "research_packet": evidence_packet_for_role(
                    state.research,
                    "visual_director",
                    focus_text=_visual_focus_text(scene=scene, beat=beat),
                    source_ids=beat.metadata.get("source_ids") or scene.metadata.get("source_ids"),
                    claim_ids=beat.metadata.get("claim_ids") or scene.metadata.get("claim_ids"),
                ),
                "template_id": beat.metadata.get("template_id"),
                "template_role": beat.metadata.get("template_role"),
                "template_composition_hints": beat.metadata.get("template_composition_hints"),
            },
            constraints=(
                "no readable text",
                "match narration",
                "fit scene timing",
                "choose reuse_existing or import only when source_path is concrete",
            ),
        )
        try:
            result = run_agent_with_timeout(
                agent,
                agent_input,
                timeout_sec=agent_timeout_sec(context.settings, "visual_director"),
            )
        except Exception as exc:
            return None, agent_failure_diagnostic(
                AgentResult(),
                role="visual_director",
                source="visual_director_agent",
                error=exc,
                stage=self.name,
                fallback="deterministic visual prompt",
            )
        try:
            intent = validated_intent(result, role="visual_director", required_keys=("prompt",))
            _validate_visual_director_intent(intent)
        except AgentContractError as exc:
            return None, agent_failure_diagnostic(
                result,
                role="visual_director",
                source="visual_director_agent",
                error=exc,
                stage=self.name,
                fallback="deterministic visual prompt",
            )
        return _visual_agent_metadata(intent), None

    def _agent_intents_for_clip_plan(
        self,
        context: PipelineContext,
        state: PipelineState,
    ) -> tuple[dict[str, dict[str, Any]], list[dict], int]:
        agent = self.agents.get("visual_director") if self.agents is not None else None
        if agent is None or state.clips is None:
            return {}, [], 0
        intents: dict[str, dict[str, Any]] = {}
        diagnostics: list[dict] = []
        agent_call_count = 0
        for scene_id, clips in _clips_by_scene(state.clips.clips).items():
            scene = _scene_by_id(state.scenes, scene_id)
            agent_input = AgentInput(
                role="visual_director",
                task="Create visual generation direction for all timed clips in one scene.",
                context={
                    "scene_id": scene_id,
                    "scene_title": scene.title if scene is not None else None,
                    "scene_role": scene.role if scene is not None else None,
                    "scene_narration": scene.narration if scene is not None else None,
                    "clips": tuple(_clip_agent_context(clip, scene=scene, state=state) for clip in clips),
                    "research_packet": evidence_packet_for_role(
                        state.research,
                        "visual_director",
                        focus_text=_scene_clip_focus_text(clips=clips, scene=scene),
                        source_ids=_scene_clip_metadata_values(clips, scene=scene, key="source_ids"),
                        claim_ids=_scene_clip_metadata_values(clips, scene=scene, key="claim_ids"),
                    ),
                    "template_direction": _template_direction_context(_template_direction(state, scene_id)),
                },
                constraints=(
                    "return clip_directions with one item per supplied clip_id",
                    "no readable text",
                    "match narration and exact clip timing",
                    "use each clip's visual_beat_role and visual_beat_reason to decide what must be visible",
                    "preserve semantic progression across the scene: hook, question, evidence, turn, consequence, payoff",
                    "fit template-safe composition",
                    "make all clip prompts feel like one coherent scene",
                    "choose reuse_existing or import only when source_path is concrete",
                ),
            )
            agent_call_count += 1
            try:
                result = run_agent_with_timeout(
                    agent,
                    agent_input,
                    timeout_sec=agent_timeout_sec(context.settings, "visual_director"),
                )
            except Exception as exc:
                diagnostics.append(
                    {
                        **agent_failure_diagnostic(
                            AgentResult(),
                            role="visual_director",
                            source="visual_director_agent",
                            error=exc,
                            stage=self.name,
                            fallback="deterministic visual prompts for this scene",
                        ),
                        "scene_id": scene_id,
                    }
                )
                continue
            try:
                intent = validated_intent(result, role="visual_director")
                _validate_visual_director_scene_intent(intent, clip_ids=tuple(clip.clip_id for clip in clips))
            except AgentContractError as exc:
                diagnostics.append(
                    {
                        **agent_failure_diagnostic(
                            result,
                            role="visual_director",
                            source="visual_director_agent",
                            error=exc,
                            stage=self.name,
                            fallback="deterministic visual prompts for this scene",
                        ),
                        "scene_id": scene_id,
                    }
                )
                continue
            intents.update(_clip_intents_from_scene_intent(intent, clips=clips))
        return intents, diagnostics, agent_call_count

    def _agent_intent_for_clip(
        self,
        clip: Clip,
        *,
        scene: ScenePlan | None,
        state: PipelineState,
    ) -> tuple[dict[str, Any] | None, dict | None]:
        if self.agents is None or self.agents.get("visual_director") is None:
            return None, None
        result = self.agents.run(
            AgentInput(
                role="visual_director",
                task="Create visual generation prompt for a timed clip.",
                context={
                    "clip_id": clip.clip_id,
                    "scene_id": clip.scene_id,
                    "scene_title": clip.metadata.get("scene_title"),
                    "scene_role": clip.metadata.get("scene_role"),
                    "narration": clip.narration,
                    "visual_brief": clip.visual_brief,
                    "start_sec": clip.start_sec,
                    "end_sec": clip.end_sec,
                    "character_ids": clip.character_ids,
                    "template_role": clip.template_role,
                    "motion_style": clip.motion_style,
                    "source_path": clip.metadata.get("source_path"),
                    "selected_existing_media": clip.metadata.get("selected_existing_media"),
                    "research_packet": evidence_packet_for_role(
                        state.research,
                        "visual_director",
                        focus_text=_clip_focus_text(clip=clip, scene=scene),
                        source_ids=clip.metadata.get("source_ids") or (scene.metadata.get("source_ids") if scene is not None else None),
                        claim_ids=clip.metadata.get("claim_ids") or (scene.metadata.get("claim_ids") if scene is not None else None),
                    ),
                    "template_id": clip.metadata.get("template_id"),
                    "template_composition_hints": clip.metadata.get("template_composition_hints"),
                },
                constraints=(
                    "no readable text",
                    "match narration",
                    "fit template-safe composition",
                    "choose reuse_existing or import only when source_path is concrete",
                ),
            )
        )
        try:
            intent = validated_intent(result, role="visual_director", required_keys=("prompt",))
            _validate_visual_director_intent(intent)
        except AgentContractError as exc:
            return None, agent_failure_diagnostic(
                result,
                role="visual_director",
                source="visual_director_agent",
                error=exc,
                stage=self.name,
                fallback="deterministic visual prompt",
            )
        return _visual_agent_metadata(intent), None


def _iter_visual_beats(scenes: tuple[ScenePlan, ...]) -> tuple[tuple[ScenePlan, SceneBeat], ...]:
    return tuple(
        (scene, beat)
        for scene in scenes
        for beat in scene.beats
        if beat.kind in {"image", "video", "broll", "graphic", "template"}
    )


def _raise_if_agent_fallback_blocked(settings: dict[str, Any], diagnostics: list[dict]) -> None:
    if not diagnostics or agent_fallback_policy(settings) != "block":
        return
    reasons = tuple(str(item.get("reason") or item.get("message") or "unknown agent failure") for item in diagnostics)
    scene_ids = tuple(str(item.get("scene_id")) for item in diagnostics if item.get("scene_id"))
    location = f" scene(s): {', '.join(scene_ids)}." if scene_ids else ""
    raise VisualStageError(
        "Visual Director failed while agents.fallback_policy is block."
        f"{location} Reason(s): {'; '.join(reasons[:3])}"
    )


def _diagnostics_from_requests(requests: tuple[AssetRequest, ...]) -> list[dict]:
    diagnostics: list[dict] = []
    for request in requests:
        raw = request.metadata.get("agent_diagnostics")
        if isinstance(raw, dict):
            raw = (raw,)
        if isinstance(raw, (list, tuple)):
            for item in raw:
                if isinstance(item, dict):
                    diagnostics.append(item)
    return diagnostics


def _request_from_beat(
    *,
    scene: ScenePlan,
    beat: SceneBeat,
    index: int,
    tone: str | None,
    language: str,
    agent_intent: dict[str, Any] | None,
    agent_diagnostic: dict | None,
    template_direction: TemplateDirection | None,
    configured_character_ids: tuple[str, ...],
) -> AssetRequest:
    kind = "video" if beat.kind in {"video", "broll"} else "image"
    duration_sec = None
    if beat.start_sec is not None and beat.end_sec is not None:
        duration_sec = max(0.0, round(beat.end_sec - beat.start_sec, 2))
    prompt = _agent_prompt(agent_intent) or _default_prompt(scene=scene, beat=beat, tone=tone, template_direction=template_direction)
    character_ids = _detected_character_ids(
        configured_character_ids,
        beat.metadata.get("character_ids") or beat.metadata.get("visible_characters") or (),
        prompt,
        scene.narration,
        beat.description,
    )
    prompt = _prompt_with_characters(prompt, character_ids)
    return AssetRequest(
        request_id=f"visual-{index:03d}",
        kind=kind,
        scene_id=scene.scene_id,
        beat_id=beat.beat_id,
        script_segment_id=beat.script_segment_id,
        prompt=prompt,
        duration_sec=duration_sec,
        style_tags=tuple(tag for tag in ("cinematic", "documentary", tone or "", language) if tag),
        metadata={
            **beat.metadata,
            "stage": "visual",
            "scene_role": scene.role,
            "start_sec": beat.start_sec,
            "end_sec": beat.end_sec,
            "character_ids": character_ids,
            "visible_characters": character_ids,
            **_visual_agent_request_metadata(agent_intent),
            **({"agent_diagnostics": (agent_diagnostic,)} if agent_diagnostic else {}),
            **_template_direction_metadata(template_direction),
        },
    )


def _request_from_clip(
    *,
    clip: Clip,
    index: int,
    scene: ScenePlan | None,
    tone: str | None,
    language: str,
    agent_intent: dict[str, Any] | None,
    agent_diagnostic: dict | None,
    template_direction: TemplateDirection | None,
    configured_character_ids: tuple[str, ...],
) -> AssetRequest:
    kind = "video" if clip.kind in {"video", "broll"} else "image"
    request_id = f"visual-{index:03d}"
    prompt = _agent_prompt(agent_intent) or _default_clip_prompt(
        clip=clip,
        scene=scene,
        tone=tone,
        template_direction=template_direction,
    )
    character_ids = _detected_character_ids(
        configured_character_ids,
        clip.character_ids,
        prompt,
        clip.narration,
        clip.visual_brief,
        scene.narration if scene is not None else None,
    )
    prompt = _prompt_with_characters(prompt, character_ids)
    return AssetRequest(
        request_id=request_id,
        kind=kind,
        scene_id=clip.scene_id,
        beat_id=clip.clip_id,
        script_segment_id=clip.metadata.get("script_segment_id"),
        prompt=prompt,
        duration_sec=round(clip.duration_sec, 2),
        style_tags=tuple(tag for tag in ("cinematic", "documentary", tone or "", language) if tag),
        metadata={
            **clip.metadata,
            "stage": "visual",
            "visual_source": "clip_plan",
            "clip_id": clip.clip_id,
            "planned_asset_request_ids": clip.asset_request_ids,
            "clip_kind": clip.kind,
            "narration": clip.narration,
            "visual_brief": clip.visual_brief,
            "character_ids": character_ids,
            "visible_characters": character_ids,
            **_visual_agent_request_metadata(agent_intent),
            **({"agent_diagnostics": (agent_diagnostic,)} if agent_diagnostic else {}),
            "template_role": clip.template_role,
            "motion_style": clip.motion_style,
            "start_sec": clip.start_sec,
            "end_sec": clip.end_sec,
            **_template_direction_metadata(template_direction),
        },
    )


def _default_prompt(
    *, scene: ScenePlan, beat: SceneBeat, tone: str | None, template_direction: TemplateDirection | None
) -> str:
    parts = [
        beat.description,
        f"scene: {scene.title}",
        f"narration context: {scene.narration}",
        "no readable text",
        "no modern objects unless explicitly required",
    ]
    if tone:
        parts.append(tone)
    if template_direction is not None:
        parts.append(f"template composition: {template_direction.template_id}")
        if template_direction.composition_hints:
            parts.append("; ".join(template_direction.composition_hints))
    parts.append("professional cinematic documentary style")
    return ", ".join(part for part in parts if part)


def _default_clip_prompt(
    *,
    clip: Clip,
    scene: ScenePlan | None,
    tone: str | None,
    template_direction: TemplateDirection | None,
) -> str:
    visual_beat_role = _string_or_none(clip.metadata.get("visual_beat_role"))
    visual_beat_reason = _string_or_none(clip.metadata.get("visual_beat_reason"))
    parts = [
        _visual_beat_prompt_instruction(visual_beat_role),
        clip.visual_brief,
        f"visual beat role: {visual_beat_role}" if visual_beat_role else None,
        f"beat intent: {visual_beat_reason}" if visual_beat_reason else None,
        f"scene: {scene.title}" if scene is not None else None,
        f"narration span: {clip.narration}" if clip.narration else None,
        f"characters: {', '.join(clip.character_ids)}" if clip.character_ids else None,
        f"template role: {clip.template_role}" if clip.template_role else None,
        f"motion style: {clip.motion_style}" if clip.motion_style else None,
        "no readable text",
        "no modern objects unless explicitly required",
    ]
    if tone:
        parts.append(tone)
    if template_direction is not None:
        parts.append(f"template composition: {template_direction.template_id}")
        if template_direction.composition_hints:
            parts.append("; ".join(template_direction.composition_hints))
    parts.append("professional cinematic documentary style")
    return ", ".join(part for part in parts if part)


def _visual_beat_prompt_instruction(role: str | None) -> str | None:
    if role == "opening_hook":
        return "create an arresting opening image with a clear subject and immediate curiosity"
    if role == "viewer_question":
        return "compose the image around an unresolved question or visible mystery"
    if role == "contrast_turn":
        return "show a visual contrast or reveal that changes the viewer's understanding"
    if role == "evidence":
        return "show concrete evidence such as a document, map, record, object, trace, or observed detail"
    if role == "consequence":
        return "show a clear cause-and-effect relationship or visible consequence"
    if role == "absence":
        return "emphasize what is missing through negative space, emptiness, silence, or absence"
    if role == "payoff_or_bridge":
        return "land the emotional payoff while leaving visual momentum into the next beat"
    return None


def _template_direction(state: PipelineState, scene_id: str) -> TemplateDirection | None:
    if state.template_direction is None:
        return None
    return next((item for item in state.template_direction.directions if item.scene_id == scene_id), None)


def _scene_for_clip(scenes: tuple[ScenePlan, ...], clip: Clip) -> ScenePlan | None:
    return next((scene for scene in scenes if scene.scene_id == clip.scene_id), None)


def _scene_by_id(scenes: tuple[ScenePlan, ...], scene_id: str) -> ScenePlan | None:
    return next((scene for scene in scenes if scene.scene_id == scene_id), None)


def _clips_by_scene(clips: tuple[Clip, ...]) -> dict[str, tuple[Clip, ...]]:
    grouped: dict[str, list[Clip]] = {}
    for clip in clips:
        grouped.setdefault(clip.scene_id, []).append(clip)
    return {scene_id: tuple(items) for scene_id, items in grouped.items()}


def _diagnostic_for_scene(diagnostics: list[dict], scene_id: str) -> dict | None:
    return next((item for item in diagnostics if item.get("scene_id") == scene_id), None)


def _clip_agent_context(clip: Clip, *, scene: ScenePlan | None, state: PipelineState) -> dict[str, Any]:
    return {
        "clip_id": clip.clip_id,
        "scene_id": clip.scene_id,
        "scene_title": clip.metadata.get("scene_title") or (scene.title if scene is not None else None),
        "scene_role": clip.metadata.get("scene_role") or (scene.role if scene is not None else None),
        "narration": clip.narration,
        "visual_brief": clip.visual_brief,
        "visual_beat_role": clip.metadata.get("visual_beat_role"),
        "visual_beat_reason": clip.metadata.get("visual_beat_reason"),
        "clip_purpose": clip.metadata.get("clip_purpose"),
        "visual_moment": clip.metadata.get("visual_moment"),
        "narration_anchor": clip.metadata.get("narration_anchor"),
        "semantic_split_source": clip.metadata.get("semantic_split_source"),
        "start_sec": clip.start_sec,
        "end_sec": clip.end_sec,
        "duration_sec": clip.duration_sec,
        "character_ids": clip.character_ids,
        "template_role": clip.template_role,
        "motion_style": clip.motion_style,
        "source_path": clip.metadata.get("source_path"),
        "selected_existing_media": clip.metadata.get("selected_existing_media"),
        "source_ids": clip.metadata.get("source_ids") or (scene.metadata.get("source_ids") if scene is not None else ()),
        "claim_ids": clip.metadata.get("claim_ids") or (scene.metadata.get("claim_ids") if scene is not None else ()),
        "template_id": clip.metadata.get("template_id"),
        "template_composition_hints": clip.metadata.get("template_composition_hints"),
        "template_direction": _template_direction_context(_template_direction(state, clip.scene_id)),
    }


def _scene_clip_focus_text(*, clips: tuple[Clip, ...], scene: ScenePlan | None) -> str:
    return " ".join(
        str(value or "")
        for value in (
            scene.title if scene is not None else None,
            scene.narration if scene is not None else None,
            *tuple(clip.narration for clip in clips),
            *tuple(clip.visual_brief for clip in clips),
        )
    ).strip()


def _scene_clip_metadata_values(clips: tuple[Clip, ...], *, scene: ScenePlan | None, key: str) -> tuple[str, ...]:
    values: list[str] = []
    if scene is not None:
        values.extend(_string_tuple(scene.metadata.get(key)))
    for clip in clips:
        values.extend(_string_tuple(clip.metadata.get(key)))
    return tuple(dict.fromkeys(values))


def _template_direction_context(direction: TemplateDirection | None) -> dict[str, Any] | None:
    if direction is None:
        return None
    return {
        "template_id": direction.template_id,
        "renderer": direction.renderer,
        "role": direction.role,
        "visual_slot_ids": direction.visual_slot_ids,
        "required_slot_ids": direction.required_slot_ids,
        "composition_hints": direction.composition_hints,
    }


def _visual_focus_text(*, scene: ScenePlan, beat: SceneBeat) -> str:
    return " ".join(
        str(value or "")
        for value in (
            scene.title,
            scene.narration,
            beat.description,
            beat.metadata.get("visual_anchor"),
            beat.metadata.get("source_notes"),
        )
    ).strip()


def _clip_focus_text(*, clip: Clip, scene: ScenePlan | None) -> str:
    return " ".join(
        str(value or "")
        for value in (
            scene.title if scene is not None else None,
            scene.narration if scene is not None else None,
            clip.narration,
            clip.visual_brief,
            clip.metadata.get("source_notes"),
        )
    ).strip()


def _validate_visual_director_intent(intent: dict[str, Any]) -> None:
    action = _string_or_none(intent.get("asset_action")) or "generate"
    if action not in {"reuse_existing", "import", "generate"}:
        raise AgentContractError("visual_director asset_action must be one of: reuse_existing, import, generate.")
    if action in {"reuse_existing", "import"} and _string_or_none(intent.get("source_path")) is None:
        raise AgentContractError("visual_director asset_action reuse_existing/import requires source_path.")
    priority = _string_or_none(intent.get("generation_priority"))
    if priority is not None and priority not in {"low", "normal", "high"}:
        raise AgentContractError("visual_director generation_priority must be one of: low, normal, high.")
    for key in ("composition_notes", "continuity_notes", "template_fit_notes"):
        value = intent.get(key)
        if value is not None and not isinstance(value, (list, tuple)):
            raise AgentContractError(f"visual_director {key} must be an array when supplied.")


def _validate_visual_director_scene_intent(intent: dict[str, Any], *, clip_ids: tuple[str, ...]) -> None:
    directions = intent.get("clip_directions")
    has_prompt = _string_or_none(intent.get("prompt")) is not None
    has_directions = isinstance(directions, (list, tuple)) and len(directions) > 0
    if not has_prompt and not has_directions:
        raise AgentContractError("visual_director scene intent must include prompt or clip_directions.")
    _validate_visual_director_intent(intent)
    if not directions:
        return
    if not isinstance(directions, (list, tuple)):
        raise AgentContractError("visual_director clip_directions must be an array when supplied.")
    expected_ids = set(clip_ids)
    seen_ids: list[str] = []
    for item in directions:
        if not isinstance(item, dict):
            raise AgentContractError("visual_director clip_directions items must be objects.")
        clip_id = _string_or_none(item.get("clip_id"))
        if clip_id is None:
            raise AgentContractError("visual_director clip_directions item missing clip_id.")
        if clip_id not in expected_ids:
            raise AgentContractError(f"visual_director clip_directions contains unknown clip_id: {clip_id}.")
        if _string_or_none(item.get("prompt")) is None:
            raise AgentContractError(f"visual_director clip_directions item missing prompt for {clip_id}.")
        _validate_visual_director_intent(item)
        seen_ids.append(clip_id)
    missing_ids = tuple(clip_id for clip_id in clip_ids if clip_id not in set(seen_ids))
    if missing_ids:
        raise AgentContractError(
            "visual_director clip_directions missing supplied clip_id(s): " + ", ".join(missing_ids)
        )


def _clip_intents_from_scene_intent(intent: dict[str, Any], *, clips: tuple[Clip, ...]) -> dict[str, dict[str, Any]]:
    directions = intent.get("clip_directions")
    scene_metadata = _visual_agent_metadata(intent)
    if not isinstance(directions, (list, tuple)) or not directions:
        if _string_or_none(intent.get("prompt")) is None:
            return {}
        return {clip.clip_id: scene_metadata for clip in clips}
    mapped: dict[str, dict[str, Any]] = {}
    for item in directions:
        if not isinstance(item, dict):
            continue
        clip_id = _string_or_none(item.get("clip_id"))
        if clip_id is None:
            continue
        clip_metadata = _visual_agent_metadata(item)
        mapped[clip_id] = _merge_scene_and_clip_visual_metadata(scene_metadata, clip_metadata)
    return mapped


def _merge_scene_and_clip_visual_metadata(scene_metadata: dict[str, Any], clip_metadata: dict[str, Any]) -> dict[str, Any]:
    merged = dict(scene_metadata)
    merged.update(clip_metadata)
    for key in ("composition_notes", "continuity_notes", "template_fit_notes"):
        scene_values = _string_tuple(scene_metadata.get(key))
        clip_values = _string_tuple(clip_metadata.get(key))
        values = tuple(dict.fromkeys((*scene_values, *clip_values)))
        if values:
            merged[key] = values
    return {key: value for key, value in merged.items() if value not in (None, (), "")}


def _visual_agent_metadata(intent: dict[str, Any]) -> dict[str, Any]:
    action = _string_or_none(intent.get("asset_action")) or "generate"
    metadata = {
        "prompt": _string_or_none(intent.get("prompt")),
        "asset_action": action,
        "source_path": _string_or_none(intent.get("source_path")),
        "negative_prompt": _string_or_none(intent.get("negative_prompt")),
        "composition_notes": _string_tuple(intent.get("composition_notes")),
        "continuity_notes": _string_tuple(intent.get("continuity_notes")),
        "template_fit_notes": _string_tuple(intent.get("template_fit_notes")),
        "generation_priority": _string_or_none(intent.get("generation_priority")) or "normal",
        "provider_model": _string_or_none(intent.get("provider_model")),
        "scene_visual_style": _string_or_none(intent.get("scene_visual_style")),
        "scene_continuity_notes": _string_tuple(intent.get("scene_continuity_notes")),
        "scene_template_fit_notes": _string_tuple(intent.get("scene_template_fit_notes")),
    }
    return {key: value for key, value in metadata.items() if value not in (None, (), "")}


def _agent_prompt(intent: dict[str, Any] | None) -> str | None:
    if intent is None:
        return None
    return _string_or_none(intent.get("prompt"))


def _visual_agent_request_metadata(intent: dict[str, Any] | None) -> dict[str, Any]:
    if intent is None:
        return {}
    action = _string_or_none(intent.get("asset_action")) or "generate"
    metadata: dict[str, Any] = {
        "visual_director_asset_action": action,
        "visual_director_generation_priority": intent.get("generation_priority", "normal"),
        "visual_director_prompt": intent.get("prompt"),
        "visual_director_negative_prompt": intent.get("negative_prompt"),
        "visual_director_composition_notes": intent.get("composition_notes"),
        "visual_director_continuity_notes": intent.get("continuity_notes"),
        "visual_director_template_fit_notes": intent.get("template_fit_notes"),
        "visual_director_provider_model": intent.get("provider_model"),
        "visual_director_scene_visual_style": intent.get("scene_visual_style"),
        "visual_director_scene_continuity_notes": intent.get("scene_continuity_notes"),
        "visual_director_scene_template_fit_notes": intent.get("scene_template_fit_notes"),
    }
    source_path = _string_or_none(intent.get("source_path"))
    if action in {"reuse_existing", "import"} and source_path is not None:
        metadata["source_path"] = source_path
        metadata["source"] = "visual_director"
    return {key: value for key, value in metadata.items() if value not in (None, (), "")}


def _configured_character_ids(settings: dict) -> tuple[str, ...]:
    raw = settings.get("characters")
    if not isinstance(raw, dict):
        return ()
    entries = raw.get("characters", raw)
    if isinstance(entries, list):
        ids = []
        for item in entries:
            if isinstance(item, dict):
                value = item.get("id") or item.get("character_id")
                if isinstance(value, str) and value.strip():
                    ids.append(value.strip())
        return tuple(dict.fromkeys(ids))
    if not isinstance(entries, dict):
        return ()
    return tuple(str(key).strip() for key in entries if str(key).strip())


def _detected_character_ids(
    configured_ids: tuple[str, ...],
    explicit: object,
    *texts: object,
) -> tuple[str, ...]:
    ids = list(_explicit_character_ids(explicit))
    haystack = " ".join(str(text).lower() for text in texts if text)
    for character_id in configured_ids:
        token = character_id.lower().replace("-", " ")
        if token and token in haystack:
            ids.append(character_id)
    return tuple(dict.fromkeys(ids))


def _explicit_character_ids(raw: object) -> tuple[str, ...]:
    if isinstance(raw, str):
        raw = (raw,)
    if not isinstance(raw, (list, tuple)):
        return ()
    return tuple(str(value).strip() for value in raw if str(value).strip())


def _prompt_with_characters(prompt: str, character_ids: tuple[str, ...]) -> str:
    if not character_ids or "characters:" in prompt.lower():
        return prompt
    return f"{prompt}, characters: {', '.join(character_ids)}"


def _string_or_none(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _string_tuple(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()


def _template_direction_metadata(direction: TemplateDirection | None) -> dict:
    if direction is None:
        return {}
    return {
        "template_id": direction.template_id,
        "template_renderer": direction.renderer,
        "template_role": direction.role,
        "template_repeatable": direction.repeatable,
        "template_visual_slot_ids": direction.visual_slot_ids,
        "template_required_slot_ids": direction.required_slot_ids,
        "template_composition_hints": direction.composition_hints,
    }
