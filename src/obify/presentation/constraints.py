from __future__ import annotations

from typing import Any

from obify.presentation.catalog import PresentationCatalog


def presentation_constraints_from_catalog(
    catalog: PresentationCatalog,
    *,
    selected_template_family: str,
) -> dict[str, Any]:
    """Project the catalog into the bounded semantic vocabulary shown to agents."""

    return {
        "selected_template_family": selected_template_family,
        "template_families": {
            family.id: list(family.patterns)
            for family in catalog.template_families
        },
        "style_packs": {
            style_pack.id: list(style_pack.template_families)
            for style_pack in catalog.style_packs
        },
        "scene_patterns": [pattern.id for pattern in catalog.patterns],
        "pattern_props": {
            pattern.id: pattern.props.to_dict()
            for pattern in catalog.patterns
        },
        "intensities": ["restrained", "low", "medium", "high"],
        "rules": [
            "Assign every locked Scene Writer scene_id exactly once.",
            "Return semantic intent only.",
            "Copy factual text, quotations, names, dates, locations, and statistics only "
            "from locked story material and artifacts.",
            "Do not return JSX, CSS, React component names, paths, prompts, transitions, "
            "or animation code.",
        ],
    }
