"""Architecture coverage for the organized V2 pipeline package."""

from obify.pipeline.contracts.graph import PRODUCTION_STAGE_ORDER
from obify.pipeline.production.presets import ProductionPipelineOptions, build_production_stages
from obify.pipeline.runtime.orchestrator import PipelineOrchestrator
from obify.pipeline.stages.plan.research.disposition_stage import ResearchDispositionStage
from obify.pipeline.stages import CharacterStage


def test_pipeline_packages_expose_the_v2_graph_and_runtime_boundaries() -> None:
    stages = build_production_stages(ProductionPipelineOptions())

    assert tuple(stage.name for stage in stages) == PRODUCTION_STAGE_ORDER
    assert isinstance(PipelineOrchestrator(stages), PipelineOrchestrator)
    assert ResearchDispositionStage.name == "research_disposition"
    characters = next(stage for stage in stages if stage.name == "characters")
    assert isinstance(characters.steps[0], CharacterStage)
    assert [step.name for step in next(stage for stage in stages if stage.name == "visual").steps] == [
        "character_discovery", "visual"
    ]
