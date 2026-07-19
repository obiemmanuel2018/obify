from __future__ import annotations

from dataclasses import dataclass

from obify.domain.market_catalog import MarketEvidenceCatalog
from obify.intelligence.strategy.opportunity_scoring import TopicReference


@dataclass(frozen=True)
class OwnChannelGrounding:
    """Public own-upload references kept separate from market evidence."""

    own_channel_id: str | None
    video_ids: tuple[str, ...] = ()
    references: tuple[TopicReference, ...] = ()
    warnings: tuple[str, ...] = ()

    @property
    def grounded(self) -> bool:
        return self.own_channel_id is not None and bool(self.references)


def build_own_channel_grounding(catalog: MarketEvidenceCatalog) -> OwnChannelGrounding:
    """Build title references for the creator's own public uploads."""

    own_channel_id = catalog.own_channel_id
    if own_channel_id is None:
        return OwnChannelGrounding(own_channel_id=None)

    mapped_ids = catalog.tracked_channel_video_ids.get(own_channel_id, ())
    video_ids = tuple(
        dict.fromkeys(
            (
                *mapped_ids,
                *(video.video_id for video in catalog.videos if video.channel_id == own_channel_id),
            )
        )
    )
    video_by_id = {
        video.video_id: video for video in catalog.videos if video.channel_id == own_channel_id
    }
    references = tuple(
        TopicReference(
            reference_id=f"youtube-own:{video_id}",
            text=video_by_id[video_id].title,
            source="own_channel_upload",
            coverage_text=" ".join(
                (video_by_id[video_id].title, video_by_id[video_id].description)
            ),
        )
        for video_id in video_ids
        if video_id in video_by_id and video_by_id[video_id].title.strip()
    )
    warnings: list[str] = []
    missing = tuple(video_id for video_id in video_ids if video_id not in video_by_id)
    if missing:
        warnings.append(
            f"{len(missing)} own-channel upload(s) were unavailable during catalog enrichment."
        )
    if not references:
        warnings.append(
            "The configured own channel had no available public upload titles in this scan."
        )
    return OwnChannelGrounding(
        own_channel_id=own_channel_id,
        video_ids=video_ids,
        references=references,
        warnings=tuple(warnings),
    )
