from __future__ import annotations

import re
from typing import Any, Literal

from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState


ScriptQualityStatus = Literal["approved", "revise", "blocked"]


WEAK_OPENING_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pattern, flags=re.IGNORECASE)
    for pattern in (
        r"^\s*(in this video|today we|welcome back|let'?s (talk about|explore|dive into))\b",
        r"^\s*(this is (a|the) story of|this video is about)\b",
        r"^\s*(throughout history|since the beginning of time)\b",
    )
)


def build_script_quality_report(context: PipelineContext, state: PipelineState) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    script = state.script
    target_duration = _target_duration(context, state)

    if script is None:
        _finding(findings, "error", "script_missing", "Script plan is missing.", "Rerun `obify plan`.")
        return _report("blocked", findings, target_duration=target_duration, script_duration=0.0, segment_count=0)
    if not script.segments:
        _finding(
            findings,
            "error",
            "script_empty",
            "Script has no narration segments.",
            "Ask Scene Writer to produce spoken narration before continuing.",
        )
        return _report("blocked", findings, target_duration=target_duration, script_duration=0.0, segment_count=0)

    script_duration = _script_duration_sec(state)
    _duration_findings(findings, target_duration=target_duration, script_duration=script_duration)
    _opening_findings(findings, state)
    _closing_findings(findings, state)
    _retention_shape_findings(findings, state)
    _segment_findings(findings, state)
    _research_findings(findings, state)

    status: ScriptQualityStatus = "approved"
    if any(item["severity"] == "error" for item in findings):
        status = "blocked"
    elif findings:
        status = "revise"
    return _report(
        status,
        findings,
        target_duration=target_duration,
        script_duration=script_duration,
        segment_count=len(script.segments),
    )


def script_quality_rank(report: dict[str, Any]) -> tuple[int, float, int, int]:
    status_rank = {"blocked": 0, "revise": 1, "approved": 2}.get(str(report.get("status")), 0)
    findings = report.get("findings") if isinstance(report.get("findings"), list) else []
    errors = sum(1 for item in findings if isinstance(item, dict) and item.get("severity") == "error")
    warnings = sum(1 for item in findings if isinstance(item, dict) and item.get("severity") == "warning")
    score = float(report.get("script_score") or 0.0)
    return (status_rank, score, -errors, -warnings)


def script_quality_improved(candidate: dict[str, Any], original: dict[str, Any]) -> bool:
    return script_quality_rank(candidate) > script_quality_rank(original)


def _report(
    status: ScriptQualityStatus,
    findings: list[dict[str, Any]],
    *,
    target_duration: float,
    script_duration: float,
    segment_count: int,
) -> dict[str, Any]:
    error_count = sum(1 for item in findings if item["severity"] == "error")
    warning_count = sum(1 for item in findings if item["severity"] == "warning")
    score = max(0.0, round(1.0 - error_count * 0.25 - warning_count * 0.1, 3))
    return {
        "status": status,
        "summary": _summary(status),
        "script_score": score,
        "target_duration_sec": target_duration,
        "script_duration_sec": script_duration,
        "duration_ratio": round(script_duration / target_duration, 3) if target_duration and script_duration else None,
        "segment_count": segment_count,
        "error_count": error_count,
        "warning_count": warning_count,
        "findings": findings,
        "next_action": _next_action(status),
    }


def _opening_findings(findings: list[dict[str, Any]], state: PipelineState) -> None:
    assert state.script is not None
    first = state.script.segments[0]
    text = _clean(first.text)
    if _word_count(text) < 8:
        _finding(
            findings,
            "warning",
            "weak_opening",
            "Opening narration is very short.",
            "Start with a clear spoken hook that creates curiosity before background context.",
            segment_id=first.segment_id,
        )
    if any(pattern.search(text) for pattern in WEAK_OPENING_PATTERNS):
        _finding(
            findings,
            "warning",
            "generic_opening",
            "Opening uses a generic YouTube intro pattern.",
            "Open with the specific tension, image, decision, or contradiction that makes this episode worth watching.",
            segment_id=first.segment_id,
        )
    if state.retention is not None and state.retention.opening_hook:
        overlap = _token_overlap(text, state.retention.opening_hook)
        if overlap < 2:
            _finding(
                findings,
                "warning",
                "retention_hook_mismatch",
                "Opening narration does not strongly reflect the Retention Director hook.",
                "Rewrite the first segment so the spoken opening pays off the planned viewer question.",
                segment_id=first.segment_id,
            )


