from obify.presentation.loader import load_builtin_catalog
from obify.renderers.remotion.registry_contract import load_remotion_registry_contract


def test_documentary_catalog_matches_remotion_pattern_registry() -> None:
    catalog = load_builtin_catalog("documentary")
    family = catalog.template_family("documentary")

    assert family is not None
    assert set(family.patterns) == _documentary_registry_ids()


def test_news_catalog_uses_registered_news_or_documentary_fallback_patterns() -> None:
    catalog = load_builtin_catalog("news")
    family = catalog.template_family("news")

    assert family is not None
    assert set(family.patterns) <= _documentary_registry_ids() | _news_registry_ids()


def _documentary_registry_ids() -> set[str]:
    contract = load_remotion_registry_contract()
    return set(contract["families"]["documentary"]["patterns"])


def _news_registry_ids() -> set[str]:
    contract = load_remotion_registry_contract()
    return set(contract["families"]["news"]["patterns"])
