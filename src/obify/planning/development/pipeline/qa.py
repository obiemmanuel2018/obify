from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from obify.core.settings import PlanningSettings
from obify.planning.development.validation.normalizer import normalize_developed_script_budgets
from obify.planning.development.validation.validator import (
    validate_developed_script,
    validate_rendered_script,
)
from obify.planning.development.agents.visual_director.constraints import visual_pacing_contract
from obify.planning.development.pipeline.context import DevelopmentChainContext
from obify.planning.development.models import DevelopedScript


@dataclass(frozen=True)
class ChainQAReport:
    ok: bool
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    recommendations: tuple[str, ...] = ()
    repair_attempts: tuple[dict[str, Any], ...] = field(default_factory=tuple)


def run_chain_qa(
    context: DevelopmentChainContext,
    settings: PlanningSettings,
) -> ChainQAReport:
    errors: list[str] = []
    warnings: list[str] = []
    recommendations: list[str] = []

    script = context.developed_script
    if script is None:
        errors.append("No DevelopedScript was assembled.")
    else:
        errors.extend(validate_developed_script(script, settings=settings))
        errors.extend(validate_rendered_script(script, request=context.request, settings=settings))
        errors.extend(_agent_placeholder_errors(script))
        warnings.extend(_title_warnings(script))
        warnings.extend(_character_warnings(script))
        warnings.extend(_timing_warnings(script))
        contract_warnings, contract_recommendations = _agent_contract_feedback(script)
        warnings.extend(contract_warnings)
        recommendations.extend(contract_recommendations)
        pacing_warnings, pacing_recommendations = _pacing_feedback(script, settings)
        warnings.extend(pacing_warnings)
        recommendations.extend(pacing_recommendations)
        duration_warnings, duration_recommendations = _duration_feedback(script)
        warnings.extend(duration_warnings)
        recommendations.extend(duration_recommendations)

    missing = _missing_required_artifacts(context)
    errors.extend(f"missing development artifact: {stage}" for stage in missing)

    return ChainQAReport(
        ok=not errors,
        errors=tuple(errors),
        warnings=tuple(warnings),
        recommendations=tuple(dict.fromkeys(recommendations)),
    )


def attempt_deterministic_repair(
    context: DevelopmentChainContext,
    settings: PlanningSettings,
    report: ChainQAReport,
) -> tuple[DevelopmentChainContext, ChainQAReport]:
    script = context.developed_script
    if script is None:
        attempt = {
            "kind": "deterministic_repair",
            "status": "skipped",
            "reason": "No DevelopedScript exists to repair.",
        }
        return context, _with_repair_attempt(report, attempt)

    repaired = normalize_developed_script_budgets(script, settings=settings)
    if repaired == script:
        attempt = {
            "kind": "deterministic_repair",
            "status": "no_change",
            "reason": "No deterministic repair was available for the reported issues.",
        }
        return context, _with_repair_attempt(report, attempt)

    repaired_context = context.with_script(repaired)
    repaired_report = run_chain_qa(repaired_context, settings)
    attempt = {
        "kind": "deterministic_repair",
        "status": "revalidated",
        "changed": True,
        "remaining_errors": list(repaired_report.errors),
    }
    return repaired_context, _with_repair_attempt(repaired_report, attempt)


def qa_report_payload(report: ChainQAReport) -> dict[str, Any]:
    return {
        "ok": report.ok,
        "errors": list(report.errors),
        "warnings": list(report.warnings),
        "recommendations": list(report.recommendations),
        "repair_attempts": list(report.repair_attempts),
    }


def _with_repair_attempt(report: ChainQAReport, attempt: dict[str, Any]) -> ChainQAReport:
    return ChainQAReport(
        ok=report.ok,
        errors=report.errors,
        warnings=report.warnings,
        recommendations=report.recommendations,
        repair_attempts=(*report.repair_attempts, attempt),
    )


