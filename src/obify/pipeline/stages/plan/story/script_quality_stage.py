from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from obify.agents import (
    AgentContractError,
    AgentInput,
    AgentRegistry,
    agent_failure_diagnostic,
    agent_trace_metadata,
    validated_intent,
)
from obify.agents.runtime import agent_timeout_sec, run_agent_with_timeout
from obify.domain import ScriptPlan, ScriptSegment
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.shared.creative_brief import creative_brief_for_role
from obify.pipeline.contracts.state import PipelineState
from obify.quality.script_quality import build_script_quality_report, script_quality_improved
from obify.research.briefing import research_briefing
from obify.research.evidence import evidence_packet_for_role, evidence_packet_handoff_metadata


@dataclass(frozen=True)
class ScriptQualityStage:
    """Evaluate and optionally rewrite the script before downstream production planning."""

    agents: AgentRegistry | None = None
    max_rewrite_attempts: int = 1
    name: str = "script_quality"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        report = build_script_quality_report(context, state)
        working = state
        if (
            self.max_rewrite_attempts > 0
            and state.script is not None
            and report.get("status") in {"revise", "blocked"}
            and _should_attempt_agent_rewrite(report)
        ):
            rewritten, diagnostic = self._rewrite_script(context, state, report)
            if rewritten is not None:
                candidate_state = state.with_script(rewritten)
                candidate_report = build_script_quality_report(context, candidate_state)
                if script_quality_improved(candidate_report, report):
                    report = {
                        **candidate_report,
                        "rewrite": {
                            "accepted": True,
                            "source": "scene_writer_script_quality_rewrite",
                            "original_status": report.get("status"),
                            "original_script_score": report.get("script_score"),
                        },
                    }
                    working = candidate_state.with_script(
                        _with_script_quality_metadata(rewritten, report)
                    )
                else:
                    report = {
                        **report,
                        "rewrite": {
                            "accepted": False,
                            "reason": "rewrite_did_not_improve_quality_report",
                            "candidate_status": candidate_report.get("status"),
                            "candidate_script_score": candidate_report.get("script_score"),
                        },
                    }
            elif diagnostic is not None:
                report = {**report, "rewrite": {"accepted": False, "diagnostic": diagnostic}}
        elif (
            self.max_rewrite_attempts > 0
            and state.script is not None
            and report.get("status") in {"revise", "blocked"}
        ):
            report = {
                **report,
                "rewrite": {
                    "accepted": False,
                    "reason": "advisory_findings_only",
                    "source": "script_quality_policy",
                },
            }

        if working.script is not None:
            working = working.with_script(_with_script_quality_metadata(working.script, report))
        context.manifests.write_json(context.cache.plan_artifact("script-quality"), report)
        return working.with_artifact("script_quality", report)

    def _rewrite_script(
        self,
        context: PipelineContext,
        state: PipelineState,
        report: dict[str, Any],
    ) -> tuple[ScriptPlan | None, dict[str, Any] | None]:
        if self.agents is None or self.agents.get("scene_writer") is None:
            return None, None
        research_packet = evidence_packet_for_role(state.research, "scene_writer")
        target_segment_ids = _repair_segment_ids(report, state.script)
        try:
            result = run_agent_with_timeout(
                self.agents.get("scene_writer"),  # type: ignore[arg-type]
                AgentInput(
                    role="scene_writer",
                    creative_brief=creative_brief_for_role(context, state, "scene_writer"),
                    task="Repair only the identified script segments and return their replacements in the requested order.",
                    context={
                        "episode": state.episode,
                        "production_brief": state.production_brief,
                        "retention": state.retention,
                        "editorial": state.editorial,
                        "script": _script_payload(state.script),
                        "target_segment_ids": target_segment_ids,
                        "target_segments": _target_segment_payload(
                            state.script, target_segment_ids
                        ),
                        "script_quality": report,
                        "research": research_briefing(state.research),
                        "research_packet": research_packet,
                        "settings": context.settings,
                    },
                    constraints=(
                        "return exactly one replacement segment for each target_segment_id, in the same order",
                        "do not rewrite untargeted segments",
                        "return corrected title or synopsis only when a listed finding concerns them",
                        "fix only the issues listed in script_quality unless a sentence is clearly weak",
                        "preserve source_ids, claim_ids, and source_notes for factual segments",
                        "keep claim/source IDs out of spoken narration",
                        "start with a specific narrated hook unless the user explicitly requested a silent teaser",
                        "for documentary/explainer topics, make the opening a strong channel-appropriate doorway: a specific evidenced person, object, decision, contradiction, document, place, number, or viewer problem",
                        "do not invent fake named historical characters; pivot from any composite back to sourced evidence",
                        "preserve the Retention Director core question, viewer pressure, and closing payoff",
                        "do not add production metadata such as music_note, sfx_note, or timing_risk",
                    ),
                ),
                timeout_sec=agent_timeout_sec(context.settings),
            )
            intent = validated_intent(result, role="scene_writer")
            script = _targeted_script_from_intent(
                intent,
                original=state.script,
                target_segment_ids=target_segment_ids,
            )
            return (
                ScriptPlan(
                    title=script.title,
                    synopsis=script.synopsis,
                    segments=script.segments,
                    metadata={
                        **state.script.metadata,
                        **script.metadata,
                        **evidence_packet_handoff_metadata(research_packet),
                        **agent_trace_metadata(
                            result,
                            role="scene_writer",
                            source="scene_writer_script_quality_rewrite",
                        ),
                    },
                ),
                None,
            )
        except (AgentContractError, TimeoutError, ValueError) as exc:
            return None, agent_failure_diagnostic(
                result,
                role="scene_writer",
                source="scene_writer_script_quality_rewrite",
                error=exc,
                stage=self.name,
                fallback="original script",
            )

