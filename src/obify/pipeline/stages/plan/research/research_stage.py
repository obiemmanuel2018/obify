from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from obify.domain import ProductionBrief, ResearchDossier
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.observability.activity import emit_stage_activity
from obify.pipeline.contracts.state import PipelineState
from obify.research.briefing import research_validation_issues
from obify.research.contracts import ResearchProvider
from obify.research.evidence import persist_evidence_packets
from obify.research.manual import ManualResearchProvider
from obify.research.normalizer import NORMALIZER_VERSION, normalize_research_dossier
from obify.research.requirements import (
    attach_selected_opportunity_research_contract,
    build_selected_opportunity_research_contract,
    selected_opportunity_research_contract_payload,
    selected_opportunity_research_issues,
    selected_opportunity_research_requirements,
)


ResearchMissingPolicy = Literal["placeholder", "block", "skip"]


class ResearchRequiredError(ValueError):
    """Raised when source-grounded production cannot continue without research."""


@dataclass(frozen=True)
class ResearchStage:
    """Import or prepare existing source-grounding research before planning.

    This setup stage intentionally never calls the configured research provider.
    Production research belongs to BriefResearchStage, after the episode brief
    has clarified whether and how deeply the topic needs source grounding.
    """

    provider: ResearchProvider | None = None
    missing_policy: ResearchMissingPolicy = "placeholder"
    name: str = "research"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.research is not None:
            return state

        manual_dossier = ManualResearchProvider().research(context, state)
        if manual_dossier is not None:
            raw_path = _write_raw_research_artifact(context)
            requirement = _research_requirement(context, state.production_brief)
            validation_issues = research_validation_issues(
                dossier=manual_dossier, required=requirement["need"] != "none"
            )
            if validation_issues and _missing_policy(context, self.missing_policy) == "block":
                raise ResearchRequiredError(
                    "Research dossier is not source-grounded enough: "
                    + "; ".join(validation_issues)
                )
            enriched = _with_stage_metadata(
                manual_dossier,
                provider_name=ManualResearchProvider.name,
                raw_artifact_path=context.project.relative_path(raw_path)
                if raw_path is not None
                else None,
                requirement=requirement,
                validation_issues=validation_issues,
            )
            persist_evidence_packets(context, enriched, focus_text=_focus_text(context, state))
            return state.with_research(enriched)

        missing_policy = _missing_policy(context, self.missing_policy)
        requirement = _research_requirement(context, state.production_brief)
        need = requirement["need"]
        if need == "none" or missing_policy == "skip":
            return state

        if missing_policy == "block":
            reasons = (
                ", ".join(requirement["reasons"])
                if requirement["reasons"]
                else "explicit research requirement"
            )
            raise ResearchRequiredError(
                f"Research is required for this episode ({need}) but no dossier was supplied. Reason: {reasons}."
            )
        return state.with_research(_research_required_dossier(context, requirement))