def _timing_warnings(script: DevelopedScript) -> list[str]:
    warnings: list[str] = []
    for scene in script.scenes:
        if scene.timing_risk:
            warnings.append(f"{scene.id} timing risk: {scene.timing_risk}")
        if scene.voiceover and not scene.duration:
            warnings.append(f"{scene.id} has voiceover but no duration_target from Scene Writer.")
        if len(scene.visual_clips) > 1:
            for index, clip in enumerate(scene.visual_clips, start=1):
                if clip.duration:
                    warnings.append(
                        f"{scene.id} visual clip {index} uses unsupported duration timing; use anchor"
                    )
                if not clip.anchor:
                    warnings.append(
                        f"{scene.id} visual clip {index} may drift without anchor"
                    )
    return warnings


def _agent_contract_feedback(script: DevelopedScript) -> tuple[list[str], list[str]]:
    warnings: list[str] = []
    recommendations: list[str] = []
    producer = script.development_brief.get("producer")
    if isinstance(producer, dict):
        target_words = producer.get("target_word_count")
        target_duration = producer.get("target_duration")
        if isinstance(target_words, int) and target_words > 0 and not _non_empty_string(target_duration):
            warnings.append("producer provided target_word_count but no target_duration.")
            recommendations.append("Producer: provide target_duration and target_word_count together for ready stories.")
    for character in script.characters:
        if _has_unstable_text(character.id):
            warnings.append(f"{character.id} has unstable character id punctuation/encoding.")
            recommendations.append("Normalize character ids to stable ASCII-safe names before character registry generation.")
    for scene in script.scenes:
        for index, clip in enumerate(scene.visual_clips, start=1):
            prompt = clip.prompt or ""
            if _looks_like_text_in_image_prompt(prompt):
                warnings.append(f"{scene.id} visual clip {index} asks image generation to render readable text.")
                recommendations.append(
                    f"{scene.id}: Move typography/scripture/title text to renderer-controlled overlays; keep still prompts visual-only."
                )
            selected_media = (clip.type or "").strip().lower()
            ideal_media = (clip.ideal_media_type or "").strip().lower()
            if ideal_media and selected_media and ideal_media != selected_media and not _non_empty_string(clip.selection_reason):
                warnings.append(
                    f"{scene.id} visual clip {index} downgrades ideal_media_type {ideal_media!r} "
                    f"to type {selected_media!r} without selection_reason."
                )
                recommendations.append(
                    f"{scene.id}: Explain the media downgrade or choose the ideal media type for visual clip {index}."
                )
    return warnings, recommendations


def _agent_placeholder_errors(script: DevelopedScript) -> list[str]:
    markers = (
        "agent_decision_required",
        "agent_interpretation_required",
        "agent_visual_interpretation_required",
    )
    errors: list[str] = []
    for marker in markers:
        if _contains_marker(script.development_brief, marker):
            errors.append(f"agent placeholder reached development brief: {marker}")
        if _contains_marker(script.creative_treatment, marker):
            errors.append(f"agent placeholder reached creative treatment: {marker}")
    for scene in script.scenes:
        values = (
            scene.title,
            scene.voiceover,
            scene.voiceover_direction,
            scene.visual,
            scene.motion,
            scene.sfx,
            scene.notes,
        )
        for marker in markers:
            if any(marker in value for value in values if isinstance(value, str)):
                errors.append(f"{scene.id} contains unresolved agent placeholder: {marker}")
            for clip in scene.visual_clips:
                clip_values = (clip.prompt, clip.motion, clip.anchor, clip.notes)
                if any(marker in value for value in clip_values if isinstance(value, str)):
                    errors.append(f"{scene.id} visual clip contains unresolved agent placeholder: {marker}")
    return errors


def _contains_marker(value: Any, marker: str) -> bool:
    if isinstance(value, str):
        return marker in value
    if isinstance(value, dict):
        return any(_contains_marker(item, marker) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_contains_marker(item, marker) for item in value)
    return False


def _non_empty_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _has_unstable_text(value: str) -> bool:
    return any(marker in value for marker in ("â", "�", "’", "‘", "“", "”"))


