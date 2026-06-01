from obify.presentation import (
    PresentationHistory,
    PresentationHistoryEntry,
    PresentationPlan,
    ResolvedScenePresentation,
    evaluate_presentation_variation,
)


def test_variation_report_warns_on_recent_episode_similarity():
    plan = PresentationPlan(
        version=1,
        template_family="documentary",
        style_pack="documentary_editorial",
        seed="episode-02",
        scenes=(
            ResolvedScenePresentation("s1", "full_frame_visual", "slow_push"),
            ResolvedScenePresentation("s2", "archive_focus", "captioned_photo"),
            ResolvedScenePresentation("s3", "map_focus", "location_reveal"),
        ),
    )
    history = PresentationHistory(
        entries=(
            PresentationHistoryEntry(
                "episode-01",
                ("full_frame_visual", "archive_focus", "map_focus"),
                style_pack="documentary_editorial",
            ),
        )
    )

    report = evaluate_presentation_variation(plan, history, episode_id="episode-02")

    assert report.closest_episode_id == "episode-01"
    assert report.closest_episode_similarity == 1.0
    assert report.warnings[0].check == "episode_similarity"
