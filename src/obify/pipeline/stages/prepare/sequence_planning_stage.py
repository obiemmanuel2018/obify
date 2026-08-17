from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import hashlib
import json
from typing import Any

from obify.agents import AgentContractError, AgentInput, AgentRegistry, validated_intent
from obify.domain import (
    AssetPlan,
    AssetRequest,
    ContinuityStateSnapshot,
    FrameHandoff,
    Sequence,
    SequenceAnchor,
    SequencePlan,
    SequenceShot,
)
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState


SEQUENCE_CONTRACT_VERSION = 1
DEFAULT_DETECTION_CONFIDENCE = 0.80


@dataclass(frozen=True)
class SequencePlanningStage:
    """Detect linked shots and turn them into a stateful generation graph."""

    agents: AgentRegistry | None = None
    name: str = "sequence_direction"

    def cache_fingerprint(
        self, context: PipelineContext, state: PipelineState
    ) -> None:
        """Use physical sequence-plan presence as the cache key."""
        del context, state
        return None

    def materialize_cached_outputs(
        self, context: PipelineContext, state: PipelineState
    ) -> PipelineState:
        """Restore sequence bindings from a physically persisted sequence plan."""
        del context
        if state.sequence_plan is None:
            return state
        plan = state.sequence_plan
        return _bind_plan_to_requests(state, plan).with_artifact("sequence_plan", asdict(plan))

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        requests = _ordered_visual_requests(state)
        if not _enabled(context.settings):
            plan = SequencePlan(
                independent_clip_ids=tuple(_clip_id(item) for item in requests),
                metadata={"enabled": False, "planning": "automatic"},
            )
            return state.with_sequence_plan(plan)
        raw_sequences = _agent_sequences(context, state, requests, agents=self.agents)
        source = "sequence_director" if raw_sequences is not None else "deterministic"
        if raw_sequences is None:
            raw_sequences = _deterministic_sequences(requests)
        sequences = _validated_sequences(context, requests, raw_sequences)
        linked = {
            shot.clip_id
            for sequence in sequences
            for shot in sequence.shots
        }
        independent = tuple(
            clip_id for request in requests
            if (clip_id := _clip_id(request)) not in linked
        )
        handoffs = tuple(
            FrameHandoff(
                sequence_id=sequence.sequence_id,
                from_request_id=shot.predecessor_request_id or "",
                to_request_id=shot.request_id,
                fingerprint=shot.fingerprint,
            )
            for sequence in sequences
            for shot in sequence.shots
            if shot.predecessor_request_id
        )
        plan = SequencePlan(
            sequences=sequences,
            independent_clip_ids=independent,
            handoffs=handoffs,
            metadata={
                "enabled": True,
                "planning": "automatic",
                "mode": _mode(context.settings),
                "source": source,
                "detection_confidence": DEFAULT_DETECTION_CONFIDENCE,
                "sequence_count": len(sequences),
                "linked_clip_count": len(linked),
                "independent_clip_count": len(independent),
                "contract_version": SEQUENCE_CONTRACT_VERSION,
            },
        )
        updated = _bind_plan_to_requests(state, plan)
        context.manifests.write_json(context.cache.plan_artifact("sequence-plan"), plan)
        return updated.with_sequence_plan(plan).with_artifact("sequence_plan", asdict(plan))


def _enabled(settings: dict[str, Any]) -> bool:
    generation = settings.get("generation")
    generation = generation if isinstance(generation, dict) else {}
    raw = generation.get("sequence_continuity")
    raw = raw if isinstance(raw, dict) else {}
    return raw.get("enabled", True) is not False


def _mode(settings: dict[str, Any]) -> str:
    generation = settings.get("generation")
    generation = generation if isinstance(generation, dict) else {}
    raw = generation.get("sequence_continuity")
    raw = raw if isinstance(raw, dict) else {}
    mode = str(raw.get("mode") or "hybrid").strip().lower()
    return mode if mode in {"hybrid", "still", "video"} else "hybrid"


def _ordered_visual_requests(state: PipelineState) -> tuple[AssetRequest, ...]:
    if state.assets is None:
        return ()
    order = {
        clip.clip_id: index
        for index, clip in enumerate(state.clips.clips if state.clips is not None else ())
    }
    indexed = tuple(enumerate(
        request for request in state.assets.requests
        if request.kind in {"image", "video"} and request.metadata.get("stage") == "visual"
    ))
    return tuple(
        request for _index, request in sorted(
            indexed,
            key=lambda item: (
                order.get(_clip_id(item[1]), 1_000_000),
                float(item[1].metadata.get("start_sec") or 0),
                item[0],
            ),
        )
    )


