"""Durable, no-generation scene storyboard review artifacts."""

from __future__ import annotations

from dataclasses import asdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from obify.pipeline.contracts.context import PipelineContext
from .storyboard import StoryboardBundle


STORYBOARD_CHECKPOINT_SCHEMA = 2


@dataclass(frozen=True)
class SceneStoryboardCheckpoint:
    intent: dict[str, Any]
    review: dict[str, Any]


def write_storyboard_scene(
    context: PipelineContext,
    bundle: StoryboardBundle,
    *,
    scene_id: str,
    review: dict[str, Any],
    input_fingerprint: str,
) -> dict[str, str]:
    """Persist one accepted scene board and refresh its resumable manifest immediately."""
    scene = next(item for item in bundle.scenes if item.scene_id == scene_id)
    cards = _scene_cards(bundle, scene_id)
    root = context.project.plans_dir / "visuals" / "storyboards"
    root.mkdir(parents=True, exist_ok=True)
    json_path = root / f"{scene_id}.json"
    markdown_path = root / f"{scene_id}.md"
    context.manifests.write_json(
        json_path,
        {
            "schema": STORYBOARD_CHECKPOINT_SCHEMA,
            "input_fingerprint": input_fingerprint,
            "scene": asdict(scene),
            "shots": [asdict(card) for card in cards],
            "review": review,
        },
    )
    markdown_path.write_text(_markdown(scene, cards, review), encoding="utf-8")
    manifest = _write_manifest(
        context,
        bundle=bundle,
        scene_id=scene_id,
        json_path=json_path,
        markdown_path=markdown_path,
        review=review,
        input_fingerprint=input_fingerprint,
    )
    return {
        "json": context.project.relative_path(json_path),
        "markdown": context.project.relative_path(markdown_path),
        "manifest": context.project.relative_path(manifest),
    }


def load_storyboard_scene_checkpoint(
    context: PipelineContext,
    bundle: StoryboardBundle,
    *,
    scene_id: str,
    input_fingerprint: str,
) -> SceneStoryboardCheckpoint | None:
    """Load one compatible scene board without trusting a stale visual plan."""
    path = context.project.plans_dir / "visuals" / "storyboards" / f"{scene_id}.json"
    if not path.exists():
        return None
    try:
        payload = context.manifests.read_json(path)
    except (OSError, ValueError):
        return None
    if (
        not isinstance(payload, dict)
        or payload.get("schema") != STORYBOARD_CHECKPOINT_SCHEMA
        or payload.get("input_fingerprint") != input_fingerprint
    ):
        return None
    scene = payload.get("scene")
    shots = payload.get("shots")
    review = payload.get("review")
    if not isinstance(scene, dict) or not isinstance(shots, list) or not isinstance(review, dict):
        return None
    expected = _scene_cards(bundle, scene_id)
    if not _matching_shot_timing(expected, shots):
        return None
    return SceneStoryboardCheckpoint(
        intent={
            "scene_storyboard": {
                "scene_id": scene_id,
                "objective": scene.get("objective"),
                "story_arc": scene.get("story_arc"),
                "opening_state": scene.get("opening_state"),
                "evidence_turn": scene.get("evidence_turn"),
                "ending_state": scene.get("ending_state"),
                "recurring_motif_ids": scene.get("recurring_motif_ids"),
                "shots": shots,
            }
        },
        review=review,
    )


def write_storyboard_boards(
    context: PipelineContext,
    bundle: StoryboardBundle,
    *,
    reviews: dict[str, dict[str, Any]],
    input_fingerprint: str,
) -> dict[str, str]:
    paths: dict[str, str] = {}
    for scene in bundle.scenes:
        written = write_storyboard_scene(
            context,
            bundle,
            scene_id=scene.scene_id,
            review=reviews.get(scene.scene_id, {}),
            input_fingerprint=input_fingerprint,
        )
        paths[scene.scene_id] = written["markdown"]
        paths["manifest"] = written["manifest"]
    return paths


def _scene_cards(bundle: StoryboardBundle, scene_id: str) -> tuple[Any, ...]:
    return tuple(
        sorted(
            (card for card in bundle.shots_by_clip.values() if card.scene_id == scene_id),
            key=lambda card: card.start_sec,
        )
    )


def _matching_shot_timing(expected: tuple[Any, ...], saved: list[Any]) -> bool:
    if len(expected) != len(saved):
        return False
    for card, raw in zip(expected, saved, strict=True):
        if not isinstance(raw, dict) or raw.get("clip_id") != card.clip_id:
            return False
        if round(float(raw.get("start_sec", -1)), 3) != round(card.start_sec, 3):
            return False
        if round(float(raw.get("end_sec", -1)), 3) != round(card.end_sec, 3):
            return False
    return True


def _write_manifest(
    context: PipelineContext,
    *,
    bundle: StoryboardBundle,
    scene_id: str,
    json_path: Path,
    markdown_path: Path,
    review: dict[str, Any],
    input_fingerprint: str,
) -> Path:
    path = context.project.plans_dir / "visuals" / "storyboard-manifest.json"
    existing: dict[str, Any] = {}
    if path.exists():
        try:
            loaded = context.manifests.read_json(path)
            if isinstance(loaded, dict) and loaded.get("input_fingerprint") == input_fingerprint:
                existing = loaded
        except (OSError, ValueError):
            pass
    scenes = {
        str(item.get("scene_id")): item
        for item in existing.get("scenes", [])
        if isinstance(item, dict) and item.get("scene_id")
    }
    scenes[scene_id] = {
        "scene_id": scene_id,
        "json": context.project.relative_path(json_path),
        "markdown": context.project.relative_path(markdown_path),
        "status": review.get("status", "approved"),
        "repair_attempts": review.get("repair_attempts", 0),
    }
    ordered = [scenes[item.scene_id] for item in bundle.scenes if item.scene_id in scenes]
    context.manifests.write_json(
        path,
        {
            "schema": STORYBOARD_CHECKPOINT_SCHEMA,
            "input_fingerprint": input_fingerprint,
            "mode": bundle.mode,
            "completed_scene_count": len(ordered),
            "scenes": ordered,
        },
    )
    return path


def _markdown(scene: Any, cards: tuple[Any, ...], review: dict[str, Any]) -> str:
    lines = [f"# Storyboard — {scene.scene_id}", "", f"**Objective:** {scene.objective}", "", f"**Visual arc:** {scene.opening_state} → {scene.evidence_turn} → {scene.ending_state}", "", f"**Status:** {review.get('status', 'approved')}", "", "| # | Time | Role | Claim | Evidence | Transition |", "| --- | --- | --- | --- | --- | --- |"]
    for index, card in enumerate(cards, start=1):
        lines.append(f"| {index} | {card.start_sec:.2f}–{card.end_sec:.2f} | {card.visual_role} | {card.narrative_claim} | {card.evidence_class} | {card.transition_in} |")
    if review.get("findings"):
        lines.extend(["", "## Advisory", "", *[f"- {item.get('message', item)}" for item in review["findings"]]])
    return "\n".join(lines) + "\n"
