import re
from pathlib import Path

from obify.presentation.loader import load_builtin_catalog


ROOT = Path(__file__).resolve().parents[2]
DOCUMENTARY_REGISTRY = ROOT / "remotion" / "src" / "patterns" / "documentary" / "index.tsx"
NEWS_REGISTRY = ROOT / "remotion" / "src" / "patterns" / "news" / "index.tsx"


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
    source = DOCUMENTARY_REGISTRY.read_text(encoding="utf-8")
    match = re.search(
        r"const patterns: Partial<Record<ResolvedScene\[\"pattern\"\], PatternComponent>> = \{(?P<body>.*?)\n\};",
        source,
        re.DOTALL,
    )
    assert match is not None
    return set(re.findall(r"^\s{2}([a-z0-9_]+):", match.group("body"), re.MULTILINE))


def _news_registry_ids() -> set[str]:
    source = NEWS_REGISTRY.read_text(encoding="utf-8")
    match = re.search(
        r"const patterns: Partial<Record<ResolvedScene\[\"pattern\"\], PatternComponent>> = \{(?P<body>.*?)\n\};",
        source,
        re.DOTALL,
    )
    assert match is not None
    return set(re.findall(r"^\s{2}([a-z0-9_]+):", match.group("body"), re.MULTILINE))
