from pathlib import Path

import pytest

from obify.presentation.catalog import PresentationCatalogError
from obify.presentation.loader import load_builtin_catalog, load_catalog


def test_builtin_documentary_catalog_exposes_initial_visual_grammar() -> None:
    catalog = load_builtin_catalog()

    family = catalog.template_family("documentary")
    assert family is not None
    assert "full_frame_visual" in family.patterns
    assert "chapter_card" in family.patterns
    assert "montage_grid" in family.patterns
    assert "source_lower_third" in family.patterns
    assert "data_moment" in family.patterns
    assert "typewritten_record" in family.patterns
    assert "cinematic_3d_board" in family.patterns

    archive = catalog.pattern("archive_focus")
    assert archive is not None
    assert archive.fallback_pattern == "full_frame_visual"
    assert archive.required_asset_kinds == ("still",)
    assert archive.metadata["max_uses_per_episode"] == 5
    assert catalog.pattern("evidence_split").fallback_pattern == "archive_focus"
    assert catalog.pattern("chapter_card").metadata["max_uses_per_episode"] == 5
    quote = catalog.pattern("kinetic_quote")
    assert quote.props.additional_properties is False
    assert quote.props.fields["quote"].required is True
    assert quote.props.fields["attribution"].type == "string"

    style_pack = catalog.style_pack("documentary_editorial")
    assert style_pack is not None
    assert style_pack.template_families == ("documentary",)
    assert style_pack.metadata["colors"]["accent"] == "#b4493d"


def test_builtin_news_catalog_exposes_news_visual_grammar() -> None:
    catalog = load_builtin_catalog("news")

    family = catalog.template_family("news")
    assert family is not None
    assert "full_frame_visual" in family.patterns
    assert "chapter_card" in family.patterns
    assert "montage_grid" in family.patterns
    assert "source_lower_third" in family.patterns
    assert "data_moment" in family.patterns
    assert "headline_card" in family.patterns
    assert "fact_card" in family.patterns
    assert "comparison_card" in family.patterns
    assert "simple_chart" in family.patterns
    quote = catalog.pattern("kinetic_quote")
    assert quote is not None
    assert quote.default_implementation().id == "custom"
    assert "word_blur_reveal" in quote.variants
    style_pack = catalog.style_pack("news_editorial")
    assert style_pack is not None
    assert style_pack.template_families == ("news",)
    assert style_pack.metadata["colors"]["accent"] == "#cc2936"


def test_builtin_storytelling_catalog_exposes_story_visual_grammar() -> None:
    catalog = load_builtin_catalog("storytelling")

    family = catalog.template_family("storytelling")
    assert family is not None
    assert "full_frame_visual" in family.patterns
    assert "chapter_card" in family.patterns
    assert "kinetic_quote" in family.patterns
    assert "source_lower_third" in family.patterns
    assert "montage_grid" in family.patterns
    assert "transition_bridge" in family.patterns
    quote = catalog.pattern("kinetic_quote")
    assert quote is not None
    assert "inner_voice" in quote.variants
    style_pack = catalog.style_pack("storytelling_editorial")
    assert style_pack is not None
    assert style_pack.template_families == ("storytelling",)
    assert style_pack.metadata["colors"]["accent"] == "#c9634a"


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


def test_load_catalog_supports_bounded_pattern_props(tmp_path: Path) -> None:
    path = tmp_path / "catalog.yaml"
    path.write_text(
        """
patterns:
  - id: kinetic_quote
    variants: [default]
    props:
      additional_properties: false
      fields:
        quote:
          type: string
          required: true
template_families:
  - id: documentary
    patterns: [kinetic_quote]
""".strip(),
        encoding="utf-8",
    )

    catalog = load_catalog(path)

    props = catalog.pattern("kinetic_quote").props
    assert props.additional_properties is False
    assert props.fields["quote"].required is True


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