def _clip_id(request: AssetRequest) -> str:
    return str(request.metadata.get("clip_id") or request.beat_id or request.request_id)


def _agent_sequences(
    context: PipelineContext,
    state: PipelineState,
    requests: tuple[AssetRequest, ...],
    *,
    agents: AgentRegistry | None,
) -> list[dict[str, Any]] | None:
    agent = agents.get("sequence_director") if agents is not None else None
    if agent is None or len(requests) < 2:
        return None
    try:
        result = agent.run(
            AgentInput(
                role="sequence_director",
                task="Detect and choreograph visually continuous shot sequences.",
                context={
                    "clips": tuple(
                        {
                            "clip_id": _clip_id(request),
                            "request_id": request.request_id,
                            "scene_id": request.scene_id,
                            "start_sec": request.metadata.get("start_sec"),
                            "end_sec": request.metadata.get("end_sec"),
                            "narration": request.metadata.get("narration"),
                            "visual_brief": request.metadata.get("visual_brief"),
                            "visual_prompt": request.metadata.get("visual_director_prompt") or request.prompt,
                            "cast": request.metadata.get("cast", ()),
                        }
                        for request in requests
                    ),
                    "character_plan": asdict(state.character_plan) if state.character_plan else None,
                    "motion_provider": _motion_provider(context.settings),
                    "sequence_mode": _mode(context.settings),
                },
                constraints=(
                    "link only genuine continuous actions, same moments, persistent locations, or deliberate editorial progressions",
                    "never link across time jumps, location changes, flashbacks, montages, or uncertainty",
                    "make every previous end state compatible with the next start state",
                    "preserve object ownership, geography, lighting, screen direction, and eyelines",
                    "use independent by omission rather than inventing a sequence",
                ),
            )
        )
        intent = validated_intent(result, role="sequence_director", required_keys=("sequences",))
    except (AgentContractError, RuntimeError, ValueError, TypeError):
        return None
    raw = intent.get("sequences")
    return list(raw) if isinstance(raw, (list, tuple)) else None


def _deterministic_sequences(
    requests: tuple[AssetRequest, ...],
) -> list[dict[str, Any]]:
    groups: list[list[AssetRequest]] = []
    current: list[AssetRequest] = []
    current_key: tuple[str | None, str] | None = None
    for request in requests:
        moment_ids = {
            str(item.get("moment_id")).strip()
            for item in request.metadata.get("cast", ())
            if isinstance(item, dict) and item.get("moment_id")
        }
        moment_id = next(iter(moment_ids)) if len(moment_ids) == 1 else None
        key = (request.scene_id, moment_id or "")
        if not moment_id:
            if len(current) > 1:
                groups.append(current)
            current = []
            current_key = None
            continue
        if current_key != key:
            if len(current) > 1:
                groups.append(current)
            current = [request]
            current_key = key
        else:
            current.append(request)
    if len(current) > 1:
        groups.append(current)
    return [
        {
            "sequence_id": f"moment-{index:03d}",
            "sequence_type": "same_moment",
            "execution_strategy": "still_chain",
            "confidence": 1.0,
            "anchors": [],
            "shots": [
                {
                    "clip_id": _clip_id(request),
                    "action_start": request.metadata.get("visual_brief"),
                    "action_end": request.metadata.get("visual_brief"),
                    "action_delta": request.metadata.get("visual_brief"),
                    "location": request.scene_id,
                    "start_state": {},
                    "end_state": {},
                }
                for request in group
            ],
        }
        for index, group in enumerate(groups, start=1)
    ]


