from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from obify.core.settings import Settings
from obify.planning.development.agents import RoleAgentProvider, SHORTS_EDITOR_SPEC, run_role_agent
from obify.planning.development.models import StoryDevelopmentRequest
from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult
from obify.shorts.models import ShortCandidate, ShortScore


class ShortsAIStrategyError(ValueError):
    pass


def enhance_candidates_with_ai(
    *,
    video_dir: Path,
    settings: Settings,
    provider: RoleAgentProvider,
    candidates: list[ShortCandidate],
    max_duration_sec: float,
    stream_callback=None,
) -> list[ShortCandidate]:
    if not candidates:
        return candidates
    video_dir = Path(video_dir)
    context = _context(video_dir, candidates=candidates, max_duration_sec=max_duration_sec)
    artifact = run_role_agent(
        SHORTS_EDITOR_SPEC,
        context,
        settings.planning,
        provider,
        fallback=lambda _context, _settings: StageResult(
            stage="shorts_editor",
            summary="Shorts AI fallback is disabled.",
            data={},
        ),
        stream_callback=stream_callback,
        allow_fallback=False,
    )
    return _apply_ai_response(
        candidates,
        artifact.data,
        max_duration_sec=max_duration_sec,
    )


def _context(
    video_dir: Path,
    *,
    candidates: list[ShortCandidate],
    max_duration_sec: float,
) -> DevelopmentChainContext:
    source = _source_context(video_dir)
    body = json.dumps(
        {
            "task": "AI-enhance Obify YouTube Shorts candidates.",
            "hard_rules": [
                "Do not invent facts.",
                "Do not recommend clips over max_duration_sec.",
                "Prefer complete micro-stories with hook, tension, turn, and landing.",
                "Timing adjustments are advisory only and should be small.",
            ],
            "max_duration_sec": max_duration_sec,
            "source": source,
            "deterministic_candidates": [candidate.to_dict() for candidate in candidates],
        },
        indent=2,
        ensure_ascii=False,
    )
    request = StoryDevelopmentRequest(
        path=video_dir / "cache" / "shorts" / "ai-input.json",
        frontmatter={},
        title=str(source.get("title") or video_dir.name),
        body=body,
        content_mode=str(source.get("content_mode") or "documentary"),
        format_profile=str(source.get("format_profile") or "long_form_narrative"),
        source_material=body,
        metadata={"shorts_strategy": "ai"},
    )
    return DevelopmentChainContext(request=request)


def _source_context(video_dir: Path) -> dict[str, Any]:
    manifest = _read_yaml(video_dir / "manifest.yaml")
    plan = _read_json(video_dir / "cache" / "planning" / "plan.json")
    script = _read_text(video_dir / "script.md", limit=16000)
    story = _read_text(video_dir / "story.md", limit=8000)
    timeline = _read_json(video_dir / "cache" / "timeline" / "timeline.json")
    return {
        "title": manifest.get("title") if isinstance(manifest, dict) else None,
        "slug": manifest.get("slug") if isinstance(manifest, dict) else video_dir.name,
        "manifest_scenes": _manifest_scenes(manifest),
        "production_plan": _compact(plan, limit=14000),
        "timeline": _compact(timeline, limit=8000),
        "script_md": script,
        "story_md": story,
    }


def _apply_ai_response(
    candidates: list[ShortCandidate],
    data: dict[str, Any],
    *,
    max_duration_sec: float,
) -> list[ShortCandidate]:
    raw_items = data.get("ranked_candidates")
    if not isinstance(raw_items, list):
        raise ShortsAIStrategyError("shorts editor response missing ranked_candidates")
    by_id = {candidate.id: candidate for candidate in candidates}
    enhanced: list[ShortCandidate] = []
    seen: set[str] = set()
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        candidate_id = str(raw.get("id") or "")
        candidate = by_id.get(candidate_id)
        if candidate is None:
            continue
        seen.add(candidate_id)
        enhanced.append(_enhance_one(candidate, raw, max_duration_sec=max_duration_sec))
    for candidate in candidates:
        if candidate.id not in seen:
            enhanced.append(candidate)
    enhanced.sort(
        key=lambda candidate: (
            not candidate.selected,
            -(candidate.ai_score if candidate.ai_score is not None else candidate.score.total),
            candidate.start_sec,
        )
    )
    return [_renumber(candidate, index) for index, candidate in enumerate(enhanced, start=1)]


