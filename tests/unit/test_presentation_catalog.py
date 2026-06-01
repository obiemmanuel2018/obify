import pytest

from obify.presentation.catalog import (
    PresentationCatalog,
    PresentationCatalogError,
    ScenePattern,
    StylePack,
    TemplateFamily,
)


def test_catalog_resolves_registered_design_vocabulary() -> None:
    catalog = _catalog()

    assert catalog.pattern("archive_focus").variants == ("slow_push", "captioned")
    assert catalog.template_family("documentary").patterns == ("archive_focus",)
    assert catalog.style_pack("footnoted").template_families == ("documentary",)
    assert catalog.pattern("missing") is None


def test_catalog_rejects_unknown_family_pattern() -> None:
    with pytest.raises(PresentationCatalogError, match="unknown patterns: missing"):
        PresentationCatalog(
            patterns=(_archive_pattern(),),
            template_families=(
                TemplateFamily(id="documentary", patterns=("missing",)),
            ),
        )


def test_catalog_rejects_unknown_pattern_fallback() -> None:
    with pytest.raises(
        PresentationCatalogError,
        match="references unknown fallback 'missing'",
    ):
        PresentationCatalog(
            patterns=(
                ScenePattern(
                    id="archive_focus",
                    variants=("slow_push",),
                    fallback_pattern="missing",
                ),
            ),
            template_families=(
                TemplateFamily(id="documentary", patterns=("archive_focus",)),
            ),
        )


def test_pattern_rejects_required_asset_kind_it_does_not_support() -> None:
    with pytest.raises(PresentationCatalogError, match="unsupported asset kinds: quote"):
        ScenePattern(
            id="archive_focus",
            variants=("slow_push",),
            supported_asset_kinds=("still",),
            required_asset_kinds=("quote",),
        )


def _catalog() -> PresentationCatalog:
    return PresentationCatalog(
        patterns=(_archive_pattern(),),
        template_families=(
            TemplateFamily(id="documentary", patterns=("archive_focus",)),
        ),
        style_packs=(
            StylePack(id="footnoted", template_families=("documentary",)),
        ),
    )


def _archive_pattern() -> ScenePattern:
    return ScenePattern(
        id="archive_focus",
        variants=("slow_push", "captioned"),
        supported_asset_kinds=("still", "motion"),
        required_asset_kinds=("still",),
    )
