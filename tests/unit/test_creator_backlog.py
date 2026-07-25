from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from obify.intelligence.strategy import creator_backlog
from obify.intelligence.strategy.creator_backlog import (
    creator_video_backlog_path,
    load_creator_video_backlog,
    mark_creator_video_episode,
    save_creator_video_choices,
)
from obify.storage import ChannelRef


def test_creator_backlog_deduplicates_choices_and_tracks_episode_creation(
    tmp_path: Path,
    monkeypatch,
) -> None:
    channel = ChannelRef(root=tmp_path / "channels" / "demo", channel_id="demo")
    previews = SimpleNamespace(
        evidence_map_id="map-1",
        previews=(
            _preview("opportunity-1", "Hidden fee"),
            _preview("opportunity-2", "Exchange-rate gap"),
        ),
    )
    monkeypatch.setattr(
        creator_backlog,
        "load_opportunity_previews",
        lambda _channel: previews,
    )

    first = save_creator_video_choices(
        channel,
        ("opportunity-1", "opportunity-2"),
        current_evidence_map_id="map-1",
        saved_at="2026-07-21T10:00:00Z",
    )
    second = save_creator_video_choices(
        channel,
        ("opportunity-2",),
        current_evidence_map_id="map-1",
        saved_at="2026-07-21T11:00:00Z",
    )
    completed = mark_creator_video_episode(channel, "opportunity-1", "hidden-fee")

    assert first.active_opportunity_id == "opportunity-1"
    assert second.active_opportunity_id == "opportunity-2"
    assert len(second.items) == 2
    assert second.items[1].saved_at == "2026-07-21T10:00:00Z"
    assert completed.document_version == 3
    assert completed.items[0].status == "episode_created"
    assert completed.items[0].episode_ids == ("hidden-fee",)
    assert load_creator_video_backlog(channel) == completed
    assert creator_video_backlog_path(channel).exists()


def _preview(opportunity_id: str, topic: str):
    return SimpleNamespace(
        opportunity_id=opportunity_id,
        preview_id=f"preview-{opportunity_id}",
        topic=topic,
        title_directions=(f"The truth about {topic}",),
        viewer_promise=f"Understand {topic}.",
        status="ready",
    )