def _validated_sequences(
    context: PipelineContext,
    requests: tuple[AssetRequest, ...],
    raw_sequences: list[dict[str, Any]],
) -> tuple[Sequence, ...]:
    request_by_clip = {_clip_id(request): request for request in requests}
    global_order = {clip_id: index for index, clip_id in enumerate(request_by_clip)}
    claimed: set[str] = set()
    sequences: list[Sequence] = []
    for raw_index, raw in enumerate(raw_sequences, start=1):
        if not isinstance(raw, dict):
            continue
        try:
            confidence = float(raw.get("confidence", 0))
        except (TypeError, ValueError):
            continue
        sequence_type = str(raw.get("sequence_type") or "independent")
        if confidence < DEFAULT_DETECTION_CONFIDENCE or sequence_type in {"independent", "montage"}:
            continue
        raw_shots = raw.get("shots")
        if not isinstance(raw_shots, (list, tuple)):
            continue
        valid_raw: list[dict[str, Any]] = []
        local_claimed: set[str] = set()
        duplicate_found = False
        for item in raw_shots:
            if not isinstance(item, dict):
                continue
            clip_id = str(item.get("clip_id") or "")
            if clip_id not in request_by_clip or clip_id in claimed:
                continue
            if clip_id in local_claimed:
                duplicate_found = True
                break
            local_claimed.add(clip_id)
            valid_raw.append(item)
        if duplicate_found:
            continue
        valid_raw.sort(key=lambda item: global_order[str(item["clip_id"])])
        if len(valid_raw) < 2:
            continue
        sequence_id = str(raw.get("sequence_id") or f"sequence-{raw_index:03d}").strip()
        strategy, fallback = _execution_strategy(
            context.settings,
            sequence_type=sequence_type,
            requested=str(raw.get("execution_strategy") or "still_chain"),
        )
        anchors = tuple(_anchor(item) for item in raw.get("anchors", ()) if isinstance(item, dict))
        shots: list[SequenceShot] = []
        predecessor_fingerprint: str | None = None
        for order, item in enumerate(valid_raw):
            clip_id = str(item["clip_id"])
            request = request_by_clip[clip_id]
            predecessor = shots[-1] if shots else None
            payload = {
                "contract_version": SEQUENCE_CONTRACT_VERSION,
                "sequence_id": sequence_id,
                "sequence_type": sequence_type,
                "strategy": strategy,
                "clip_id": clip_id,
                "request_id": request.request_id,
                "prompt": request.prompt,
                "cast": request.metadata.get("cast", ()),
                "anchors": tuple(asdict(anchor) for anchor in anchors),
                "shot": item,
                "predecessor_fingerprint": predecessor_fingerprint,
            }
            fingerprint = hashlib.sha256(
                json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
            ).hexdigest()
            shot = SequenceShot(
                clip_id=clip_id,
                request_id=request.request_id,
                order=order,
                predecessor_clip_id=predecessor.clip_id if predecessor else None,
                predecessor_request_id=predecessor.request_id if predecessor else None,
                action_start=_text(item.get("action_start")),
                action_end=_text(item.get("action_end")),
                action_delta=_text(item.get("action_delta")),
                location=_text(item.get("location")) or request.scene_id,
                time_context=_text(item.get("time_context")),
                camera_orientation=_text(item.get("camera_orientation")),
                screen_direction=_text(item.get("screen_direction")),
                eyeline=_text(item.get("eyeline")),
                start_state=_state(item.get("start_state")),
                end_state=_state(item.get("end_state")),
                handoff_required=predecessor is not None,
                fingerprint=fingerprint,
                metadata={"strategy_fallback": fallback} if fallback else {},
            )
            shots.append(shot)
            predecessor_fingerprint = fingerprint
            claimed.add(clip_id)
        sequences.append(
            Sequence(
                sequence_id=sequence_id,
                sequence_type=sequence_type,  # type: ignore[arg-type]
                execution_strategy=strategy,  # type: ignore[arg-type]
                shots=tuple(shots),
                confidence=confidence,
                anchors=anchors,
                metadata={"strategy_fallback": fallback} if fallback else {},
            )
        )
    return tuple(sequences)


def _execution_strategy(
    settings: dict[str, Any], *, sequence_type: str, requested: str
) -> tuple[str, str | None]:
    mode = _mode(settings)
    strategy = requested if requested in {"still_chain", "video_chain"} else "still_chain"
    if mode == "still":
        return "still_chain", "channel_mode_still" if strategy != "still_chain" else None
    if mode == "video" and sequence_type == "continuous_action":
        strategy = "video_chain"
    if strategy == "video_chain" and _motion_provider(settings) == "depthflow":
        return "still_chain", "depthflow_is_camera_motion_only"
    return strategy, None


