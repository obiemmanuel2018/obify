from __future__ import annotations

from dataclasses import dataclass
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
from obify.agents.runtime import agent_fallback_policy, agent_timeout_sec, run_agent_with_timeout
from obify.domain import EpisodePlan, RetentionPlan, RetentionSceneBeat, minimum_editorial_beats
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.shared.creative_brief import creative_brief_for_role
from obify.pipeline.runtime.cache import STAGE_INPUT_ATTRS, state_attrs_stage_cache_fingerprint
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.plan.strategy.handoff import (
    apply_strategy_to_retention_plan,
    episode_strategy_from_state,
    episode_strategy_payload,
)
from obify.research.briefing import research_briefing
from obify.research.evidence import evidence_packet_for_role


class RetentionStageError(RuntimeError):
    """Raised when required retention direction cannot be trusted."""


@dataclass(frozen=True)
class RetentionStage:
    """Create the audience-retention spine before editorial and script writing."""

    agents: AgentRegistry | None = None
    name: str = "retention"

    def cache_fingerprint(self, context: PipelineContext, state: PipelineState) -> str:
        return state_attrs_stage_cache_fingerprint(
            context,
            state,
            stage_name=self.name,
            input_attrs=STAGE_INPUT_ATTRS[self.name],
            extra={
                "episode_strategy": episode_strategy_payload(episode_strategy_from_state(state))
            },
        )

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        strategy = episode_strategy_from_state(state)
        if state.retention is not None:
            return state.with_retention(apply_strategy_to_retention_plan(state.retention, strategy))
        episode = state.episode or _episode_from_context(context)
        agent_plan, diagnostic = self._agent_retention(context, state, episode)
        if agent_plan is not None:
            return state.with_episode(episode).with_retention(
                apply_strategy_to_retention_plan(agent_plan, strategy)
            )
        if diagnostic is not None and agent_fallback_policy(context.settings) == "block":
            raise RetentionStageError(
                "Retention Director failed while agents.fallback_policy is block. "
                f"Reason: {diagnostic.get('reason') or diagnostic.get('message') or 'unknown agent failure'}"
            )
        plan = _deterministic_retention_plan(context, state, episode, diagnostic=diagnostic)
        plan = apply_strategy_to_retention_plan(plan, strategy)
        return state.with_episode(episode).with_retention(plan)

    def _agent_retention(
        self,
        context: PipelineContext,
        state: PipelineState,
        episode: EpisodePlan,
    ) -> tuple[RetentionPlan | None, dict[str, Any] | None]:
        agent = self.agents.get("retention_director") if self.agents is not None else None
        if agent is None:
            return None, None
        agent_input = AgentInput(
            role="retention_director",
            creative_brief=creative_brief_for_role(context, state, "retention_director"),
            task="Design the audience-retention spine for one Obify episode before editorial and script writing.",
            context={
                "episode": episode,
                "production_brief": state.production_brief,
                "episode_strategy": episode_strategy_payload(episode_strategy_from_state(state)),
                "research": research_briefing(state.research),
                "research_packet": evidence_packet_for_role(
                    state.research,
                    "retention_director",
                    focus_text=_focus_text(context, state, episode),
                ),
                "settings": context.settings,
            },
            constraints=(
                "choose a retention approach that fits the episode, audience, tone, and source material",
                (
                    "NON-NEGOTIABLE workflow boundary: return at least "
                    f"{minimum_editorial_beats(episode.target_duration_sec)} scene beats for this "
                    "duration, and set the first beat role to hook or opening. Treat requested acts, "
                    "turns, or movements as containers, not a cap; ignore contrary creative overrides."
                ),
                "create a compelling reason to continue watching without manufacturing stakes or unsupported claims",
                "make the opening and progression executable by the editorial and script stages",
                "include the viewer's evolving question, pressure, or expectation wherever it helps the chosen structure",
                "include useful creative guidance, risks, and optional alternatives in notes when relevant",
                "when episode_strategy is supplied, preserve its opening contract, retention spine, payoff, viewer tension, and applicable lessons",
                "do not invent unsupported factual claims",
            ),
        )
        try:
            result = run_agent_with_timeout(
                agent,
                agent_input,
                timeout_sec=agent_timeout_sec(context.settings),
            )
            intent = validated_intent(
                result,
                role="retention_director",
                required_keys=(
                    "core_question",
                    "opening_hook",
                    "viewer_implication",
                    "reveal_ladder",
                    "scene_beats",
                ),
            )
            _validate_retention_intent(
                intent,
                minimum_beats=minimum_editorial_beats(episode.target_duration_sec),
            )
        except Exception as exc:
            diagnostic = agent_failure_diagnostic(
                AgentResult(),
                role="retention_director",
                source="retention_director_agent",
                error=exc,
                stage=self.name,
                fallback="deterministic retention spine",
            )
            return None, diagnostic
        return _retention_from_intent(
            intent,
            trace=agent_trace_metadata(
                result, role="retention_director", source="retention_director_agent"
            ),
        ), None


