from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from obify.domain import ResearchDossier
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.runtime.persistence import PipelineRehydrationError
from obify.pipeline.runtime.persistence import PipelineStatePersistence, load_state_from_plans
from obify.research import (
    normalize_research_dossier,
    research_dossier_from_mapping,
    research_validation_issues,
)
from obify.research.evidence import persist_evidence_packets


class ResearchDossierImportError(ValueError):
    """Raised when a creator-supplied research dossier cannot be normalized."""


class ResearchDossierNormalizeError(ValueError):
    """Raised when an episode has no dossier to normalize."""


def load_research_dossier_file(path: Path) -> ResearchDossier:
    """Load a YAML or JSON research dossier from disk."""

    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ResearchDossierImportError(f"{path}: invalid YAML/JSON research dossier.") from exc
    dossier = research_dossier_from_mapping(loaded)
    if dossier is None:
        raise ResearchDossierImportError(
            f"{path}: research dossier must include at least a non-empty topic/title."
        )
    return dossier


def import_research_dossier(episode: Path, source_path: Path) -> dict[str, Any]:
    """Persist a creator-supplied dossier into an episode's V2 plan cache."""

    dossier = load_research_dossier_file(source_path)
    return persist_research_dossier(
        episode,
        _with_import_metadata(dossier, episode_id=episode.name, source_path=source_path),
        source_path=source_path.as_posix(),
    )


def persist_research_dossier(
    episode: Path,
    dossier: ResearchDossier,
    *,
    source_path: str | None = None,
) -> dict[str, Any]:
    """Persist a normalized dossier into an episode's V2 plan cache."""

    context = PipelineContext(project_root=episode, episode_id=episode.name)
    try:
        state = load_state_from_plans(context)
    except PipelineRehydrationError:
        state = PipelineState()
    state = state.with_research(dossier)
    PipelineStatePersistence().persist(
        context, state, stage_name="research", prune_missing_plans=False
    )
    persist_evidence_packets(context, dossier, focus_text=_research_focus_text(context, dossier))
    path = context.cache.plan_artifact("research-dossier")
    summary = {
        **research_dossier_summary(state.research),
        "path": context.project.relative_path(path),
    }
    if source_path:
        summary["source_path"] = source_path
    return summary


def _research_focus_text(context: PipelineContext, dossier: ResearchDossier) -> str:
    return " ".join(
        str(value or "")
        for value in (
            context.settings.get("title"),
            context.settings.get("source_prompt"),
            context.settings.get("prompt"),
            dossier.topic,
            dossier.summary,
        )
    ).strip()


def load_episode_research_dossier(episode: Path) -> ResearchDossier | None:
    """Load the persisted research dossier for an episode if one exists."""

    context = PipelineContext(project_root=episode, episode_id=episode.name)
    path = context.cache.plan_artifact("research-dossier")
    if not path.exists():
        return None
    loaded = context.manifests.read_json(path)
    return research_dossier_from_mapping(loaded) if isinstance(loaded, dict) else None


def normalize_episode_research_dossier(episode: Path) -> dict[str, Any]:
    """Normalize an episode's cached research dossier and persist it."""

    dossier = load_episode_research_dossier(episode)
    if dossier is None:
        raise ResearchDossierNormalizeError(
            "research dossier is missing; run discover, deep, or import first"
        )
    return persist_research_dossier(episode, normalize_research_dossier(dossier))


def research_dossier_summary(dossier: ResearchDossier | None) -> dict[str, Any]:
    """Return creator-facing research dossier readiness details."""

    if dossier is None:
        return {
            "status": "missing",
            "topic": None,
            "source_count": 0,
            "claim_count": 0,
            "uncertainty_count": 0,
            "visual_opportunity_count": 0,
            "validation_issues": ("research dossier is missing",),
            "ready_for_source_grounding": False,
        }
    issues = research_validation_issues(dossier, required=True)
    status = str(dossier.metadata.get("status") or "").strip()
    if status in {"needs_synthesis", "needs_normalization"}:
        display_status = status
    else:
        display_status = "ready" if not issues else "needs_sources"
    return {
        "status": display_status,
        "topic": dossier.topic,
        "summary": dossier.summary,
        "source_count": len(dossier.sources),
        "claim_count": len(dossier.claims),
        "uncertainty_count": len(dossier.uncertainties),
        "visual_opportunity_count": len(dossier.visual_opportunities),
        "validation_issues": issues,
        "ready_for_source_grounding": not bool(issues),
        "metadata": dossier.metadata,
    }


def _with_import_metadata(
    dossier: ResearchDossier,
    *,
    episode_id: str,
    source_path: Path,
) -> ResearchDossier:
    return ResearchDossier(
        topic=dossier.topic,
        summary=dossier.summary,
        sources=dossier.sources,
        claims=dossier.claims,
        timeline=dossier.timeline,
        quotes=dossier.quotes,
        uncertainties=dossier.uncertainties,
        visual_opportunities=dossier.visual_opportunities,
        metadata={
            **dossier.metadata,
            "source": "manual_import",
            "stage": "research",
            "import_source_path": source_path.as_posix(),
            "episode": episode_id,
        },
    )