@dataclass(frozen=True)
class BriefResearchStage:
    """Collect and reconcile research after Producer defines the episode."""

    provider: ResearchProvider | None = None
    missing_policy: ResearchMissingPolicy = "placeholder"
    normalize: bool = True
    name: str = "brief_research"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        requirement = _research_requirement(context, state.production_brief)
        need = requirement["need"]
        if need == "none":
            return state
        missing_policy = _missing_policy(context, self.missing_policy)

        if _research_is_source_grounded(state.research):
            existing, contract_issues = _with_selected_research_contract(
                context,
                state.research,
                state.production_brief,
            )
            if not contract_issues or self.provider is None:
                if contract_issues and missing_policy == "block":
                    raise ResearchRequiredError(_selected_contract_message(contract_issues))
                persist_evidence_packets(
                    context,
                    existing,
                    focus_text=_focus_text(context, state),
                )
                return state.with_research(existing)

        if self.provider is None:
            if state.research is None:
                candidate = _research_required_dossier(context, requirement)
            else:
                candidate = state.research
            candidate, contract_issues = _with_selected_research_contract(
                context,
                candidate,
                state.production_brief,
            )
            if missing_policy == "block":
                if contract_issues:
                    raise ResearchRequiredError(_selected_contract_message(contract_issues))
                raise ResearchRequiredError(
                    _missing_research_message(
                        need,
                        requirement,
                        provider_configured=False,
                    )
                )
            persist_evidence_packets(
                context,
                candidate,
                focus_text=_focus_text(context, state),
            )
            return state.with_research(candidate)

        dossier = self.provider.research(context, state)
        if dossier is None:
            candidate = state.research or _research_required_dossier(context, requirement)
            candidate, contract_issues = _with_selected_research_contract(
                context,
                candidate,
                state.production_brief,
            )
            if missing_policy == "block":
                if contract_issues:
                    raise ResearchRequiredError(_selected_contract_message(contract_issues))
                raise ResearchRequiredError(
                    _missing_research_message(
                        need,
                        requirement,
                        provider_configured=True,
                    )
                )
            persist_evidence_packets(
                context,
                candidate,
                focus_text=_focus_text(context, state),
            )
            return state.with_research(candidate)

        if self.normalize:
            emit_stage_activity(
                context,
                stage="brief_research",
                action="research_normalizer",
                subject="converting report into claims and source IDs",
            )
        normalized = normalize_research_dossier(dossier) if self.normalize else dossier
        generic_issues = research_validation_issues(normalized, required=True)
        contract = build_selected_opportunity_research_contract(
            state.production_brief,
            normalized,
        )
        contract_issues = selected_opportunity_research_issues(contract)
        validation_issues = tuple(dict.fromkeys((*generic_issues, *contract_issues)))
        enriched = _with_stage_metadata(
            normalized,
            provider_name=self.provider.name,
            raw_artifact_path=None,
            requirement=requirement,
            validation_issues=validation_issues,
        )
        enriched = attach_selected_opportunity_research_contract(enriched, contract)
        _persist_selected_research_contract(context, contract)
        if validation_issues and missing_policy == "block":
            if contract_issues:
                raise ResearchRequiredError(_selected_contract_message(contract_issues))
            raise ResearchRequiredError(
                "Research dossier is not source-grounded enough: " + "; ".join(validation_issues)
            )
        emit_stage_activity(
            context,
            stage="brief_research",
            action="evidence_packets",
            subject="writing producer, script, and visual handoff packets",
            progress=f"sources={len(enriched.sources)} claims={len(enriched.claims)}",
        )
        persist_evidence_packets(
            context,
            enriched,
            focus_text=_focus_text(context, state),
        )
        return state.with_research(enriched)


def _with_stage_metadata(
    dossier: ResearchDossier,
    *,
    provider_name: str,
    raw_artifact_path: str | None = None,
    requirement: dict | None = None,
    validation_issues: tuple[str, ...] = (),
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
            "stage": "research",
            "provider": dossier.metadata.get("provider") or provider_name,
            "status": dossier.metadata.get("status") or "supplied",
            **({"requirement": requirement} if requirement else {}),
            **({"validation_issues": validation_issues} if validation_issues else {}),
            **({"raw_artifact_path": raw_artifact_path} if raw_artifact_path else {}),
        },
    )


def _with_selected_research_contract(
    context: PipelineContext,
    dossier: ResearchDossier,
    brief: ProductionBrief | None,
) -> tuple[ResearchDossier, tuple[str, ...]]:
    contract = build_selected_opportunity_research_contract(brief, dossier)
    enriched = attach_selected_opportunity_research_contract(dossier, contract)
    _persist_selected_research_contract(context, contract)
    return enriched, selected_opportunity_research_issues(contract)


def _persist_selected_research_contract(context: PipelineContext, contract) -> None:
    payload = selected_opportunity_research_contract_payload(contract)
    if payload is None:
        return
    context.ensure_structure()
    context.manifests.write_json(
        context.cache.plan_artifact("selected-opportunity-research-contract"),
        payload,
    )


def _selected_contract_message(issues: tuple[str, ...]) -> str:
    return "Selected opportunity research contract is incomplete: " + "; ".join(issues)


def _write_raw_research_artifact(context: PipelineContext):
    raw = context.settings.get("research_dossier")
    if raw is None and isinstance(context.settings.get("research"), dict):
        raw = context.settings.get("research")
    if raw is None:
        return None
    context.ensure_structure()
    return context.manifests.write_json(
        context.project.cache_path("research", "raw-research.json"),
        {
            "stage": "research",
            "source": "settings",
            "raw": raw,
        },
    )


def _focus_text(context: PipelineContext, state: PipelineState) -> str:
    return " ".join(
        str(value or "")
        for value in (
            context.settings.get("title"),
            context.settings.get("source_prompt"),
            context.settings.get("prompt"),
            context.settings.get("story_text"),
            state.production_brief.premise if state.production_brief is not None else None,
            " ".join(selected_opportunity_research_requirements(state.production_brief)),
        )
    ).strip()


def _research_need(context: PipelineContext, brief: ProductionBrief | None) -> str:
    return str(_research_requirement(context, brief)["need"])