def _motion_provider(settings: dict[str, Any]) -> str:
    motion = settings.get("motion")
    motion = motion if isinstance(motion, dict) else {}
    return str(motion.get("provider") or "depthflow").strip().lower()


def _anchor(raw: dict[str, Any]) -> SequenceAnchor:
    return SequenceAnchor(
        anchor_id=str(raw.get("anchor_id") or "anchor").strip(),
        kind=str(raw.get("kind") or "environment"),  # type: ignore[arg-type]
        description=str(raw.get("description") or "").strip(),
        invariants=tuple(str(item).strip() for item in raw.get("invariants", ()) if str(item).strip()),
    )


def _state(raw: Any) -> ContinuityStateSnapshot:
    raw = raw if isinstance(raw, dict) else {}
    return ContinuityStateSnapshot(
        characters=_string_mapping(raw.get("characters")),
        wardrobe=_string_mapping(raw.get("wardrobe")),
        physical_condition=_string_mapping(raw.get("physical_condition")),
        props=_string_mapping(raw.get("props")),
        environment=_string_mapping(raw.get("environment")),
        lighting=_text(raw.get("lighting")),
        geography=_text(raw.get("geography")),
    )


def _string_mapping(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    return {
        str(key).strip(): str(value).strip()
        for key, value in raw.items()
        if str(key).strip() and str(value).strip()
    }


def _text(value: Any) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


def _bind_plan_to_requests(state: PipelineState, plan: SequencePlan) -> PipelineState:
    if state.assets is None:
        return state
    shot_map = {
        shot.request_id: (sequence, shot)
        for sequence in plan.sequences
        for shot in sequence.shots
    }
    requests: list[AssetRequest] = []
    for request in state.assets.requests:
        bound = shot_map.get(request.request_id)
        if bound is None:
            requests.append(request)
            continue
        sequence, shot = bound
        prompt = _sequence_prompt(request.prompt or "", sequence, shot)
        requests.append(replace(
            request,
            prompt=prompt,
            metadata={
                **request.metadata,
                "sequence_id": sequence.sequence_id,
                "sequence_type": sequence.sequence_type,
                "sequence_confidence": sequence.confidence,
                "sequence_execution_strategy": sequence.execution_strategy,
                "sequence_order": shot.order,
                "sequence_predecessor_clip_id": shot.predecessor_clip_id,
                "sequence_predecessor_request_id": shot.predecessor_request_id,
                "sequence_handoff_required": shot.handoff_required,
                "sequence_fingerprint": shot.fingerprint,
                "sequence_start_state": asdict(shot.start_state),
                "sequence_end_state": asdict(shot.end_state),
                "sequence_action_delta": shot.action_delta,
                "sequence_anchors": tuple(asdict(anchor) for anchor in sequence.anchors),
                **shot.metadata,
            },
        ))
    return state.with_assets(AssetPlan(
        requests=tuple(requests),
        assets=state.assets.assets,
        metadata={**state.assets.metadata, "sequence_plan_bound": True},
    ))


def _sequence_prompt(prompt: str, sequence: Sequence, shot: SequenceShot) -> str:
    invariants = [
        invariant
        for anchor in sequence.anchors
        for invariant in (anchor.description, *anchor.invariants)
        if invariant
    ]
    forbidden = (
        "Do not change identity, wardrobe, physical condition, object design or ownership, "
        "environment geometry, lighting direction, screen direction, or eyelines unless the "
        "end-state contract explicitly requires that change."
    )
    return "\n\n".join((
        f"## Scene Prompt\n{prompt}",
        "## Sequence Invariants\n" + ("\n".join(f"- {item}" for item in invariants) or "- Preserve the established visual world."),
        "## Start State\n" + json.dumps(asdict(shot.start_state), sort_keys=True),
        "## Action Delta\n" + (shot.action_delta or "Preserve continuity and advance only the planned visual beat."),
        "## End State\n" + json.dumps(asdict(shot.end_state), sort_keys=True),
        "## Camera Continuity\n"
        + "; ".join(filter(None, (
            shot.camera_orientation,
            f"screen direction: {shot.screen_direction}" if shot.screen_direction else None,
            f"eyeline: {shot.eyeline}" if shot.eyeline else None,
        ))) or "Preserve coherent geography and screen direction.",
        f"## Forbidden Changes\n{forbidden}",
    ))
