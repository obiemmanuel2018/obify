from __future__ import annotations

from pathlib import Path

from obify.domain import ProductionBrief, ResearchClaim, ResearchDossier, ResearchSource
from obify.domain.script import ScriptPlan, ScriptSegment
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.stages.plan.validation.evidence_binder_stage import EvidenceBinderStage
from obify.pipeline.stages.plan.validation.plan_quality_stage import build_plan_quality_report
from obify.pipeline.contracts.state import PipelineState
from obify.quality.evidence_binder import build_evidence_binder_report
from obify.quality.requirement_coverage import build_research_to_script_requirement_report
from obify.quality.source_grounding import build_source_grounding_report


def test_supported_requirement_must_reach_claim_bound_script_segment() -> None:
    state = _state(
        requirements=(_requirement(status="supported", claim_ids=("claim-fee",)),),
        segments=(
            _segment(
                "The official tariff documents the transfer fee and exchange-rate spread.",
                claim_ids=("claim-fee",),
                source_ids=("official",),
            ),
        ),
    )

    report = build_research_to_script_requirement_report(state)

    assert report["status"] == "ready"
    assert report["covered_supported_count"] == 1
    assert report["coverage"][0]["script_status"] == "covered"
    assert report["issues"] == ()


def test_supported_requirement_omission_blocks_gate() -> None:
    state = _state(
        requirements=(_requirement(status="supported", claim_ids=("claim-fee",)),),
        segments=(
            _segment(
                "A separate report documented general transfer growth.",
                claim_ids=("claim-other",),
                source_ids=("official",),
            ),
        ),
    )

    report = build_research_to_script_requirement_report(state)

    assert report["status"] == "blocked"
    assert report["coverage"][0]["script_status"] == "omitted"
    assert report["issues"][0]["code"] == "supported_requirement_missing_from_script"


def test_unresolved_requirement_cannot_be_presented_as_fact() -> None:
    state = _state(
        requirements=(_requirement(status="unresolved", claim_ids=("claim-receipt",)),),
        segments=(
            _segment(
                "The final transfer receipt proves the worked conversion example is accurate.",
                claim_ids=("claim-receipt",),
                source_ids=("youtube-reference",),
            ),
        ),
    )

    report = build_research_to_script_requirement_report(state)

    assert report["status"] == "blocked"
    assert report["coverage"][0]["script_status"] == "presented_as_fact"
    assert report["issues"][0]["code"] == "unresolved_requirement_presented_as_fact"


def test_unresolved_requirement_may_be_explicitly_qualified() -> None:
    state = _state(
        requirements=(_requirement(status="unresolved", claim_ids=("claim-receipt",)),),
        segments=(
            _segment(
                "Evidence is limited, so we cannot confirm the final receipt conversion example.",
                claim_ids=("claim-receipt",),
                source_ids=("youtube-reference",),
            ),
        ),
    )

    report = build_research_to_script_requirement_report(state)

    assert report["status"] == "advisory"
    assert report["ready"] is True
    assert report["coverage"][0]["script_status"] == "qualified"
    assert report["issues"][0]["severity"] == "warning"


def test_evidence_binder_persists_gate_and_plan_quality_uses_it(tmp_path: Path) -> None:
    context = _context(tmp_path)
    state = _state(
        requirements=(_requirement(status="supported", claim_ids=("claim-fee",)),),
        segments=(
            _segment(
                "A separate report documented general transfer growth.",
                claim_ids=("claim-other",),
                source_ids=("official",),
            ),
        ),
    )

    result = EvidenceBinderStage().run(context, state)

    coverage = result.artifacts["research_to_script_requirement_coverage"]
    assert coverage["status"] == "blocked"
    assert context.cache.plan_artifact("research-to-script-requirement-coverage").exists()
    binder = result.artifacts["evidence_binder"]
    assert binder["selected_requirement_coverage_status"] == "blocked"
    assert binder["status"] == "blocked"

    plan_quality = build_plan_quality_report(context, result)
    assert plan_quality["status"] == "blocked"
    assert any(
        item["category"] == "evidence_binder"
        and "Supported selected evidence requirement" in item["message"]
        for item in plan_quality["findings"]
    )


def test_source_grounding_report_reuses_same_requirement_gate() -> None:
    state = _state(
        requirements=(_requirement(status="supported", claim_ids=("claim-fee",)),),
        segments=(),
    )

    report = build_source_grounding_report(state)

    assert report["selected_requirement_coverage"]["status"] == "blocked"
    assert any(
        item["code"] == "supported_requirement_missing_from_script"
        for item in report["issues"]
    )


def test_evidence_binder_report_is_not_applicable_without_selected_contract() -> None:
    state = PipelineState(
        research=ResearchDossier(topic="Manual research"),
        script=ScriptPlan(title="Manual", segments=()),
    )

    report = build_evidence_binder_report(state)

    assert report["selected_requirement_coverage_status"] == "not_applicable"
    assert report["selected_requirement_coverage_ready"] is True


def _state(
    *,
    requirements: tuple[dict, ...],
    segments: tuple[ScriptSegment, ...],
) -> PipelineState:
    research = ResearchDossier(
        topic="Hidden conversion loss",
        sources=(
            ResearchSource(
                source_id="official",
                title="Official transfer tariff",
                url="https://regulator.example/transfers",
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
                text="The official tariff documents the transfer fee and exchange-rate spread.",
                source_ids=("official",),
            ),
            ResearchClaim(
                claim_id="claim-receipt",
                text="A public video shows a worked conversion example and final receipt.",
                source_ids=("youtube-reference",),
            ),
            ResearchClaim(
                claim_id="claim-other",
                text="A report documented general transfer growth.",
                source_ids=("official",),
            ),
        ),
        metadata={
            "status": "ready",
            "selected_opportunity_research_contract": {
                "opportunity_id": "market-1",
                "preview_id": "preview-market-1",
                "evidence_map_id": "evidence-map-1",
                "status": (
                    "ready"
                    if all(item["status"] == "supported" for item in requirements)
                    else "needs_resolution"
                ),
                "requirements": requirements,
            },
        },
    )
    return PipelineState(
        production_brief=ProductionBrief(
            title="Hidden conversion loss",
            premise="Trace the transfer from quote to receipt.",
            research_need="none",
        ),
        research=research,
        script=ScriptPlan(title="Hidden conversion loss", segments=segments),
    )


def _requirement(
    *,
    status: str,
    claim_ids: tuple[str, ...],
) -> dict:
    return {
        "requirement_id": "req-001",
        "requirement": "A worked conversion example using the final transfer receipt",
        "status": status,
        "claim_ids": claim_ids,
        "source_ids": ("official",) if status == "supported" else (),
    }


def _segment(
    text: str,
    *,
    claim_ids: tuple[str, ...],
    source_ids: tuple[str, ...],
) -> ScriptSegment:
    return ScriptSegment(
        segment_id="segment-1",
        scene_id="scene-1",
        text=text,
        metadata={"claim_ids": claim_ids, "source_ids": source_ids},
    )


def _context(tmp_path: Path) -> PipelineContext:
    root = tmp_path / "episode-001"
    root.mkdir()
    return PipelineContext(project_root=root, episode_id="episode-001")
