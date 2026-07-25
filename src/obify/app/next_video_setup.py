from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import yaml

from obify.intelligence.channel.channel_memory import (
    ChannelStrategyValidationError,
    load_channel_memory,
)
from obify.intelligence.market import MarketProfileError, load_market_profile
from obify.storage import ChannelRef


class NextVideoSetupError(ValueError):
    """Raised when guided setup would risk replacing creator-owned configuration."""


@dataclass(frozen=True)
class NextVideoSetupAnswers:
    niche: str
    audience: str
    viewer_gain: str
    own_channel_id: str | None = None


def guided_setup_required(channel: ChannelRef) -> bool:
    profile_path = channel.strategy_path("strategy/market-profile.yaml")
    profile_raw = _read_yaml(profile_path)
    profile_required = not profile_raw or _is_starter_market_profile(profile_raw)
    try:
        if profile_raw:
            load_market_profile(channel)
    except MarketProfileError:
        if profile_required:
            return True
        raise

    strategy_path = channel.strategy_path("strategy/channel-strategy.yaml")
    strategy_raw = _read_yaml(strategy_path)
    strategy_required = not strategy_raw or _is_starter_channel_strategy(strategy_raw)
    try:
        if strategy_raw:
            load_channel_memory(channel)
    except ChannelStrategyValidationError:
        if strategy_required:
            return True
        raise
    return profile_required or strategy_required


def apply_guided_next_video_setup(
    channel: ChannelRef,
    answers: NextVideoSetupAnswers,
) -> tuple[Path, Path]:
    niche = _required(answers.niche, "channel topic")
    audience = _required(answers.audience, "target audience")
    viewer_gain = _required(answers.viewer_gain, "viewer gain")
    own_channel_id = answers.own_channel_id.strip() if answers.own_channel_id else None

    profile_path = channel.strategy_path("strategy/market-profile.yaml")
    profile_raw = _read_yaml(profile_path)
    configure_profile = not profile_raw or _is_starter_market_profile(profile_raw)
    if not configure_profile:
        load_market_profile(channel)
    profile = {
        "schema_version": 1,
        "channel_id": channel.channel_id,
        "niche": niche,
        "audience": audience,
        "language": "en",
        "regions": [],
        "formats": ["long_form"],
        "horizon_days": 90,
        "seed_topics": [niche],
        "seed_queries": [],
        "exclusions": [],
        "own_channel_id": own_channel_id,
        "tracked_channel_ids": [],
        "objectives": [f"Find next-video opportunities that help {audience} {viewer_gain}"],
        "max_queries": 20,
        "metadata": {
            "setup_state": "configured",
            "setup_source": "next_video_wizard",
        },
    }

    strategy_path = channel.strategy_path("strategy/channel-strategy.yaml")
    strategy = _read_yaml(strategy_path)
    if not strategy:
        strategy = _starter_channel_strategy(channel.channel_id)
    configure_strategy = _is_starter_channel_strategy(strategy)
    if configure_strategy:
        strategy["channel_promise"] = viewer_gain
        strategy["target_audience"] = audience
        strategy["content_pillars"] = [niche]
        metadata = strategy.get("metadata")
        metadata = dict(metadata) if isinstance(metadata, dict) else {}
        metadata.update(
            {
                "setup_state": "configured",
                "setup_source": "next_video_wizard",
            }
        )
        strategy["metadata"] = metadata
    else:
        load_channel_memory(channel)

    if configure_profile:
        _atomic_yaml_write(profile_path, profile)
    if configure_strategy:
        _atomic_yaml_write(strategy_path, strategy)
    return strategy_path, profile_path


def _starter_channel_strategy(channel_id: str) -> dict:
    return {
        "schema_version": 1,
        "document_version": 1,
        "channel_id": channel_id,
        "channel_promise": "",
        "target_audience": "",
        "content_pillars": [],
        "exclusions": [],
        "preferred_formats": ["long_form"],
        "duration_bands_sec": [],
        "voice_principles": [],
        "evidence_principles": [],
        "visual_principles": [],
        "packaging_principles": [],
        "retention_principles": [],
        "goals": [],
        "priorities": [],
        "metadata": {"setup_state": "starter"},
        "selected_opportunity_id": None,
        "opportunities": [],
    }


def _is_starter_market_profile(raw: dict) -> bool:
    metadata = raw.get("metadata")
    if isinstance(metadata, dict) and metadata.get("setup_state") == "starter":
        return True
    return (
        not str(raw.get("niche") or "").strip()
        and not str(raw.get("audience") or "").strip()
        and not raw.get("seed_topics")
        and not raw.get("seed_queries")
        and not raw.get("tracked_channel_ids")
        and not raw.get("own_channel_id")
    )


def _is_starter_channel_strategy(raw: dict) -> bool:
    metadata = raw.get("metadata")
    if isinstance(metadata, dict):
        state = metadata.get("setup_state")
        if state == "starter":
            return True
        if state == "configured":
            return False
    promise = str(raw.get("channel_promise") or "")
    audience = str(raw.get("target_audience") or "")
    return (
        promise.startswith("Create clear, useful videos for ")
        and audience == "viewers looking for clear explanations and strong storytelling"
        and not raw.get("content_pillars")
    )


def _read_yaml(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise NextVideoSetupError(f"Could not read {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise NextVideoSetupError(f"{path} must contain a YAML mapping.")
    return dict(raw)


def _atomic_yaml_write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.next-video.tmp")
    encoded = yaml.safe_dump(payload, sort_keys=False, allow_unicode=True)
    try:
        temporary.write_text(encoded, encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _required(value: str, label: str) -> str:
    resolved = value.strip()
    if not resolved:
        raise NextVideoSetupError(f"{label} cannot be empty")
    return resolved
