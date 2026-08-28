from __future__ import annotations

from dataclasses import dataclass, replace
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
from obify.agents.runtime import agent_timeout_sec, run_agent_with_timeout
from obify.domain import ScriptPlan, ScriptSegment
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.shared.creative_brief import creative_brief_for_role
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.runtime.cache import STAGE_INPUT_ATTRS, state_attrs_stage_cache_fingerprint
from obify.progress import progress_event
from obify.quality.script_quality import (
    NARRATIVE_POLICY_VERSION,
    build_script_quality_report,
    script_narrative_policy,
    script_quality_improved,
)
from obify.research.briefing import research_briefing
from obify.research.evidence import evidence_packet_for_role, evidence_packet_handoff_metadata


@dataclass(frozen=True)
class ScriptQualityStage:
    """Evaluate and optionally rewrite the script before downstream production planning."""

    agents: AgentRegistry | None = None
    max_rewrite_attempts: int = 3
    name: str = "script_quality"

    def cache_fingerprint(self, context: PipelineContext, state: PipelineState) -> str:
        reviewer = self.agents.get("quality_reviewer") if self.agents is not None else None
        return state_attrs_stage_cache_fingerprint(
            context,
            state,
            stage_name=self.name,
            input_attrs=STAGE_INPUT_ATTRS[self.name],
            extra={
                "narrative_policy_version": NARRATIVE_POLICY_VERSION,
                "quality_reviewer": getattr(reviewer, "name", None),
            },
        )

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        policy = script_narrative_policy(context.settings)
        if policy.enabled:
            _narrative_progress(
                context,
                "Narrative review: checking story clarity, evidence, and forward momentum.",
                action="reviewing narrative",
                subject="initial script",
            )
        report, narrative_review = self._quality_report(context, state, policy_enabled=policy.enabled)
        _narrative_review_progress(context, narrative_review, label="Initial narrative review")
        narrative_artifact: dict[str, Any] = {
            "policy": {
                "version": NARRATIVE_POLICY_VERSION,
                "enabled": policy.enabled,
                "rewrite_attempts": policy.rewrite_attempts,
                "block_on_unresolved": policy.block_on_unresolved,
            },
            "initial": narrative_review,
        }
        working = state
        rewrite_attempts = min(self.max_rewrite_attempts, policy.rewrite_attempts)
        rewrite_outcomes: list[dict[str, Any]] = []
        for attempt in range(1, rewrite_attempts + 1):
            if (
                working.script is None
                or report.get("status") not in {"revise", "blocked"}
                or not _should_attempt_agent_rewrite(report)
                or not _narrative_rewrite_is_available(narrative_review)
            ):
                break
            target_segment_ids = _repair_segment_ids(report, working.script)
            _narrative_progress(
                context,
                f"Narrative repair {attempt}/{rewrite_attempts}: rewriting {len(target_segment_ids)} weak scene(s).",
                action="rewriting narrative",
                subject=", ".join(target_segment_ids) or "script",
                progress=f"{attempt}/{rewrite_attempts}",
            )
            rewritten, diagnostic = self._rewrite_script(context, working, report)
            if rewritten is None:
                rewrite_outcomes.append({"attempt": attempt, "accepted": False, "diagnostic": diagnostic})
                _narrative_progress(
                    context,
                    f"Narrative repair {attempt}/{rewrite_attempts} could not be applied.",
                    action="narrative repair",
                    subject="repair unavailable",
                    progress=f"{attempt}/{rewrite_attempts}",
                )
                break
            candidate_state = working.with_script(rewritten)
            candidate_report, candidate_narrative_review = self._quality_report(
                context,
                candidate_state,
                policy_enabled=policy.enabled,
            )
            narrative_artifact[f"candidate_{attempt}"] = candidate_narrative_review
            _narrative_review_progress(
                context,
                candidate_narrative_review,
                label=f"Narrative review after repair {attempt}/{rewrite_attempts}",
            )
            accepted = script_quality_improved(candidate_report, report) and (
                not policy.requires_approved_rewrite
                or (
                    candidate_report.get("status") == "approved"
                    and _narrative_review_is_approved(candidate_report)
                )
            )
            rewrite_outcomes.append(
                {
                    "attempt": attempt,
                    "accepted": accepted,
                    "candidate_status": candidate_report.get("status"),
                    "candidate_script_score": candidate_report.get("script_score"),
                }
            )
            if accepted:
                working = candidate_state
                report = candidate_report
                narrative_review = candidate_narrative_review
                if _narrative_review_is_approved(report):
                    break
            elif policy.requires_approved_rewrite:
                report = _failed_rewrite_report(report, candidate_report, strict=True)
                break

        if rewrite_outcomes:
            report = {
                **report,
                "rewrite": {
                    "accepted": any(item["accepted"] for item in rewrite_outcomes),
                    "source": "scene_writer_script_quality_rewrite",
                    "attempts": rewrite_outcomes,
                },
            }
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

        if policy.requires_approved_rewrite and not _narrative_review_is_approved(report):
            report = _block_unresolved_narrative_review(report)
        elif policy.releases_narrative_advisory:
            report = _release_narrative_advisory(report)

        if policy.enabled:
            if isinstance(report.get("narrative_advisory"), dict):
                _narrative_progress(
                    context,
                    "Narrative feedback remains advisory after automatic repairs; continuing planning.",
                    action="narrative advisory",
                    subject="continuing",
                )
            elif _narrative_review_is_approved(report):
                _narrative_progress(
                    context,
                    "Narrative review approved.",
                    action="narrative approved",
                    subject="script",
                )

        if working.script is not None:
            working = working.with_script(_with_script_quality_metadata(working.script, report))
        context.manifests.write_json(context.cache.plan_artifact("script-quality"), report)
        narrative_artifact["final"] = report.get("narrative_review", narrative_review)
        context.manifests.write_json(
            context.cache.plan_artifact("script-narrative-review"), narrative_artifact
        )
        return (
            working.with_artifact("script_quality", report)
            .with_artifact("script_narrative_review", narrative_artifact)
        )

    def _quality_report(
        self,
        context: PipelineContext,
        state: PipelineState,
        *,
        policy_enabled: bool,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        report = build_script_quality_report(context, state)
        narrative_review = self._narrative_review(context, state) if policy_enabled else _disabled_review()
        return _merge_narrative_review(report, narrative_review, script=state.script), narrative_review

    def _narrative_review(self, context: PipelineContext, state: PipelineState) -> dict[str, Any]:
        empty = {
            "used": False,
            "status": "blocked",
            "reason": "quality_reviewer_not_configured",
            "findings": (),
            "scores": {},
        }
        if self.agents is None or self.agents.get("quality_reviewer") is None:
            return empty
        result: AgentResult | None = None
        try:
            result = run_agent_with_timeout(
                self.agents.get("quality_reviewer"),  # type: ignore[arg-type]
                AgentInput(
                    role="quality_reviewer",
                    creative_brief=creative_brief_for_role(context, state, "quality_reviewer"),
                    task=(
                        "Review this planned script only. Decide whether it feels like an immersive, "
                        "source-grounded historical story rather than a research report."
                    ),
                    context={
                        "review_scope": "script_narrative",
                        "episode": state.episode,
                        "retention": state.retention,
                        "editorial": state.editorial,
                        "script": _script_payload(state.script),
                        "research": research_briefing(state.research),
                        "research_packet": evidence_packet_for_role(
                            state.research, "quality_reviewer"
                        ),
                        "settings": context.settings,
                    },
                    constraints=(
                        "judge spoken narration, not source_notes or claim metadata",
                        "approve only when the viewer is placed inside documented pressure through "
                        "people or a collective, a concrete situation, a proof object, a choice or "
                        "consequence, and a forward turn",
                        "flag report/process language such as 'the supplied research packet', "
                        "'this episode cannot honestly', 'we should be precise', or 'the sources do not permit'",
                        "do not demand invented eyewitness testimony, dialogue, private thoughts, "
                        "motives, or unsupported sensory detail",
                        "use editorial findings with segment IDs whenever possible",
                    ),
                ),
                timeout_sec=agent_timeout_sec(context.settings),
            )
            intent = validated_intent(result, role="quality_reviewer", required_keys=("status", "reason"))
            findings = intent.get("findings") if isinstance(intent.get("findings"), list) else []
            return {
                "used": True,
                "status": str(intent["status"]),
                "reason": str(intent["reason"]),
                "findings": tuple(item for item in findings if isinstance(item, dict)),
                "scores": {
                    key: intent[key]
                    for key in ("story_score", "publishability_score")
                    if intent.get(key) is not None
                },
            }
        except (AgentContractError, TimeoutError, ValueError) as exc:
            return {
                **empty,
                "used": True,
                "reason": "quality_reviewer_failure",
                "diagnostic": (
                    agent_failure_diagnostic(
                        result,
                        role="quality_reviewer",
                        source="script_narrative_reviewer",
                        error=exc,
                        stage=self.name,
                        fallback="block script narrative review",
                    )
                    if result is not None
                    else {
                        "role": "quality_reviewer",
                        "source": "script_narrative_reviewer",
                        "stage": self.name,
                        "error": str(exc),
                        "fallback": "block script narrative review",
                    }
                ),
            }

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
                        # This is a segment-level repair, not a request to regenerate the
                        # whole script.  Downstream instruction compliance must therefore
                        # not require the opening hook in a replacement for a later segment.
                        "script_repair_scope": "targeted_segments",
                        "first_segment_id": state.script.segments[0].segment_id,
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
                        "write only audience-facing historical narration: never mention supplied material, "
                        "research packets, evidence packets, source availability, writer choices, historical "
                        "storytelling, the script, this episode, or what a narrator should or should not invent",
                        "express uncertainty through the surviving historical record itself, not through an "
                        "explanation of Obify's research or writing process",
                        "preserve source_ids, claim_ids, and source_notes for factual segments",
                        "keep claim/source IDs out of spoken narration",
                        "do not invent fake named historical characters; pivot from any composite back to sourced evidence",
                        "preserve useful Retention Director guidance when it still fits the repaired segments",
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


def _disabled_review() -> dict[str, Any]:
    return {
        "used": False,
        "status": "not_enabled",
        "reason": "script_narrative_policy_not_enabled",
        "findings": (),
        "scores": {},
    }


def _narrative_progress(
    context: PipelineContext,
    message: str,
    *,
    action: str,
    subject: str,
    progress: str | None = None,
    detail: str | None = None,
) -> None:
    """Expose narrative review work in the live pipeline display and event log."""

    if context.progress is None:
        return
    context.progress.emit(
        progress_event(
            "stage_message",
            message,
            stage="story",
            metadata={
                "action": action,
                "subject": subject,
                "progress": progress,
                "detail": detail,
            },
        )
    )


def _narrative_review_progress(
    context: PipelineContext, review: dict[str, Any], *, label: str
) -> None:
    status = str(review.get("status") or "not_enabled")
    reason = str(review.get("reason") or "")
    _narrative_progress(
        context,
        f"{label}: {status}. {reason}".strip(),
        action="narrative review",
        subject=status,
        detail=reason or None,
    )
    findings = review.get("findings") if isinstance(review.get("findings"), tuple) else ()
    for index, finding in enumerate(findings, start=1):
        scene = str(finding.get("scene_id") or finding.get("artifact_id") or "script")
        message = str(finding.get("message") or "Narrative issue detected.").strip()
        _narrative_progress(
            context,
            f"Narrative issue {index}/{len(findings)} in {scene}: {message}",
            action="narrative issue",
            subject=scene,
            progress=f"{index}/{len(findings)}",
            detail=str(finding.get("fix_hint") or "").strip() or None,
        )


def _narrative_rewrite_is_available(review: dict[str, Any]) -> bool:
    """Do not spend a rewrite attempt when the strict reviewer is unavailable."""

    return str(review.get("reason") or "") not in {
        "quality_reviewer_not_configured",
        "quality_reviewer_failure",
    }


def _merge_narrative_review(
    report: dict[str, Any], review: dict[str, Any], *, script: ScriptPlan
) -> dict[str, Any]:
    status = str(review.get("status") or "not_enabled")
    merged = {**report, "narrative_review": review}
    if status in {"approved", "not_enabled"}:
        return merged

    findings = list(merged.get("findings") or ())
    review_findings = review.get("findings") if isinstance(review.get("findings"), tuple) else ()
    segment_ids = {segment.segment_id for segment in script.segments}
    scene_to_segment = {segment.scene_id: segment.segment_id for segment in script.segments}
    for item in review_findings:
        severity = "error" if status == "blocked" else "warning"
        findings.append(
            {
                "severity": severity,
                "code": "narrative_story_review",
                "category": "script",
                "message": str(item.get("message") or "Narrative story-review issue.").strip(),
                "fix_hint": str(
                    item.get("fix_hint")
                    or "Rewrite this as a concrete, source-grounded historical turn."
                ).strip(),
                **_narrative_finding_segment_reference(
                    item,
                    segment_ids=segment_ids,
                    scene_to_segment=scene_to_segment,
                ),
            }
        )
    if not review_findings:
        findings.append(
            {
                "severity": "error" if status == "blocked" else "warning",
                "code": "narrative_story_review",
                "category": "script",
                "message": str(review.get("reason") or "Narrative story review did not approve."),
                "fix_hint": "Rewrite the narration as a lived, evidence-backed story.",
            }
        )
    merged["findings"] = findings
    merged["warning_count"] = sum(item.get("severity") == "warning" for item in findings)
    merged["error_count"] = sum(item.get("severity") == "error" for item in findings)
    merged["script_score"] = max(
        0.0,
        round(1.0 - merged["error_count"] * 0.25 - merged["warning_count"] * 0.1, 3),
    )
    merged["status"] = "blocked" if merged["error_count"] else "revise"
    merged["summary"] = (
        "Script narrative review found report-like writing that must be repaired."
    )
    merged["next_action"] = "Rewrite the script before continuing to scene planning."
    return merged


def _narrative_finding_segment_reference(
    finding: dict[str, Any],
    *,
    segment_ids: set[str],
    scene_to_segment: dict[str, str],
) -> dict[str, str]:
    """Translate a review finding into the ScriptPlan's repair identifier."""

    artifact_id = str(finding.get("artifact_id") or "")
    if artifact_id in segment_ids:
        return {"segment_id": artifact_id}
    scene_id = str(finding.get("scene_id") or "")
    if scene_id in scene_to_segment:
        return {"segment_id": scene_to_segment[scene_id]}
    return {}


def _narrative_review_is_approved(report: dict[str, Any]) -> bool:
    review = report.get("narrative_review")
    if not isinstance(review, dict):
        return False
    if review.get("status") != "approved":
        return False
    return not any(
        item.get("code") == "report_process_language" and item.get("severity") == "error"
        for item in report.get("findings", ())
        if isinstance(item, dict)
    )


def _failed_rewrite_report(
    original: dict[str, Any], candidate: dict[str, Any], *, strict: bool
) -> dict[str, Any]:
    report = {
        **original,
        "rewrite": {
            "accepted": False,
            "reason": "rewrite_did_not_improve_quality_report",
            "candidate_status": candidate.get("status"),
            "candidate_script_score": candidate.get("script_score"),
        },
    }
    if not strict:
        return report
    findings = list(report.get("findings") or ())
    findings.append(
        {
            "severity": "error",
            "code": "narrative_rewrite_failed",
            "category": "script",
            "message": "The one allowed story-first rewrite did not produce an approved narrative.",
            "fix_hint": "Inspect script-narrative-review.json and rerun planning after correcting the episode direction.",
        }
    )
    return {
        **report,
        "status": "blocked",
        "findings": findings,
        "error_count": sum(item.get("severity") == "error" for item in findings),
        "warning_count": sum(item.get("severity") == "warning" for item in findings),
        "summary": "Script narrative review remains unresolved after its one automatic rewrite.",
        "next_action": "Fix the story direction and rerun planning.",
    }


def _block_unresolved_narrative_review(report: dict[str, Any]) -> dict[str, Any]:
    if report.get("status") == "blocked":
        return report
    findings = list(report.get("findings") or ())
    findings.append(
        {
            "severity": "error",
            "code": "narrative_review_required",
            "category": "script",
            "message": "Immersive third-person narrative review did not approve this script.",
            "fix_hint": "Resolve the story-review findings before voiceover or media planning.",
        }
    )
    return {
        **report,
        "status": "blocked",
        "findings": findings,
        "error_count": sum(item.get("severity") == "error" for item in findings),
        "warning_count": sum(item.get("severity") == "warning" for item in findings),
        "summary": "Script cannot continue until immersive narrative review is approved.",
        "next_action": "Fix the story direction and rerun planning.",
    }


_NARRATIVE_ONLY_CODES = {
    "narrative_story_review",
    "narrative_rewrite_failed",
    "narrative_review_required",
    "report_process_language",
}


def _release_narrative_advisory(report: dict[str, Any]) -> dict[str, Any]:
    """Keep subjective story feedback visible without treating it as a production veto."""

    findings = [item for item in report.get("findings", ()) if isinstance(item, dict)]
    non_narrative_errors = [
        item
        for item in findings
        if item.get("severity") == "error" and item.get("code") not in _NARRATIVE_ONLY_CODES
    ]
    if non_narrative_errors:
        return report
    narrative_review = report.get("narrative_review")
    if report.get("status") == "approved" and _narrative_review_is_approved(report):
        return report
    return {
        **report,
        "status": "approved",
        "summary": "Narrative review remains advisory after two automatic story repairs.",
        "next_action": "Continue planning; review narrative feedback in the normal creator review.",
        "narrative_advisory": {
            "status": "warn",
            "reason": (
                narrative_review.get("reason")
                if isinstance(narrative_review, dict)
                else "Narrative review was not approved."
            ),
            "findings": [
                item for item in findings if item.get("code") in _NARRATIVE_ONLY_CODES
            ],
        },
    }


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