def _closing_findings(findings: list[dict[str, Any]], state: PipelineState) -> None:
    assert state.script is not None
    last = state.script.segments[-1]
    if _word_count(_clean(last.text)) < 8:
        _finding(
            findings,
            "warning",
            "thin_payoff",
            "Final narration is too thin to create a satisfying ending.",
            "End with a clear consequence, reframe, callback, or emotional answer.",
            segment_id=last.segment_id,
        )
    if state.retention is None or not state.retention.closing_payoff:
        return
    if _token_overlap(last.text, state.retention.closing_payoff) < 2:
        _finding(
            findings,
            "warning",
            "closing_payoff_mismatch",
            "Final narration does not clearly land the Retention Director payoff.",
            "End with the promised reframe, consequence, or emotional answer.",
            segment_id=last.segment_id,
        )


def _retention_shape_findings(findings: list[dict[str, Any]], state: PipelineState) -> None:
    assert state.script is not None
    if state.retention is None:
        return
    script_retention = state.script.metadata.get("retention") if isinstance(state.script.metadata, dict) else None
    if not isinstance(script_retention, dict):
        return
    segments = state.script.segments
    first_metadata = segments[0].metadata or {}
    first_role = _clean(first_metadata.get("retention_role")).lower()
    if first_role and not _is_opening_role(first_role):
        _finding(
            findings,
            "warning",
            "opening_role_mismatch",
            f"Opening segment is marked as '{first_role}' instead of a hook/opening role.",
            "Make the first spoken segment carry the planned hook before exposition begins.",
            segment_id=segments[0].segment_id,
        )
    if len(segments) >= 3 and not any(_clean(segment.metadata.get("transition_hook")) for segment in segments[:-1]):
        _finding(
            findings,
            "warning",
            "missing_transition_hooks",
            "Script segments do not carry transition hooks.",
            "Give each middle segment a forward pull so the viewer has a reason to stay into the next beat.",
        )
    if not any(_clean(segment.metadata.get("viewer_question")) for segment in segments[: min(3, len(segments))]):
        _finding(
            findings,
            "warning",
            "missing_viewer_question",
            "The opening stretch does not carry a viewer question.",
            "Attach the central curiosity question to the first scene or first few segments.",
            segment_id=segments[0].segment_id,
        )


def _segment_findings(findings: list[dict[str, Any]], state: PipelineState) -> None:
    assert state.script is not None
    segments = state.script.segments
    missing_visuals = [segment.segment_id for segment in segments if not str(segment.metadata.get("visual_anchor") or "").strip()]
    if missing_visuals:
        _finding(
            findings,
            "warning",
            "missing_visual_anchor",
            f"{len(missing_visuals)} script segment(s) are missing visual anchors.",
            "Each segment should give Visual Director a concrete visual idea.",
            segment_id=missing_visuals[0],
        )
    evidence_leaks = [segment.segment_id for segment in segments if _contains_spoken_evidence_id(segment.text)]
    if evidence_leaks:
        _finding(
            findings,
            "error",
            "spoken_evidence_id",
            "Claim/source IDs leaked into spoken narration.",
            "Keep claim_ids and source_ids in metadata only, never inside narration.",
            segment_id=evidence_leaks[0],
        )
    duplicate_segments = [
        current.segment_id
        for previous, current in zip(segments, segments[1:])
        if _normalize(previous.text) == _normalize(current.text)
    ]
    if duplicate_segments:
        _finding(
            findings,
            "warning",
            "duplicate_segment",
            "Adjacent narration segments repeat the same text.",
            "Remove duplicate narration before voiceover generation.",
            segment_id=duplicate_segments[0],
        )
    repeated_starts = _repeated_segment_starts(segments)
    if repeated_starts:
        _finding(
            findings,
            "warning",
            "repetitive_rhythm",
            f"Several segments begin the same way: '{repeated_starts[0]}'.",
            "Vary sentence openings so the narration does not feel templated.",
        )


def _research_findings(findings: list[dict[str, Any]], state: PipelineState) -> None:
    if not _research_required(state):
        return
    if state.research is None or not state.research.sources:
        return
    assert state.script is not None
    evidenced = [
        segment
        for segment in state.script.segments
        if segment.metadata.get("claim_ids") or segment.metadata.get("source_ids") or segment.metadata.get("source_notes")
    ]
    if not evidenced:
        _finding(
            findings,
            "warning",
            "research_not_used",
            "Research exists, but no script segment carries source or claim metadata.",
            "Rewrite factual narration so evidence stays attached to the relevant segments.",
        )