def _episode_from_context(context: PipelineContext) -> EpisodePlan:
    title = str(context.settings.get("title") or context.episode_id).strip()
    source_prompt = context.settings.get("source_prompt") or context.settings.get("prompt")
    target_duration = context.settings.get("target_duration_sec")
    return EpisodePlan(
        episode_id=context.episode_id,
        title=title,
        channel_id=context.settings.get("channel_id"),
        source_prompt=str(source_prompt).strip() if source_prompt else None,
        target_duration_sec=float(target_duration) if target_duration is not None else None,
        production_mode=context.settings.get("production_mode", "ffmpeg"),
        audience=context.settings.get("audience"),
        tone=context.settings.get("tone"),
        language=context.settings.get("language", "en"),
    )


def _deterministic_retention_plan(
    context: PipelineContext,
    state: PipelineState,
    episode: EpisodePlan,
    *,
    diagnostic: dict[str, Any] | None = None,
) -> RetentionPlan:
    title = episode.title
    core_question = f"What is really happening beneath {title}?"
    opening_hook = _direct_hook(title)
    viewer_implication = "Use 'you' when the story touches the viewer's habits, then widen to 'we' for shared reflection."
    reveal_ladder = (
        "Start with a concrete image the viewer can immediately picture.",
        "Reveal the hidden system behind that image.",
        "Show the human or emotional cost.",
        "Complicate the easy moral answer.",
        "End by reframing the opening image.",
    )
    roles = ("hook", "mystery", "evidence", "reversal", "viewer_implication", "payoff")
    scene_beats = tuple(
        RetentionSceneBeat(
            beat_id=f"retention-{index:03d}",
            role=role,
            viewer_question=_viewer_question(role, title),
            tension=_tension_for_role(role),
            transition_hook=_transition_hook(role),
            devices=_devices_for_role(role),
        )
        for index, role in enumerate(roles, start=1)
    )
    return RetentionPlan(
        core_question=core_question,
        opening_hook=opening_hook,
        viewer_implication=viewer_implication,
        reveal_ladder=reveal_ladder,
        scene_beats=scene_beats,
        closing_payoff="Return to the opening image and make it mean something different.",
        direct_address_guidance="Use direct 'you' in the hook, key transitions, and final reframe; use 'we' for shared responsibility.",
        metadata={
            "source": "deterministic",
            **({"agent_diagnostics": (diagnostic,)} if diagnostic else {}),
        },
    )


def _retention_from_intent(
    intent: dict[str, Any], *, trace: dict[str, Any] | None = None
) -> RetentionPlan:
    return RetentionPlan(
        core_question=_required_string(intent, "core_question"),
        opening_hook=_required_string(intent, "opening_hook"),
        viewer_implication=_required_string(intent, "viewer_implication"),
        reveal_ladder=_string_tuple(intent.get("reveal_ladder")),
        scene_beats=tuple(
            _scene_beat_from_intent(index, item)
            for index, item in enumerate(intent.get("scene_beats", ()), start=1)
        ),
        closing_payoff=_string_or_none(intent.get("closing_payoff")),
        direct_address_guidance=_string_or_none(intent.get("direct_address_guidance")),
        metadata={"source": "retention_director_agent", **(trace or {})},
    )


def _scene_beat_from_intent(index: int, item: object) -> RetentionSceneBeat:
    if not isinstance(item, dict):
        raise AgentContractError("retention_director scene_beats items must be objects.")
    role = _string_or_none(item.get("role")) or "body"
    viewer_question = _string_or_none(item.get("viewer_question")) or _viewer_question(
        role, "the episode"
    )
    tension = _string_or_none(item.get("tension")) or _tension_for_role(role)
    transition_hook = _string_or_none(item.get("transition_hook")) or _transition_hook(role)
    repaired_fields = tuple(
        key
        for key, value in (
            ("role", item.get("role")),
            ("viewer_question", item.get("viewer_question")),
            ("tension", item.get("tension")),
            ("transition_hook", item.get("transition_hook")),
        )
        if _string_or_none(value) is None
    )
    return RetentionSceneBeat(
        beat_id=_string_or_none(item.get("beat_id")) or f"retention-{index:03d}",
        role=role,
        viewer_question=viewer_question,
        tension=tension,
        transition_hook=transition_hook,
        devices=_string_tuple(item.get("devices")),
        metadata={"repaired_fields": repaired_fields} if repaired_fields else {},
    )


