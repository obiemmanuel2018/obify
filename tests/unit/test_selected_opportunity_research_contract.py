from __future__ import annotations

from pathlib import Path

import pytest

from obify.domain import ProductionBrief, ResearchClaim, ResearchDossier, ResearchSource
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.stages.plan.research.research_stage import BriefResearchStage, ResearchRequiredError
from obify.pipeline.contracts.state import PipelineState
from obify.research.briefing import research_briefing
from obify.research.evidence import evidence_packet_for_role
from obify.research.gpt_researcher import _query
from obify.research.requirements import build_selected_opportunity_research_contract


def test_contract_requires_independent_non_youtube_support() -> None:
    brief = _brief()
    dossier = ResearchDossier(
        topic=brief.title,
        sources=(
            ResearchSource(
                source_id="official-tariff",
                title="Official transfer tariff",
                url="https://regulator.example/transfer-tariff",
                source_type="official",
            ),
            ResearchSource(
                source_id="youtube-reference",
                title="Public video reference",
                url="https://youtube.com/watch?v=reference",
                source_type="youtube",
            ),
        ),
        claims=(
            ResearchClaim(
                claim_id="claim-fee",
                text="The official tariff lists a transfer fee and exchange-rate spread.",
                source_ids=("official-tariff",),
            ),
            ResearchClaim(
                claim_id="claim-receipt",
                text="A worked conversion example compares the final transfer receipt.",
                source_ids=("youtube-reference",),
            ),
        ),
    )

    contract = build_selected_opportunity_research_contract(brief, dossier)

    assert contract is not None
    assert contract.status == "needs_resolution"
    assert contract.requirements[0].status == "supported"
    assert contract.requirements[0].source_ids == ("official-tariff",)
    assert contract.requirements[1].status == "unresolved"
    assert contract.requirements[1].source_ids == ()
    assert contract.metadata["source_policy"] == "independent_non_youtube_source_required"


def test_contract_honors_explicit_conflict_binding() -> None:
    brief = _brief(requirements=("Official transfer fee mechanics",))
    dossier = ResearchDossier(
        topic=brief.title,
        sources=(
            ResearchSource(
                source_id="official",
                title="Official tariff",
                url="https://regulator.example/tariff",
                source_type="official",
            ),
        ),
        claims=(
            ResearchClaim(
                claim_id="claim-1",
                text="The official tariff describes the transfer fee mechanics.",
                source_ids=("official",),
            ),
        ),
        metadata={
            "requirement_bindings": {
                "req-001": {"claim_ids": ["claim-1"], "status": "conflicting"}
            }
        },
    )

    contract = build_selected_opportunity_research_contract(brief, dossier)

    assert contract is not None
    assert contract.requirements[0].status == "conflicting"
    assert contract.requirements[0].match_method == "explicit_binding"


def test_stage_persists_unresolved_contract_without_provider(tmp_path: Path) -> None:
    context = _context(tmp_path)
    brief = _brief()

    result = BriefResearchStage().run(
        context,
        PipelineState(production_brief=brief),
    )

    assert result.research is not None
    assert result.research.metadata["requirement"]["policy"] == "selected_opportunity_preview"
    contract = result.research.metadata["selected_opportunity_research_contract"]
    assert contract["status"] == "needs_resolution"
    assert all(item["status"] == "unresolved" for item in contract["requirements"])
    assert context.cache.plan_artifact("selected-opportunity-research-contract").exists()
    assert research_briefing(result.research)["selected_opportunity_research_contract"] == contract
    packet = evidence_packet_for_role(result.research, "scene_writer")
    assert packet is not None
    assert packet["metadata"]["selected_opportunity_research_contract"] == contract


def test_stage_blocks_grounded_but_requirement_incomplete_research(tmp_path: Path) -> None:
    context = _context(tmp_path)
    dossier = ResearchDossier(
        topic="Different subject",
        sources=(
            ResearchSource(
                source_id="source-1",
                title="Independent report",
                url="https://report.example/unrelated",
            ),
        ),
        claims=(
            ResearchClaim(
                claim_id="claim-1",
                text="An unrelated claim is source grounded.",
                source_ids=("source-1",),
            ),
        ),
    )

    with pytest.raises(ResearchRequiredError, match="research contract is incomplete"):
        BriefResearchStage(missing_policy="block").run(
            context,
            PipelineState(production_brief=_brief(), research=dossier),
        )


def test_provider_can_resolve_every_selected_requirement(tmp_path: Path) -> None:
    context = _context(tmp_path)
    provider = _CompleteResearchProvider()

    result = BriefResearchStage(
        provider=provider,
        normalize=False,
        missing_policy="block",
    ).run(
        context,
        PipelineState(production_brief=_brief()),
    )

    assert provider.calls == 1
    assert result.research is not None
    contract = result.research.metadata["selected_opportunity_research_contract"]
    assert contract["status"] == "ready"
    assert {item["status"] for item in contract["requirements"]} == {"supported"}
    assert result.research.metadata.get("validation_issues", ()) == ()


def test_gpt_researcher_query_includes_selected_requirements(tmp_path: Path) -> None:
    context = _context(tmp_path)

    query = _query(
        None,
        context,
        PipelineState(production_brief=_brief()),
    )

    assert "[req-001] Official transfer fee and exchange-rate spread mechanics" in query
    assert "[req-002] A reproducible worked conversion example using the final receipt" in query
    assert "Do not use the public YouTube discovery references as factual proof" in query


class _CompleteResearchProvider:
    name = "complete-fixture"

    def __init__(self) -> None:
        self.calls = 0

    def research(
        self,
        context: PipelineContext,
        state: PipelineState,
    ) -> ResearchDossier:
        del context, state
        self.calls += 1
        return ResearchDossier(
            topic="Hidden conversion loss",
            sources=(
                ResearchSource(
                    source_id="official",
                    title="Official cross-border transfer tariff and worked example",
                    url="https://regulator.example/transfers",
                    source_type="official",
                ),
            ),
            claims=(
                ResearchClaim(
                    claim_id="claim-fee",
                    text="The official transfer tariff documents the fee and exchange-rate spread mechanics.",
                    source_ids=("official",),
                ),
                ResearchClaim(
                    claim_id="claim-example",
                    text="A reproducible worked conversion example calculates the final receipt amount.",
                    source_ids=("official",),
                ),
            ),
        )


def _brief(
    *,
    requirements: tuple[str, ...] = (
        "Official transfer fee and exchange-rate spread mechanics",
        "A reproducible worked conversion example using the final receipt",
    ),
) -> ProductionBrief:
    return ProductionBrief(
        title="The hidden conversion loss",
        premise="Trace a transfer from the quoted rate to the amount received.",
        research_need="none",
        metadata={
            "strategy_opportunity_id": "market-1",
            "opportunity_preview_contract": {
                "preview_id": "preview-market-1",
                "evidence_map_id": "evidence-map-1",
                "evidence_requirements": requirements,
            },
        },
    )


def _context(tmp_path: Path) -> PipelineContext:
    root = tmp_path / "episode-001"
    root.mkdir()
    return PipelineContext(
        project_root=root,
        episode_id="episode-001",
        settings={"title": "The hidden conversion loss"},
    )
