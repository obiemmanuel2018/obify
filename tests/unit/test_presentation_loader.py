from pathlib import Path

import pytest

from obify.presentation.catalog import PresentationCatalogError
from obify.presentation.loader import load_builtin_catalog, load_catalog


def test_builtin_documentary_catalog_exposes_initial_visual_grammar() -> None:
    catalog = load_builtin_catalog()

    family = catalog.template_family("documentary")
    assert family is not None
    assert family.patterns == (
        "full_frame_visual",
        "archive_focus",
        "kinetic_quote",
        "map_focus",
        "timeline_beat",
        "evidence_split",
        "chapter_card",
    )

    archive = catalog.pattern("archive_focus")
    assert archive is not None
    assert archive.fallback_pattern == "full_frame_visual"
    assert archive.required_asset_kinds == ("still",)
    assert archive.metadata["max_uses_per_episode"] == 4
    assert catalog.pattern("evidence_split").fallback_pattern == "archive_focus"
    assert catalog.pattern("chapter_card").metadata["max_uses_per_episode"] == 4

    style_pack = catalog.style_pack("documentary_editorial")
    assert style_pack is not None
    assert style_pack.template_families == ("documentary",)
    assert style_pack.metadata["colors"]["accent"] == "#b4493d"


def test_load_catalog_supports_external_yaml_definitions(tmp_path: Path) -> None:
    path = tmp_path / "catalog.yaml"
    path.write_text(
        """
patterns:
  - id: full_frame
    variants: [default]
template_families:
  - id: documentary
    patterns: [full_frame]
style_packs:
  - id: channel_identity
    template_families: [documentary]
""".strip(),
        encoding="utf-8",
    )

    catalog = load_catalog(path)

    assert catalog.pattern("full_frame") is not None
    assert catalog.template_family("documentary") is not None
    assert catalog.style_pack("channel_identity") is not None


def test_load_catalog_rejects_invalid_yaml(tmp_path: Path) -> None:
    path = tmp_path / "catalog.yaml"
    path.write_text("patterns: [", encoding="utf-8")

    with pytest.raises(PresentationCatalogError, match="invalid presentation catalog YAML"):
        load_catalog(path)


def test_load_catalog_rejects_invalid_registered_reference(tmp_path: Path) -> None:
    path = tmp_path / "catalog.yaml"
    path.write_text(
        """
patterns:
  - id: full_frame
    variants: [default]
template_families:
  - id: documentary
    patterns: [missing]
""".strip(),
        encoding="utf-8",
    )

    with pytest.raises(PresentationCatalogError, match="unknown patterns: missing"):
        load_catalog(path)


def test_load_builtin_catalog_rejects_unknown_catalog() -> None:
    with pytest.raises(
        PresentationCatalogError,
        match="unknown built-in presentation catalog",
    ):
        load_builtin_catalog("missing")
