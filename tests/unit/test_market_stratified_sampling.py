from __future__ import annotations

from obify.domain.market_evidence import MarketEvidenceItem
from obify.intelligence.market.analysis.topic_clustering import _stratified_sample


def test_stratified_sample_covers_queries_formats_age_bands_and_channels() -> None:
    items = (
        _item("a", "one", "q1", "long_form", "2026-07-20T00:00:00Z"),
        _item("b", "one", "q1", "long_form", "2026-06-25T00:00:00Z"),
        _item("c", "two", "q1", "long_form", "2026-05-25T00:00:00Z"),
        _item("d", "three", "q2", "long_form", "2026-07-19T00:00:00Z"),
        _item("e", "four", "q2", "short_duration_candidate", "2026-06-20T00:00:00Z"),
        _item("f", "five", "q3", "short_duration_candidate", "2026-05-20T00:00:00Z"),
    )

    selected, omitted = _stratified_sample(
        items,
        limit=6,
        generated_at="2026-07-22T00:00:00Z",
        horizon_days=90,
    )

    assert omitted == ()
    assert {query for item in selected for query in item.query_ids} == {"q1", "q2", "q3"}
    assert {item.content_format for item in selected} == {
        "long_form",
        "short_duration_candidate",
    }
    assert len({item.channel_id for item in selected}) == 5


def _item(
    record_id: str,
    channel_id: str,
    query_id: str,
    content_format: str,
    published_at: str,
) -> MarketEvidenceItem:
    return MarketEvidenceItem(
        record_id=record_id,
        video_id=record_id,
        channel_id=channel_id,
        title=record_id,
        description="",
        published_at=published_at,
        source_url=f"https://youtube.test/{record_id}",
        query_ids=(query_id,),
        content_format=content_format,
    )