def _looks_like_text_in_image_prompt(value: str) -> bool:
    lowered = value.lower()
    text_markers = (
        "typography",
        "title card",
        "scripture text",
        "serif text",
        "text:",
        "quote:",
        "words:",
    )
    if any(marker in lowered for marker in text_markers):
        return True
    return any(mark in value for mark in ("“", "”", '"')) and any(
        word in lowered for word in ("over", "centered", "card", "parchment", "texture")
    )


def _title_warnings(script: DevelopedScript) -> list[str]:
    if script.title.strip().lower() in {"story", "untitled", "script", "episode"}:
        return ["script title is generic; generate a specific production title before publishing."]
    return []


def _character_warnings(script: DevelopedScript) -> list[str]:
    warnings: list[str] = []
    keys: dict[str, str] = {}
    for character in script.characters:
        key = _tokens(character.id.replace("'s", "s"))
        if key in keys:
            warnings.append(f"duplicate character identity: {keys[key]!r} and {character.id!r}")
        keys[key] = character.id
    for character in script.characters:
        lowered = character.id.lower()
        if any(word in lowered for word in ("jar", "oil", "cruse", "stick", "gate", "house", "synagogue", "palette", "motif")):
            warnings.append(f"{character.id} looks like a prop/place/style, not a character reference.")
    return warnings


def _pacing_feedback(
    script: DevelopedScript,
    settings: PlanningSettings,
) -> tuple[list[str], list[str]]:
    warnings: list[str] = []
    recommendations: list[str] = []
    contract = visual_pacing_contract(
        content_mode=_frontmatter_string(script, "content_mode"),
        format_profile=_frontmatter_string(script, "format_profile"),
    )
    max_clips = settings.development.budgets.still_clips_per_scene.count
    max_clips = None if max_clips < 0 else max_clips
    for scene in script.scenes:
        voiceover = scene.voiceover or ""
        word_count = len(voiceover.split())
        scene_duration_sec = _duration_seconds(scene.duration) or _estimated_voiceover_seconds(word_count)
        expected_beats = _expected_visual_beats(
            word_count=word_count,
            duration_sec=scene_duration_sec,
            contract=contract,
            max_clips=max_clips,
        )
        if len(scene.visual_clips) > 1 and word_count < 14:
            warnings.append(f"{scene.id} short voiceover may not support multiple visual clips.")
            recommendations.append(f"{scene.id}: Use one strong visual or add clearer narration anchors.")
        if (
            expected_beats > 1
            and len(scene.visual_clips) <= 1
            and not _single_clip_can_hold(scene, contract)
        ):
            warnings.append(
                f"{scene.id} has {len(scene.visual_clips)} visual clip for about "
                f"{round(scene_duration_sec, 1)}s/{word_count} words; {contract['profile']} pacing expects roughly "
                f"{expected_beats} distinct visual beats."
            )
            recommendations.append(
                f"{scene.id}: Add anchored visual beats every {contract['max_seconds_per_beat']}s or "
                f"{contract['max_words_per_beat']} words, unless this is an evidence hold."
            )
        for index, clip in enumerate(scene.visual_clips, start=1):
            anchor = (clip.anchor or "").strip()
            if not anchor:
                warnings.append(f"{scene.id} visual clip {index} has no anchor.")
                recommendations.append(f"{scene.id}: Add a concrete voiceover phrase anchor for visual clip {index}.")
            elif voiceover and not _anchor_supported(anchor, voiceover):
                warnings.append(f"{scene.id} visual clip {index} anchor may not appear in the narration: {anchor}")
                recommendations.append(f"{scene.id}: Use an exact phrase from the scene voiceover for visual clip {index}.")
    return warnings, recommendations


def _frontmatter_string(script: DevelopedScript, key: str) -> str | None:
    value = script.frontmatter.get(key)
    return value if isinstance(value, str) and value.strip() else None