def _research_requirement(context: PipelineContext, brief: ProductionBrief | None) -> dict:
    preview_contract = (
        brief.metadata.get("opportunity_preview_contract")
        if brief is not None and isinstance(brief.metadata, dict)
        else None
    )
    preview_requirements = selected_opportunity_research_requirements(brief)
    if isinstance(preview_contract, dict) and preview_requirements:
        return {
            "need": "standard",
            "reasons": ("creator-selected opportunity requires independent factual verification",),
            "policy": "selected_opportunity_preview",
            "opportunity_id": str(
                preview_contract.get("opportunity_id")
                or brief.metadata.get("strategy_opportunity_id")
                or ""
            ),
            "preview_id": str(preview_contract.get("preview_id") or ""),
            "evidence_map_id": str(preview_contract.get("evidence_map_id") or ""),
            "selected_evidence_requirements": preview_requirements,
        }
    market_strategy = (
        brief.metadata.get("market_creative_strategy")
        if brief is not None and isinstance(brief.metadata, dict)
        else None
    )
    if isinstance(market_strategy, dict):
        requirements = market_strategy.get("research_requirements")
        return {
            "need": "standard",
            "reasons": ("selected market opportunity requires independent factual verification",),
            "policy": "market_creative_strategy",
            "market_strategy_id": str(market_strategy.get("strategy_id") or ""),
            "market_research_requirements": tuple(
                str(item) for item in requirements if isinstance(item, str) and item.strip()
            )
            if isinstance(requirements, (list, tuple))
            else (),
        }
    if brief is not None and brief.research_need != "none":
        return {
            "need": brief.research_need,
            "reasons": ("production brief requires research",),
            "policy": "brief",
        }
    if brief is not None:
        return {"need": "none", "reasons": (), "policy": "brief"}
    explicit = context.settings.get("research_need")
    if isinstance(explicit, str) and explicit.strip().lower() in {
        "none",
        "quick",
        "standard",
        "deep",
    }:
        need = explicit.strip().lower()
        return {
            "need": need,
            "reasons": ("settings.research_need",) if need != "none" else (),
            "policy": "explicit",
        }
    text = " ".join(
        str(context.settings.get(key) or "")
        for key in (
            "title",
            "prompt",
            "source_prompt",
            "story_text",
            "content",
            "mode",
            "genre",
            "category",
            "topic_type",
            "source_url",
        )
    ).lower()
    standard_keywords = (
        "news",
        "breaking",
        "explainer",
        "history",
        "historical",
        "documentary",
        "research",
        "investigation",
        "case study",
        "war",
        "battle",
        "election",
        "biography",
        "true story",
        "fact",
        "claim",
    )
    quick_keywords = ("bible", "biblical", "scripture", "source", "article", "report", "study")
    standard_matches = tuple(keyword for keyword in standard_keywords if keyword in text)
    if standard_matches:
        return {"need": "standard", "reasons": standard_matches, "policy": "factual_keyword"}
    quick_matches = tuple(keyword for keyword in quick_keywords if keyword in text)
    if quick_matches:
        return {"need": "quick", "reasons": quick_matches, "policy": "source_keyword"}
    return {"need": "none", "reasons": (), "policy": "inferred"}


def _missing_policy(
    context: PipelineContext, default: ResearchMissingPolicy
) -> ResearchMissingPolicy:
    raw = context.settings.get("research_missing_policy")
    if raw is None and isinstance(context.settings.get("research"), dict):
        raw = context.settings["research"].get("missing_policy")
    if isinstance(raw, str) and raw.strip().lower() in {"placeholder", "block", "skip"}:
        return raw.strip().lower()  # type: ignore[return-value]
    return default


def _research_required_dossier(context: PipelineContext, requirement: dict) -> ResearchDossier:
    title = str(context.settings.get("title") or context.episode_id).strip()
    return ResearchDossier(
        topic=title,
        summary="Research required before final source-grounded script development.",
        uncertainties=(
            "Research has not been collected yet.",
            "Do not treat this dossier as evidence.",
        ),
        metadata={
            "stage": "research",
            "status": "required_not_collected",
            "research_need": requirement["need"],
            "requirement": requirement,
        },
    )


def _research_is_source_grounded(dossier: ResearchDossier | None) -> bool:
    if (
        dossier
        and dossier.metadata.get("source") == "normalized"
        and dossier.metadata.get("normalizer_version") != NORMALIZER_VERSION
    ):
        return False
    return bool(dossier and not research_validation_issues(dossier, required=True))


def _missing_research_message(need: str, requirement: dict, *, provider_configured: bool) -> str:
    reasons = (
        ", ".join(requirement["reasons"])
        if requirement["reasons"]
        else "producer requested source grounding"
    )
    if provider_configured:
        return f"Research is required for this episode ({need}) but the configured provider returned no dossier. Reason: {reasons}."
    return (
        f"Research is required for this episode ({need}) but no research provider or dossier is configured. "
        f"Reason: {reasons}. Run `obify research discover`, `obify research deep`, or `obify research import`, then normalize."
    )