def _repair_segment_ids(
    report: dict[str, Any], script: ScriptPlan
) -> tuple[str, ...]:
    findings = report.get("findings") if isinstance(report.get("findings"), list) else []
    selected = [
        str(item["segment_id"])
        for item in findings
        if isinstance(item, dict) and item.get("segment_id")
    ]
    global_codes = {
        str(item.get("code") or "")
        for item in findings
        if isinstance(item, dict) and not item.get("segment_id")
    }
    if any(
        isinstance(item, dict) and item.get("code") == "misplaced_opening_hook"
        for item in findings
    ):
        selected.insert(0, script.segments[0].segment_id)
    if global_codes & {
        "lecture_like_middle",
        "missing_transition_hooks",
        "repetitive_rhythm",
        "repeated_retention_heading",
        "research_not_used",
        "corrupt_text",
        "prompt_leaked_into_synopsis",
        "unsupported_scale_claim",
        "premature_thesis",
        "lecture_like_middle",
        "repeated_retention_heading",
    }:
        selected.extend(item.segment_id for item in script.segments[1:-1])
    if global_codes & {"corrupt_text", "prompt_leaked_into_synopsis"}:
        selected.extend(item.segment_id for item in script.segments)
    if not selected:
        selected.extend(item.segment_id for item in script.segments)
    valid = {item.segment_id for item in script.segments}
    return tuple(dict.fromkeys(item for item in selected if item in valid))


def _target_segment_payload(
    script: ScriptPlan, segment_ids: tuple[str, ...]
) -> tuple[dict[str, Any], ...]:
    selected = set(segment_ids)
    return tuple(
        {
            "segment_id": item.segment_id,
            "text": item.text,
            "visual_anchor": item.metadata.get("visual_anchor"),
            "metadata": item.metadata,
        }
        for item in script.segments
        if item.segment_id in selected
    )


def _targeted_script_from_intent(
    intent: dict[str, Any],
    *,
    original: ScriptPlan,
    target_segment_ids: tuple[str, ...],
) -> ScriptPlan:
    replacement_script = _script_from_intent(intent, fallback=original)
    if len(replacement_script.segments) != len(target_segment_ids):
        # Backward compatibility for agents that return a complete improved script.
        if len(replacement_script.segments) >= len(original.segments):
            return replacement_script
        raise AgentContractError(
            "scene_writer targeted repair must return exactly one segment per target_segment_id."
        )
    replacements = {
        segment_id: replacement
        for segment_id, replacement in zip(
            target_segment_ids, replacement_script.segments
        )
    }
    segments = []
    for item in original.segments:
        replacement = replacements.get(item.segment_id)
        if replacement is None:
            segments.append(item)
            continue
        segments.append(
            replace(
                replacement,
                segment_id=item.segment_id,
                scene_id=item.scene_id,
                metadata={**item.metadata, **replacement.metadata},
            )
        )
    return ScriptPlan(
        title=replacement_script.title,
        synopsis=replacement_script.synopsis,
        segments=tuple(segments),
        metadata={**original.metadata, **replacement_script.metadata},
    )

def _script_payload(script: ScriptPlan | None) -> dict[str, Any]:
    if script is None:
        return {}
    return {
        "title": script.title,
        "synopsis": script.synopsis,
        "segments": [
            {
                "segment_id": segment.segment_id,
                "scene_id": segment.scene_id,
                "text": segment.text,
                "estimated_duration_sec": segment.estimated_duration_sec,
                "metadata": segment.metadata,
            }
            for segment in script.segments
        ],
        "metadata": script.metadata,
    }


