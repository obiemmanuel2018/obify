from __future__ import annotations

from pathlib import Path

from obify.domain import EpisodePlan, PublishPackage, SceneBeat, ScenePlan, ThumbnailConcept
from obify.domain.script import ScriptPlan, ScriptSegment
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.stages.plan.validation.production_gate_stage import ProductionGateStage
from obify.pipeline.contracts.state import PipelineState
from obify.quality.production_gate import GATE_ARTIFACT
from obify.quality.production_cost import build_production_cost_forecast


def test_forecast_uses_provider_matched_rates_and_plan_quantities(tmp_path: Path) -> None:
    context = _context(tmp_path, _complete_forecast_config())

    forecast = build_production_cost_forecast(
        context,
        _state(),
        plan_cost={"known_cost_usd": 0.5},
    )

    assert forecast["status"] == "ready"
    assert forecast["coverage"] == "known"
    assert forecast["estimated_remaining_cost_usd"] == 1.3
    assert forecast["estimated_remaining_upper_usd"] == 1.77
    assert forecast["estimated_total_cost_usd"] == 1.8
    assert forecast["estimated_total_upper_usd"] == 2.27
    components = {item["component"]: item for item in forecast["components"]}
    assert components["voice"]["expected_quantity"] == 1.0
    assert components["image"]["expected_quantity"] == 4.0
    assert components["motion"]["provider"] == "depthflow"
    assert components["motion"]["expected_cost_usd"] == 0.0
    assert components["sfx"]["upper_quantity"] == 4.0


def test_provider_mismatch_is_unknown_instead_of_using_stale_price(tmp_path: Path) -> None:
    config = _complete_forecast_config()
    config["quality"]["production_gate"]["cost_forecast"]["pricing"]["image"]["provider"] = "other"

    forecast = build_production_cost_forecast(_context(tmp_path, config), _state())

    assert forecast["status"] == "partial"
    assert forecast["coverage"] == "partial"
    assert forecast["unknown_components"] == ("image",)
    image = next(item for item in forecast["components"] if item["component"] == "image")
    assert image["pricing_status"] == "provider_mismatch"
    assert image["expected_cost_usd"] is None


def test_warning_limit_reports_risk_without_blocking(tmp_path: Path) -> None:
    config = _complete_forecast_config()
    config["quality"]["production_gate"]["cost_forecast"]["warning_limit_usd"] = 1.0

    forecast = build_production_cost_forecast(
        _context(tmp_path, config),
        _state(),
        plan_cost={"known_cost_usd": 0.5},
    )

    assert forecast["status"] == "warning"
    assert forecast["budget"]["status"] == "warning"
    assert "exceeds the $1.0000 warning limit" in forecast["budget"]["reasons"][0]


def test_warning_limit_remains_advisory(tmp_path: Path) -> None:
    config = _complete_forecast_config()
    config["quality"]["production_gate"]["cost_forecast"]["warning_limit_usd"] = 1.0

    forecast = build_production_cost_forecast(_context(tmp_path, config), _state())

    assert forecast["status"] == "warning"
    assert forecast["budget"]["status"] == "warning"

def test_unknown_prices_leave_the_forecast_partial(tmp_path: Path) -> None:
    config = _complete_forecast_config()
    forecast_config = config["quality"]["production_gate"]["cost_forecast"]
    forecast_config["pricing"]["voice"]["per_1000_characters_usd"] = None

    forecast = build_production_cost_forecast(_context(tmp_path, config), _state())

    assert forecast["status"] == "partial"
    assert forecast["budget"]["status"] == "not_configured"
    assert forecast["unknown_components"] == ("voice",)


def test_production_gate_stage_persists_standalone_forecast_artifact(tmp_path: Path) -> None:
    context = _context(tmp_path, _complete_forecast_config())

    updated = ProductionGateStage().run(context, _state())

    assert updated.artifacts["production_cost_forecast"]["status"] == "ready"
    assert GATE_ARTIFACT in updated.artifacts
    assert context.cache.plan_artifact("production-cost-forecast").exists()

def _context(tmp_path: Path, settings: dict) -> PipelineContext:
    root = tmp_path / "episode-001"
    root.mkdir(exist_ok=True)
    return PipelineContext(project_root=root, episode_id="episode-001", settings=settings)


def _state() -> PipelineState:
    text = "x" * 1000
    return PipelineState(
        episode=EpisodePlan(
            episode_id="episode-001",
            title="Forecast Proof",
            target_duration_sec=60.0,
        ),
        script=ScriptPlan(
            title="Forecast Proof",
            synopsis="A deterministic cost forecast fixture.",
            segments=(
                ScriptSegment(
                    segment_id="segment-001",
                    scene_id="scene-001",
                    text=text,
                    estimated_duration_sec=60.0,
                ),
            ),
        ),
        scenes=(
            _scene("scene-001", "beat-001"),
            _scene("scene-002", "beat-002"),
        ),
        publish_package=PublishPackage(
            episode_id="episode-001",
            title="Forecast Proof",
            description="A complete package.",
            thumbnail_concepts=(
                _thumbnail("thumb-001"),
                _thumbnail("thumb-002"),
            ),
        ),
        artifacts={
            "plan_quality": {"status": "approved", "findings": ()},
            "plan_cost": {
                "known_cost_usd": 0.5,
                "coverage": "known",
                "unknown_cost_item_count": 0,
            },
            "evidence_binder": {
                "status": "ready",
                "ready": True,
                "required": False,
                "bound_segment_count": 0,
                "unbound_factual_count": 0,
            },
        },
    )


def _scene(scene_id: str, beat_id: str) -> ScenePlan:
    return ScenePlan(
        scene_id=scene_id,
        title=scene_id,
        narration="Narration",
        beats=(
            SceneBeat(
                beat_id=beat_id,
                purpose="Explain",
                description="One editorial image",
                kind="image",
            ),
        ),
    )


def _thumbnail(concept_id: str) -> ThumbnailConcept:
    return ThumbnailConcept(
        concept_id=concept_id,
        overlay_text="THE COST",
        visual_direction="A clear cost ledger.",
        rationale="Makes the production decision visible.",
    )


def _complete_forecast_config() -> dict:
    return {
        "generation": {
            "voice": {"enabled": True, "provider": "elevenlabs", "model": "eleven_v3"},
            "image": {"enabled": True, "provider": "fal", "model": "image-model"},
            "music": {"enabled": True, "provider": "elevenlabs"},
            "sfx": {"enabled": True, "provider": "elevenlabs"},
        },
        "motion": {
            "enabled": True,
            "provider": "depthflow",
            "depthflow": {"model": "depth-model"},
        },
        "quality": {
            "production_gate": {
                "cost_forecast": {
                    "enabled": True,
                    "contingency_percent": 20,
                    "warning_limit_usd": None,
                    "pricing": {
                        "voice": {
                            "provider": "elevenlabs",
                            "per_1000_characters_usd": 0.1,
                        },
                        "image": {"provider": "fal", "per_generation_usd": 0.2},
                        "motion": {"provider": "depthflow", "per_second_usd": 0.0},
                        "music": {"provider": "elevenlabs", "per_minute_usd": 0.3},
                        "sfx": {"provider": "elevenlabs", "per_generation_usd": 0.05},
                        "review": {"provider": "openai", "per_asset_usd": None},
                    },
                },
            },
            "visual": {"enabled": False},
        },
    }