def _duration_seconds(value: str | None) -> float | None:
    if not value:
        return None
    normalized = value.strip().lower()
    if normalized.endswith("sec"):
        normalized = normalized[:-3]
    elif normalized.endswith("secs"):
        normalized = normalized[:-4]
    elif normalized.endswith("seconds"):
        normalized = normalized[:-7]
    elif normalized.endswith("s"):
        normalized = normalized[:-1]
    try:
        seconds = float(normalized.strip())
    except ValueError:
        return None
    return seconds if seconds > 0 else None


def _estimated_voiceover_seconds(word_count: int) -> float:
    if word_count <= 0:
        return 0.0
    return word_count / 2.45


def _expected_visual_beats(
    *,
    word_count: int,
    duration_sec: float,
    contract: dict[str, Any],
    max_clips: int | None,
) -> int:
    by_duration = int(duration_sec // float(contract["max_seconds_per_beat"]))
    if duration_sec % float(contract["max_seconds_per_beat"]) > 0:
        by_duration += 1
    by_words = (word_count + int(contract["max_words_per_beat"]) - 1) // int(contract["max_words_per_beat"])
    expected = max(1, by_duration, by_words)
    if max_clips is not None:
        expected = min(expected, max_clips)
    return expected


def _single_clip_can_hold(scene, contract: dict[str, Any]) -> bool:
    word_count = len((scene.voiceover or "").split())
    duration_sec = _duration_seconds(scene.duration) or _estimated_voiceover_seconds(word_count)
    if duration_sec <= float(contract["single_clip_max_seconds"]):
        return True
    if not scene.visual_clips:
        return False
    prompt = " ".join((clip.prompt or "") for clip in scene.visual_clips).lower()
    evidence_terms = (
        "chart",
        "graph",
        "map",
        "document",
        "filing",
        "report",
        "court",
        "policy",
        "invoice",
        "terminal",
        "dashboard",
        "satellite",
        "timeline",
    )
    if any(term in prompt for term in evidence_terms):
        return duration_sec <= float(contract["evidence_hold_max_seconds"])
    return False


def _duration_feedback(script: DevelopedScript) -> tuple[list[str], list[str]]:
    warnings: list[str] = []
    recommendations: list[str] = []
    target = _target_words(script.frontmatter.get("target_duration"))
    if target is None:
        producer = script.development_brief.get("producer")
        if isinstance(producer, dict):
            value = producer.get("target_word_count")
            if isinstance(value, int) and value > 0:
                target = value
    if target is None:
        return warnings, recommendations
    words = sum(len((scene.voiceover or "").split()) for scene in script.scenes)
    if words < round(target * 0.8):
        warnings.append(
            f"voiceover word count {words} is below target {target}; runtime may be shorter than promised."
        )
        recommendations.append("Expand scene voiceover or lower target_duration before generation.")
    if words > round(target * 1.35):
        warnings.append(
            f"voiceover word count {words} is above target {target}; runtime may run long."
        )
        recommendations.append("Trim narration or increase target_duration before generation.")
    return warnings, recommendations


def _target_words(value: object) -> int | None:
    if not isinstance(value, str):
        return None
    lowered = value.lower()
    if "8" in lowered and "12" in lowered:
        return 1300
    if "4" in lowered and "6" in lowered:
        return 650
    if "2" in lowered and "3" in lowered:
        return 300
    if "90" in lowered or "120" in lowered:
        return 240
    return None


def _anchor_supported(anchor: str, text: str) -> bool:
    normalized_anchor = _tokens(anchor)
    normalized_text = _tokens(text)
    return bool(normalized_anchor and normalized_anchor in normalized_text)


def _tokens(value: str) -> str:
    return " ".join("".join(ch.lower() if ch.isalnum() or ch.isspace() else " " for ch in value).split())


def _missing_required_artifacts(context: DevelopmentChainContext) -> list[str]:
    required = {
        "producer",
        "story_editor",
        "scene_writer",
        "visual_director",
        "sound_music_designer",
        "script_assembly",
    }
    seen = {artifact.stage for artifact in context.artifacts}
    return sorted(required - seen)
