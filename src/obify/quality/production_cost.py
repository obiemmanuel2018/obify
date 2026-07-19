from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState


FORECAST_ARTIFACT = "production_cost_forecast"
FORECAST_PLAN = "production-cost-forecast"
FORECAST_KIND = "obify.v2.production_cost_forecast"


@dataclass(frozen=True)
class _ComponentSpec:
    component: str
    provider: str
    model: str | None
    unit: str
    rate_key: str
    expected_quantity: float
    upper_quantity: float
    assumption: str


def build_production_cost_forecast(
    context: PipelineContext,
    state: PipelineState,
    *,
    plan_cost: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Estimate remaining production spend from the approved planning contracts."""

    config, errors = _forecast_config(context.settings)
    planning = _number((plan_cost or {}).get("known_cost_usd")) or 0.0
    if not config["enabled"]:
        return {
            "kind": FORECAST_KIND,
            "schema_version": 1,
            "status": "disabled",
            "episode_id": context.episode_id,
            "currency": "USD",
            "known_planning_cost_usd": _money(planning),
            "components": (),
            "budget": _budget_payload(config, basis=None, complete=False, errors=errors),
            "configuration_errors": tuple(errors),
            "notes": ("Production cost forecasting is disabled for this channel.",),
        }

    specs, quantity_notes = _component_specs(context.settings, state)
    components = tuple(_price_component(spec, config["pricing"], errors) for spec in specs)
    unknown = tuple(item for item in components if item["pricing_status"] != "known")
    expected_known = sum(float(item.get("expected_cost_usd") or 0.0) for item in components)
    upper_known = sum(float(item.get("upper_cost_usd") or 0.0) for item in components)
    contingency = float(config["contingency_percent"]) / 100.0
    legacy = _number(config.get("legacy_remaining_estimate_usd"))
    complete = not unknown
    estimate_source = "provider_unit_pricing"
    if legacy is not None and unknown:
        expected_remaining = legacy
        upper_remaining = legacy * (1.0 + contingency)
        estimate_source = "creator_configured_aggregate"
        budget_complete = True
    elif complete:
        expected_remaining = expected_known
        upper_remaining = upper_known * (1.0 + contingency)
        budget_complete = True
    else:
        expected_remaining = None
        upper_remaining = None
        budget_complete = False

    total_expected = planning + expected_remaining if expected_remaining is not None else None
    total_upper = planning + upper_remaining if upper_remaining is not None else None
    budget = _budget_payload(
        config,
        basis=total_upper,
        complete=budget_complete,
        errors=errors,
    )
    status = (
        "blocked"
        if budget["status"] == "blocked" or errors
        else "warning"
        if budget["status"] == "warning"
        else "partial"
        if unknown and legacy is None
        else "ready"
    )
    notes = [
        "Forecasts use creator-configured rates only; Obify does not invent provider prices.",
        "The upper estimate applies quantity bounds and the configured contingency.",
        "Local rendering, storage, bandwidth, tax, and provider subscription fees are excluded.",
        *quantity_notes,
    ]
    if unknown and legacy is None:
        notes.append("One or more enabled production components do not have a matching unit price.")
    if legacy is not None and unknown:
        notes.append("A legacy aggregate estimate supplies the total while component pricing remains incomplete.")
    return {
        "kind": FORECAST_KIND,
        "schema_version": 1,
        "status": status,
        "episode_id": context.episode_id,
        "currency": "USD",
        "estimate_source": estimate_source,
        "known_planning_cost_usd": _money(planning),
        "known_remaining_subtotal_usd": _money(expected_known),
        "known_remaining_upper_subtotal_usd": _money(upper_known),
        "estimated_remaining_cost_usd": _money(expected_remaining),
        "estimated_remaining_upper_usd": _money(upper_remaining),
        "estimated_total_cost_usd": _money(total_expected),
        "estimated_total_upper_usd": _money(total_upper),
        "contingency_percent": config["contingency_percent"],
        "coverage": "known" if complete else "aggregate" if legacy is not None else "partial",
        "component_count": len(components),
        "unknown_component_count": len(unknown),
        "unknown_components": tuple(item["component"] for item in unknown),
        "components": components,
        "budget": budget,
        "configuration_errors": tuple(errors),
        "notes": tuple(notes),
    }


def production_budget_block_reason(forecast: Mapping[str, Any]) -> str | None:
    budget = forecast.get("budget")
    if not isinstance(budget, Mapping) or budget.get("status") != "blocked":
        return None
    reasons = budget.get("reasons")
    if isinstance(reasons, (list, tuple)) and reasons:
        return "; ".join(str(item) for item in reasons)
    return "The configured production hard budget cannot authorize this run."


def _component_specs(
    settings: Mapping[str, Any],
    state: PipelineState,
) -> tuple[tuple[_ComponentSpec, ...], tuple[str, ...]]:
    script = state.script
    text = "\n".join(segment.text for segment in script.segments) if script is not None else ""
    duration_sec = _planned_duration(state)
    visual_beats = tuple(
        beat
        for scene in state.scenes
        for beat in scene.beats
        if beat.kind in {"image", "video", "broll", "graphic"}
    )
    image_beats = sum(1 for beat in visual_beats if beat.kind in {"image", "graphic"})
    direct_video_beats = len(visual_beats) - image_beats
    thumbnails = len(state.publish_package.thumbnail_concepts) if state.publish_package else 0
    image_requests = image_beats + thumbnails
    scene_count = len(state.scenes)
    generation = _mapping(settings.get("generation"))
    quality = _mapping(settings.get("quality"))
    visual_quality = _mapping(quality.get("visual"))
    motion = _mapping(settings.get("motion"))
    specs: list[_ComponentSpec] = []

    if _enabled(generation.get("voice"), default=True):
        specs.append(
            _ComponentSpec(
                "voice",
                _provider(generation.get("voice"), "elevenlabs"),
                _model(generation.get("voice")),
                "1000_characters",
                "per_1000_characters_usd",
                len(text) / 1000.0,
                len(text) / 1000.0,
                f"{len(text)} script characters are sent to narration generation.",
            )
        )
    if _enabled(generation.get("image"), default=True) and image_requests:
        repair_attempts = _positive_int(visual_quality.get("max_repair_attempts"), default=1)
        repair_multiplier = 1 + repair_attempts if _enabled(visual_quality, default=False) else 1
        specs.append(
            _ComponentSpec(
                "image",
                _provider(generation.get("image"), "fal"),
                _model(generation.get("image")),
                "generation",
                "per_generation_usd",
                float(image_requests),
                float(image_requests * repair_multiplier),
                f"{image_beats} planned visual image beats plus {thumbnails} thumbnail candidates; upper quantity includes configured repair attempts.",
            )
        )
    if _enabled(motion, default=True) and image_beats:
        specs.append(
            _ComponentSpec(
                "motion",
                _provider(motion, "depthflow"),
                _motion_model(motion),
                "second",
                "per_second_usd",
                duration_sec,
                duration_sec,
                f"Motion is estimated across the {duration_sec:.1f}-second planned timeline.",
            )
        )
    if _enabled(generation.get("music"), default=True) and duration_sec > 0:
        minutes = duration_sec / 60.0
        specs.append(
            _ComponentSpec(
                "music",
                _provider(generation.get("music"), "elevenlabs"),
                _model(generation.get("music")),
                "minute",
                "per_minute_usd",
                minutes,
                minutes * 1.25,
                "One full-timeline music bed is expected; the upper quantity allows overlapping transitions.",
            )
        )
    if _enabled(generation.get("sfx"), default=True) and scene_count:
        specs.append(
            _ComponentSpec(
                "sfx",
                _provider(generation.get("sfx"), "elevenlabs"),
                _model(generation.get("sfx")),
                "generation",
                "per_generation_usd",
                float(scene_count),
                float(scene_count * 2),
                "One ambience request per scene is expected; the upper quantity allows one additional accent per scene.",
            )
        )
    if _enabled(visual_quality, default=False) and image_requests:
        attempts = _positive_int(visual_quality.get("max_repair_attempts"), default=1)
        specs.append(
            _ComponentSpec(
                "review",
                _provider(visual_quality, "openai"),
                _model(visual_quality),
                "asset",
                "per_asset_usd",
                float(image_requests),
                float(image_requests * (1 + attempts)),
                "Each generated image is reviewed; the upper quantity includes review after every possible repair.",
            )
        )
    notes: list[str] = []
    if direct_video_beats:
        notes.append(
            f"{direct_video_beats} direct video or b-roll beat(s) are excluded because no pre-production unit contract exists for them."
        )
    if settings.get("characters"):
        notes.append("Missing character-reference generations are not known until visual requests resolve character IDs.")
    return tuple(specs), tuple(notes)


def _price_component(
    spec: _ComponentSpec,
    pricing: Mapping[str, Any],
    errors: list[str],
) -> dict[str, Any]:
    raw = pricing.get(spec.component)
    entry = _mapping(raw)
    configured_provider = _text(entry.get("provider"))
    raw_rate = entry.get(spec.rate_key)
    rate = _number(raw_rate)
    reason = None
    if raw is not None and not isinstance(raw, Mapping):
        errors.append(f"cost_forecast.pricing.{spec.component} must be a mapping")
        reason = "invalid_pricing_config"
    elif configured_provider and configured_provider != spec.provider:
        reason = "provider_mismatch"
    elif raw_rate not in (None, "") and rate is None:
        errors.append(
            f"cost_forecast.pricing.{spec.component}.{spec.rate_key} must be a non-negative number or null"
        )
        reason = "invalid_unit_price"
    elif rate is None:
        reason = "unit_price_missing"
    status = "known" if reason is None else reason
    return {
        "component": spec.component,
        "provider": spec.provider,
        "model": spec.model,
        "unit": spec.unit,
        "expected_quantity": _quantity(spec.expected_quantity),
        "upper_quantity": _quantity(spec.upper_quantity),
        "unit_cost_usd": _money(rate),
        "expected_cost_usd": _money(spec.expected_quantity * rate) if rate is not None and reason is None else None,
        "upper_cost_usd": _money(spec.upper_quantity * rate) if rate is not None and reason is None else None,
        "pricing_status": status,
        "configured_pricing_provider": configured_provider,
        "assumption": spec.assumption,
    }


def _budget_payload(
    config: Mapping[str, Any],
    *,
    basis: float | None,
    complete: bool,
    errors: list[str],
) -> dict[str, Any]:
    warning = _number(config.get("warning_limit_usd"))
    hard = _number(config.get("hard_limit_usd"))
    require_complete = config.get("require_complete_pricing_for_hard_limit") is not False
    reasons: list[str] = []
    status = "not_configured"
    if errors:
        status = "blocked"
        reasons.append("The production cost forecast configuration is invalid.")
    if hard is not None and not complete and require_complete:
        status = "blocked"
        reasons.append("A hard budget is configured but one or more enabled components have unknown prices.")
    if hard is not None and basis is not None and basis > hard:
        status = "blocked"
        reasons.append(f"The upper total estimate of ${basis:.4f} exceeds the ${hard:.4f} hard limit.")
    if status != "blocked" and warning is not None and basis is not None and basis > warning:
        status = "warning"
        reasons.append(f"The upper total estimate of ${basis:.4f} exceeds the ${warning:.4f} warning limit.")
    if status == "not_configured" and (warning is not None or hard is not None):
        status = "ok" if complete else "unevaluable"
    return {
        "status": status,
        "warning_limit_usd": _money(warning),
        "hard_limit_usd": _money(hard),
        "evaluation_basis_usd": _money(basis),
        "pricing_complete_for_budget": complete,
        "require_complete_pricing_for_hard_limit": require_complete,
        "remaining_to_hard_limit_usd": _money(hard - basis) if hard is not None and basis is not None else None,
        "reasons": tuple(reasons),
    }


def _forecast_config(settings: Mapping[str, Any]) -> tuple[dict[str, Any], list[str]]:
    errors: list[str] = []
    quality = _mapping(settings.get("quality"))
    preproduction = _mapping(quality.get("preproduction")) or _mapping(settings.get("preproduction"))
    raw = preproduction.get("cost_forecast")
    if raw is not None and not isinstance(raw, Mapping):
        errors.append("quality.preproduction.cost_forecast must be a mapping")
    forecast = _mapping(raw)
    enabled = forecast.get("enabled", True)
    if not isinstance(enabled, bool):
        errors.append("quality.preproduction.cost_forecast.enabled must be true or false")
        enabled = True
    contingency = _number(forecast.get("contingency_percent", 20.0))
    if contingency is None or contingency > 500:
        errors.append("quality.preproduction.cost_forecast.contingency_percent must be from 0 to 500")
        contingency = 20.0
    warning = _limit(forecast.get("warning_limit_usd"), "warning_limit_usd", errors)
    hard = _limit(forecast.get("hard_limit_usd"), "hard_limit_usd", errors)
    if warning is not None and hard is not None and warning > hard:
        errors.append("cost forecast warning_limit_usd cannot exceed hard_limit_usd")
    require_complete = forecast.get("require_complete_pricing_for_hard_limit", True)
    if not isinstance(require_complete, bool):
        errors.append("require_complete_pricing_for_hard_limit must be true or false")
        require_complete = True
    pricing = forecast.get("pricing")
    if pricing is not None and not isinstance(pricing, Mapping):
        errors.append("quality.preproduction.cost_forecast.pricing must be a mapping")
    return {
        "enabled": enabled,
        "contingency_percent": contingency,
        "warning_limit_usd": warning,
        "hard_limit_usd": hard,
        "require_complete_pricing_for_hard_limit": require_complete,
        "pricing": _mapping(pricing),
        "legacy_remaining_estimate_usd": preproduction.get("estimated_remaining_cost_usd"),
    }, errors


def _planned_duration(state: PipelineState) -> float:
    if state.script is not None:
        duration = sum(float(item.estimated_duration_sec or 0.0) for item in state.script.segments)
        if duration > 0:
            return duration
    if state.episode is not None:
        return float(state.episode.target_duration_sec or 0.0)
    return 0.0


def _provider(value: object, default: str) -> str:
    return _text(_mapping(value).get("provider")) or default


def _model(value: object) -> str | None:
    return _text(_mapping(value).get("model"))


def _motion_model(motion: Mapping[str, Any]) -> str | None:
    provider = _provider(motion, "depthflow")
    return _model(motion.get(provider))


def _enabled(value: object, *, default: bool) -> bool:
    mapping = _mapping(value)
    enabled = mapping.get("enabled", default)
    return enabled is not False


def _mapping(value: object) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _text(value: object) -> str | None:
    text = str(value or "").strip()
    return text or None


def _number(value: object) -> float | None:
    if isinstance(value, bool) or value in (None, ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _limit(value: object, name: str, errors: list[str]) -> float | None:
    parsed = _number(value)
    if value not in (None, "") and parsed is None:
        errors.append(f"quality.preproduction.cost_forecast.{name} must be a non-negative number or null")
    return parsed


def _positive_int(value: object, *, default: int) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else default


def _money(value: float | None) -> float | None:
    return round(value, 6) if value is not None else None


def _quantity(value: float) -> float:
    return round(value, 4)