def _enhance_one(
    candidate: ShortCandidate,
    raw: dict[str, Any],
    *,
    max_duration_sec: float,
) -> ShortCandidate:
    ai_score = _int_between(raw.get("ai_score", raw.get("score")), 0, 100)
    hook = _text(raw.get("hook")) or candidate.hook
    reason = _text(raw.get("reason")) or candidate.reason
    titles = tuple(_string_list(raw.get("title_options"), limit=5))
    cut_notes = tuple(_string_list(raw.get("cut_notes"), limit=6))
    start_adjustment = _float(raw.get("start_adjustment_sec"), default=0.0)
    end_adjustment = _float(raw.get("end_adjustment_sec"), default=0.0)
    start_adjustment, end_adjustment = _clamped_timing_adjustments(
        candidate,
        start_adjustment=start_adjustment,
        end_adjustment=end_adjustment,
        max_duration_sec=max_duration_sec,
    )
    metadata = dict(candidate.metadata)
    metadata["ai_strategy"] = {
        "timing_refinement_status": "advisory_only",
        "original_id": candidate.id,
    }
    return ShortCandidate(
        id=candidate.id,
        source_video_slug=candidate.source_video_slug,
        source_scenes=candidate.source_scenes,
        start_sec=candidate.start_sec,
        end_sec=candidate.end_sec,
        duration_sec=candidate.duration_sec,
        hook=hook,
        reason=reason,
        score=_score_with_ai(candidate.score, ai_score),
        title=titles[0] if titles else candidate.title,
        title_options=titles,
        cut_notes=cut_notes,
        ai_score=ai_score,
        ai_reason=reason,
        ai_hook=hook,
        start_adjustment_sec=start_adjustment,
        end_adjustment_sec=end_adjustment,
        selected=raw.get("recommended") is not False,
        metadata=metadata,
    )


def _renumber(candidate: ShortCandidate, index: int) -> ShortCandidate:
    return ShortCandidate(
        id=f"short-{index:02d}",
        source_video_slug=candidate.source_video_slug,
        source_scenes=candidate.source_scenes,
        start_sec=candidate.start_sec,
        end_sec=candidate.end_sec,
        duration_sec=candidate.duration_sec,
        hook=candidate.hook,
        reason=candidate.reason,
        score=candidate.score,
        title=candidate.title,
        title_options=candidate.title_options,
        cut_notes=candidate.cut_notes,
        ai_score=candidate.ai_score,
        ai_reason=candidate.ai_reason,
        ai_hook=candidate.ai_hook,
        start_adjustment_sec=candidate.start_adjustment_sec,
        end_adjustment_sec=candidate.end_adjustment_sec,
        selected=candidate.selected,
        metadata={**candidate.metadata, "previous_id": candidate.id},
    )


def _score_with_ai(score: ShortScore, ai_score: int | None) -> ShortScore:
    if ai_score is None:
        return score
    return ShortScore(
        hook_strength=score.hook_strength,
        completeness=score.completeness,
        pacing=score.pacing,
        visual_quality=score.visual_quality,
        total=max(score.total, ai_score),
    )


def _clamped_timing_adjustments(
    candidate: ShortCandidate,
    *,
    start_adjustment: float,
    end_adjustment: float,
    max_duration_sec: float,
) -> tuple[float, float]:
    start_adjustment = max(-3.0, min(6.0, start_adjustment))
    end_adjustment = max(-6.0, min(3.0, end_adjustment))
    adjusted_duration = candidate.duration_sec - start_adjustment + end_adjustment
    if adjusted_duration <= 8.0 or adjusted_duration > max_duration_sec:
        return 0.0, 0.0
    return round(start_adjustment, 3), round(end_adjustment, 3)


def _manifest_scenes(manifest: Any) -> list[dict[str, Any]]:
    if not isinstance(manifest, dict):
        return []
    scenes = manifest.get("scenes")
    if not isinstance(scenes, list):
        return []
    output = []
    for scene in scenes:
        if not isinstance(scene, dict):
            continue
        output.append(
            {
                "id": scene.get("id"),
                "duration_sec": scene.get("duration_sec"),
                "title_card": scene.get("title_card"),
                "text_overlays": scene.get("text_overlays"),
                "presentation": scene.get("presentation"),
            }
        )
    return output


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _read_text(path: Path, *, limit: int) -> str:
    if not path.exists():
        return ""
    text = path.read_text(encoding="utf-8")
    return text if len(text) <= limit else text[:limit] + "\n...<truncated>"


def _compact(value: Any, *, limit: int) -> Any:
    text = json.dumps(value, ensure_ascii=False)
    if len(text) <= limit:
        return value
    return {"truncated_json": text[:limit] + "...<truncated>"}


def _text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = " ".join(value.split())
    return stripped[:140] if stripped else None


def _string_list(value: Any, *, limit: int) -> list[str]:
    if not isinstance(value, list):
        return []
    output: list[str] = []
    for item in value:
        text = _text(item)
        if text is not None and text not in output:
            output.append(text)
        if len(output) >= limit:
            break
    return output


def _int_between(value: Any, lower: int, upper: int) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return max(lower, min(upper, number))


def _float(value: Any, *, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
