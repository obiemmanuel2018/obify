from __future__ import annotations

from typing import Any

from obify.core.settings import PlanningSettings
from obify.editorial.profiles import resolve_request_profiles
from obify.planning.development.pipeline.context import DevelopmentChainContext
from obify.presentation.constraints import presentation_constraints_from_catalog
from obify.presentation.loader import load_builtin_catalog


def constraints(settings: PlanningSettings) -> dict[str, Any]:
    return {"presentation": presentation_constraints(settings)}


def contextual_constraints(
    settings: PlanningSettings,
    context: DevelopmentChainContext,
) -> dict[str, Any]:
    content_profile, _ = resolve_request_profiles(context.request)
    selected = (
        content_profile.presentation_catalog
        if context.request.content_mode != "documentary"
        else settings.presentation.template_family
    )
    return {"presentation": presentation_constraints(selected)}


def presentation_constraints(settings: PlanningSettings | str | None = None) -> dict[str, Any]:
    selected = _selected_template_family(settings)
    catalog = load_builtin_catalog(selected)
    return presentation_constraints_from_catalog(
        catalog,
        selected_template_family=selected,
    )


def _selected_template_family(settings: PlanningSettings | str | None) -> str:
    if isinstance(settings, str):
        return settings
    if settings is not None:
        return settings.presentation.template_family
    return "documentary"