def _script_from_intent(intent: dict[str, Any], *, fallback: ScriptPlan | None) -> ScriptPlan:
    raw_segments = intent.get("segments") or intent.get("scenes")
    if not isinstance(raw_segments, (list, tuple)) or not raw_segments:
        raise AgentContractError("scene_writer rewrite must include non-empty segments.")
    segments: list[ScriptSegment] = []
    for index, item in enumerate(raw_segments, start=1):
        if not isinstance(item, dict):
            raise AgentContractError(f"scene_writer rewrite segment {index} must be an object.")
        text = _string_or_none(item.get("text") or item.get("narration"))
        visual_anchor = _string_or_none(item.get("visual_anchor"))
        if text is None:
            raise AgentContractError(f"scene_writer rewrite segment {index} must include text.")
        if visual_anchor is None:
            raise AgentContractError(
                f"scene_writer rewrite segment {index} must include visual_anchor."
            )
        if _contains_spoken_evidence_id(text):
            raise AgentContractError(
                f"scene_writer rewrite segment {index} must not include claim/source IDs inside spoken text."
            )
        metadata = {
            key: item[key]
            for key in (
                "visual_anchor",
                "character_ids",
                "source_notes",
                "source_ids",
                "claim_ids",
                "lower_third",
                "title_card",
                "retention_role",
                "viewer_question",
                "tension",
                "transition_hook",
                "retention_devices",
            )
            if key in item and item[key] not in (None, "", ())
        }
        segments.append(
            ScriptSegment(
                segment_id=f"seg-{index:03d}",
                scene_id=f"scene-{index:03d}",
                text=text,
                estimated_duration_sec=_estimate_spoken_duration(text),
                speaker=None,
                metadata=metadata,
            )
        )
    return ScriptPlan(
        title=_string_or_none(intent.get("title"))
        or (fallback.title if fallback is not None else "Untitled"),
        synopsis=_string_or_none(intent.get("synopsis"))
        or (fallback.synopsis if fallback is not None else None),
        segments=tuple(segments),
        metadata={"source": "scene_writer_agent"},
    )


def _with_script_quality_metadata(script: ScriptPlan, report: dict[str, Any]) -> ScriptPlan:
    return replace(
        script,
        metadata={
            **script.metadata,
            "script_quality_status": report.get("status"),
            "script_quality_score": report.get("script_score"),
            "script_quality_findings": tuple(
                str(item.get("code") or item.get("message"))
                for item in report.get("findings", ())
                if isinstance(item, dict)
            ),
        },
    )


def _should_attempt_agent_rewrite(report: dict[str, Any]) -> bool:
    if report.get("status") == "blocked":
        return True
    if int(report.get("error_count") or 0) > 0:
        return True
    score = float(report.get("script_score") or 0.0)
    findings = report.get("findings") if isinstance(report.get("findings"), list) else []
    codes = {
        str(item.get("code") or "")
        for item in findings
        if isinstance(item, dict) and item.get("severity") in {"warning", "error"}
    }
    advisory_only = bool(codes) and codes <= {"duration_short", "duration_long"}
    if advisory_only and score >= 0.85:
        return False
    material_codes = {
        "weak_opening",
        "generic_opening",
        "retention_hook_mismatch",
        "closing_payoff_mismatch",
        "thin_payoff",
        "missing_transition_hooks",
        "missing_viewer_question",
        "missing_visual_anchor",
        "spoken_evidence_id",
        "duplicate_segment",
        "repetitive_rhythm",
        "research_not_used",
        "corrupt_text",
        "prompt_leaked_into_synopsis",
        "unsupported_scale_claim",
        "premature_thesis",
        "lecture_like_middle",
        "repeated_retention_heading",
        "misplaced_opening_hook",
    }
    return bool(codes & material_codes) or score < 0.85


def _contains_spoken_evidence_id(text: str) -> bool:
    import re

    return bool(
        re.search(
            r"(?:\[|\b)(?:claim|source)[-_][A-Za-z0-9_-]+(?:\]|\b)", text, flags=re.IGNORECASE
        )
    )


def _estimate_spoken_duration(text: str) -> float:
    return max(3.0, round(len(text.split()) / 2.6, 2))


def _string_or_none(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _float_or_none(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str) and value.strip():
        try:
            return float(value)
        except ValueError:
            return None
    return None