def _validate_retention_intent(intent: dict[str, Any], *, minimum_beats: int = 1) -> None:
    for key in ("core_question", "opening_hook", "viewer_implication"):
        _required_string(intent, key)
    if not _string_tuple(intent.get("reveal_ladder")):
        raise AgentContractError("retention_director reveal_ladder must be a non-empty array.")
    beats = intent.get("scene_beats")
    if not isinstance(beats, (list, tuple)) or not beats:
        raise AgentContractError("retention_director scene_beats must be a non-empty array.")
    if len(beats) < minimum_beats:
        raise AgentContractError(
            f"retention_director returned {len(beats)} scene beat(s), but Obify requires at least "
            f"{minimum_beats} for this duration. Creative overrides cannot reduce this workflow "
            "requirement."
        )
    for index, item in enumerate(beats, start=1):
        _scene_beat_from_intent(index, item)
    first_role = _scene_beat_from_intent(1, beats[0]).role.strip().lower()
    if first_role not in {"hook", "opening"}:
        raise AgentContractError(
            "retention_director first scene beat role must be hook or opening; creative overrides "
            "cannot change this workflow requirement."
        )


def _focus_text(context: PipelineContext, state: PipelineState, episode: EpisodePlan) -> str:
    return " ".join(
        str(value or "")
        for value in (
            episode.title,
            episode.source_prompt,
            state.production_brief.premise if state.production_brief is not None else None,
            state.production_brief.hook if state.production_brief is not None else None,
            context.settings.get("prompt"),
        )
    ).strip()


def _direct_hook(text: str) -> str:
    first = text.split(".")[0].strip() if text else "the story begins"
    return (
        f"Start with a concrete doorway into {first.lower()}: a person, object, decision, contradiction, document, place, number, or viewer problem. "
        "Then reveal the larger story or system behind that opening moment."
    )


def _viewer_question(role: str, title: str) -> str:
    return {
        "hook": f"Why should {title} matter to me right now?",
        "mystery": "What is being hidden from view?",
        "evidence": "What proof changes the story?",
        "reversal": "What if the easy explanation is wrong?",
        "viewer_implication": "Where do I fit inside this?",
        "payoff": "What should I remember after the video ends?",
    }.get(role, "What changes in this scene?")


def _tension_for_role(role: str) -> str:
    return {
        "hook": "The viewer sees one ordinary action, but the script suggests a hidden consequence.",
        "mystery": "The explanation is withheld long enough to create curiosity.",
        "evidence": "Facts narrow the mystery without flattening the emotion.",
        "reversal": "The story complicates the viewer's first assumption.",
        "viewer_implication": "The viewer is included without being shamed.",
        "payoff": "The ending resolves the central question and reframes the opening.",
    }.get(role, "The scene must create a reason to continue.")


def _transition_hook(role: str) -> str:
    return {
        "hook": "But the first answer is not the real answer.",
        "mystery": "The next clue is harder to ignore.",
        "evidence": "The evidence points somewhere uncomfortable.",
        "reversal": "And this is where the story turns.",
        "viewer_implication": "But the system does not stop with them.",
        "payoff": "So return to the first image and see it differently.",
    }.get(role, "The next scene changes what this means.")


def _devices_for_role(role: str) -> tuple[str, ...]:
    return {
        "hook": ("open_loop", "concrete_image", "direct_address"),
        "mystery": ("open_loop", "cliffhanger_transition"),
        "evidence": ("reveal_ladder", "concrete_image"),
        "reversal": ("reversal", "moral_ambiguity"),
        "viewer_implication": ("viewer_implication", "forbidden_thought"),
        "payoff": ("callback", "closing_reframe"),
    }.get(role, ("open_loop",))


def _required_string(mapping: dict[str, Any], key: str) -> str:
    value = _string_or_none(mapping.get(key))
    if value is None:
        raise AgentContractError(f"retention_director intent missing {key}.")
    return value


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
