import json
from pathlib import Path

import yaml
from click.testing import CliRunner

from obify.cli.main import cli
from obify.presentation.kit_sync import sync_remotion_kits
from obify.presentation.loader import load_catalog
from obify.presentation.profiles import load_format_profiles


def _write_catalog(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "news.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "patterns": [],
                "template_families": [
                    {
                        "id": "news",
                        "patterns": [],
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )


def _write_profiles(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "news.yaml").write_text(
        yaml.safe_dump(
            {
                "profiles": [
                    {
                        "id": "market_brief",
                        "content_mode": "news",
                        "allowed_jobs": ["headline"],
                        "preferred_patterns": {"headline": "headline_card"},
                    }
                ]
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )


def _write_contract(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "families": {
                    "news": {
                        "patterns": {
                            "stock_sentiment_card": {
                                "id": "stock_sentiment_card",
                                "label": "Stock Sentiment Card",
                                "purpose": "Summarize market reaction.",
                                "variants": ["price_reaction"],
                                "requiredProps": ["ticker"],
                                "optionalProps": ["price", "change"],
                                "supportedAssetKinds": ["still", "motion", "video"],
                                "previewFrames": [36],
                                "quality": {
                                    "textSafeArea": "title-safe",
                                    "motionSafety": "moderate",
                                    "minimumContrast": "high",
                                    "requiresMedia": False,
                                },
                                "obify": {
                                    "pattern": {
                                        "variants": ["price_reaction"],
                                        "supportedAssetKinds": ["still", "motion", "video"],
                                        "props": {
                                            "additionalProperties": False,
                                            "fields": {
                                                "ticker": {
                                                    "type": "string",
                                                    "required": True,
                                                    "description": "Ticker symbol.",
                                                },
                                                "price": {"type": "number_or_string"},
                                            },
                                        },
                                        "metadata": {
                                            "purpose": "Summarize stock movement.",
                                            "expressiveness": "medium",
                                        },
                                    },
                                    "profiles": [
                                        {
                                            "catalog": "news",
                                            "profile": "market_brief",
                                            "jobTypes": ["market_metric"],
                                        }
                                    ],
                                },
                            }
                        }
                    }
                },
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def test_sync_remotion_kits_reports_declared_catalog_and_profile_changes(tmp_path: Path):
    catalog_root = tmp_path / "catalogs"
    profile_root = tmp_path / "profiles"
    contract_path = tmp_path / "visual_registry_contract.json"
    _write_catalog(catalog_root)
    _write_profiles(profile_root)
    _write_contract(contract_path)

    result = sync_remotion_kits(
        write=False,
        run_registry_export=False,
        contract_path=contract_path,
        catalog_root=catalog_root,
        profile_catalog_root=profile_root,
    )

    assert result.checked_patterns == 1
    assert "catalog news: add pattern stock_sentiment_card" in result.catalog_changes
    assert "catalog news: allow pattern stock_sentiment_card" in result.catalog_changes
    assert "profile market_brief: allow job market_metric" in result.profile_changes
    assert "profile market_brief: map market_metric -> stock_sentiment_card" in result.profile_changes
    assert result.wrote_paths == ()
    catalog = yaml.safe_load((catalog_root / "news.yaml").read_text(encoding="utf-8"))
    assert catalog["patterns"] == []


def test_sync_remotion_kits_writes_valid_catalog_and_profile_updates(tmp_path: Path):
    catalog_root = tmp_path / "catalogs"
    profile_root = tmp_path / "profiles"
    contract_path = tmp_path / "visual_registry_contract.json"
    _write_catalog(catalog_root)
    _write_profiles(profile_root)
    _write_contract(contract_path)

    result = sync_remotion_kits(
        write=True,
        run_registry_export=False,
        contract_path=contract_path,
        catalog_root=catalog_root,
        profile_catalog_root=profile_root,
    )

    assert set(result.wrote_paths) == {catalog_root / "news.yaml", profile_root / "news.yaml"}
    catalog = load_catalog(catalog_root / "news.yaml")
    pattern = catalog.pattern("stock_sentiment_card")
    assert pattern is not None
    assert pattern.props.fields["ticker"].required is True
    family = catalog.template_family("news")
    assert family is not None
    assert "stock_sentiment_card" in family.patterns
    profiles = load_format_profiles(profile_root / "news.yaml")
    profile = profiles.profile("market_brief")
    assert profile is not None
    assert "market_metric" in profile.allowed_jobs
    assert profile.preferred_patterns["market_metric"] == "stock_sentiment_card"


def test_presentation_kit_sync_cli_reports_pending_updates(tmp_path: Path):
    catalog_root = tmp_path / "catalogs"
    profile_root = tmp_path / "profiles"
    contract_path = tmp_path / "visual_registry_contract.json"
    _write_catalog(catalog_root)
    _write_profiles(profile_root)
    _write_contract(contract_path)

    result = CliRunner().invoke(
        cli,
        [
            "presentation",
            "kit",
            "sync",
            "--skip-registry-export",
            "--contract",
            str(contract_path),
            "--catalog-root",
            str(catalog_root),
            "--profile-root",
            str(profile_root),
        ],
    )

    assert result.exit_code == 0, result.output
    assert "Presentation kit sync" in result.output
    assert "catalog news: add pattern stock_sentiment_card" in result.output
    assert "run with --write" in result.output
