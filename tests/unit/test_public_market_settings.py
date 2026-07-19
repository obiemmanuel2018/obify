from __future__ import annotations

from pathlib import Path

import pytest

from obify.app.settings import SettingsError, load_settings


def test_public_market_request_limits_load_from_global_settings(tmp_path: Path) -> None:
    path = tmp_path / "settings.yaml"
    path.write_text(
        "youtube:\n"
        "  public:\n"
        "    search_request_limit: 40\n"
        "    data_request_limit: 250\n"
        "    max_results_per_query: 50\n"
        "    max_pages_per_query: 3\n",
        encoding="utf-8",
    )

    public = load_settings(path).youtube.public

    assert public.search_request_limit == 40
    assert public.data_request_limit == 250
    assert public.max_results_per_query == 50
    assert public.max_pages_per_query == 3


@pytest.mark.parametrize(
    ("setting", "value", "message"),
    (
        ("max_results_per_query", 51, "must not exceed 50"),
        ("max_pages_per_query", 11, "must not exceed 10"),
    ),
)
def test_public_market_api_bounds_fail_during_settings_load(
    tmp_path: Path,
    setting: str,
    value: int,
    message: str,
) -> None:
    path = tmp_path / "settings.yaml"
    path.write_text(
        f"youtube:\n  public:\n    {setting}: {value}\n",
        encoding="utf-8",
    )

    with pytest.raises(SettingsError, match=message):
        load_settings(path)

def test_retired_private_sync_settings_are_ignored_for_compatibility(tmp_path: Path) -> None:
    path = tmp_path / "settings.yaml"
    path.write_text(
        "youtube:\n"
        "  quota_limit: 250\n"
        "  lookback_days: 14\n"
        "  include_traffic_sources: false\n",
        encoding="utf-8",
    )

    youtube = load_settings(path).youtube

    assert not hasattr(youtube, "quota_limit")
    assert not hasattr(youtube, "lookback_days")
    assert not hasattr(youtube, "include_traffic_sources")