def _duration_findings(findings: list[dict[str, Any]], *, target_duration: float, script_duration: float) -> None:
    if target_duration <= 0 or script_duration <= 0:
        return
    ratio = script_duration / target_duration
    if ratio < 0.85:
        _finding(
            findings,
            "warning",
            "duration_short",
            f"Script is short for the target ({script_duration:.1f}s planned vs {target_duration:.1f}s target).",
            "Expand narration with evidence, stakes, examples, and sharper turns.",
        )
    elif ratio > 1.15:
        _finding(
            findings,
            "warning",
            "duration_long",
            f"Script is long for the target ({script_duration:.1f}s planned vs {target_duration:.1f}s target).",
            "Tighten repeated context and keep only turns that advance the viewer question.",
        )


def _finding(
    findings: list[dict[str, Any]],
    severity: Literal["warning", "error"],
    code: str,
    message: str,
    fix_hint: str,
    *,
    segment_id: str | None = None,
) -> None:
    item: dict[str, Any] = {
        "severity": severity,
        "code": code,
        "category": "script",
        "message": message,
        "fix_hint": fix_hint,
    }
    if segment_id:
        item["segment_id"] = segment_id
    findings.append(item)


def _target_duration(context: PipelineContext, state: PipelineState) -> float:
    if state.episode and state.episode.target_duration_sec:
        return float(state.episode.target_duration_sec)
    if state.production_brief and state.production_brief.target_duration_sec:
        return float(state.production_brief.target_duration_sec)
    value = context.settings.get("target_duration_sec")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str) and value.strip():
        try:
            return float(value)
        except ValueError:
            return 0.0
    return 0.0


def _script_duration_sec(state: PipelineState) -> float:
    if state.script is None:
        return 0.0
    return round(sum(float(segment.estimated_duration_sec or _estimate_duration(segment.text)) for segment in state.script.segments), 2)


def _estimate_duration(text: str) -> float:
    return max(3.0, round(_word_count(text) / 2.6, 2))


def _research_required(state: PipelineState) -> bool:
    return bool(state.production_brief and state.production_brief.research_need and state.production_brief.research_need != "none")


def _contains_spoken_evidence_id(text: str) -> bool:
    return bool(re.search(r"(?:\[|\b)(?:claim|source)[-_][A-Za-z0-9_-]+(?:\]|\b)", text, flags=re.IGNORECASE))


def _is_opening_role(role: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]+", "_", role.lower()).strip("_")
    if normalized in {
        "hook",
        "cold_open",
        "opening",
        "opening_hook",
        "attention_hook",
        "pattern_interrupt",
        "open_loop",
        "pattern_interrupt_and_open_loop",
        "viewer_question",
        "curiosity_gap",
    }:
        return True
    tokens = set(normalized.split("_"))
    return bool(tokens & {"hook", "opening"}) or "open_loop" in normalized or "pattern_interrupt" in normalized


def _repeated_segment_starts(segments) -> tuple[str, ...]:
    counts: dict[str, int] = {}
    for segment in segments:
        words = _clean(segment.text).split()
        if len(words) < 6:
            continue
        key = " ".join(words[:3]).lower()
        counts[key] = counts.get(key, 0) + 1
    return tuple(key for key, count in counts.items() if count >= 3)


def _token_overlap(left: object, right: object) -> int:
    return len(_tokens(left) & _tokens(right))


def _tokens(value: object) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9]+", str(value or "").lower())
        if len(token) > 3
        and token
        not in {
            "this",
            "that",
            "with",
            "from",
            "into",
            "when",
            "where",
            "what",
            "have",
            "will",
            "your",
            "their",
            "they",
            "them",
            "about",
        }
    }


def _word_count(text: str) -> int:
    return len(re.findall(r"\b[\w']+\b", text))


def _clean(text: object) -> str:
    return " ".join(str(text or "").split()).strip()


def _normalize(text: object) -> str:
    return _clean(text).lower()


def _summary(status: ScriptQualityStatus) -> str:
    if status == "approved":
        return "Script is ready for scene, voiceover, and media planning."
    if status == "revise":
        return "Script is usable but should be improved before production assets are generated."
    return "Script is missing or has blocking quality issues."


def _next_action(status: ScriptQualityStatus) -> str:
    if status == "approved":
        return "Continue to scene planning."
    if status == "revise":
        return "Rewrite weak script areas, then rerun planning."
    return "Regenerate the script before continuing."
