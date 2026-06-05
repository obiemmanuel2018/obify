from obify.presentation.communication import (
    CommunicationIntentPlan,
    CommunicationJob,
    SceneCommunicationIntent,
)
from obify.presentation.profiles import load_builtin_format_profiles
from obify.presentation.text_shaping import TEXT_SHAPER_VERSION, shape_communication_text


def _profile(profile_id: str = "reported_update"):
    profile = load_builtin_format_profiles("news").profile(profile_id)
    assert profile is not None
    return profile


def test_text_shaper_condenses_multi_source_citation() -> None:
    intent = CommunicationIntentPlan(
        version=1,
        content_mode="news",
        format_profile="reported_update",
        scenes=(
            SceneCommunicationIntent(
                scene_id="scene-01",
                jobs=(
                    CommunicationJob(
                        id="source",
                        type="source_citation",
                        text=(
                            "Commerce and BIS guidance: Al Jazeera report citing "
                            "Commerce/BIS guidance and Reuters first reporting the update"
                        ),
                        source_ids=("source-01",),
                    ),
                ),
            ),
        ),
    )

    shaped = shape_communication_text(intent, _profile())
    job = shaped.scenes[0].jobs[0]

    assert job.text == "Al Jazeera / Reuters via Commerce/BIS"
    assert job.metadata["raw_text"].startswith("Commerce and BIS guidance")
    assert job.metadata["text_shaper"] == TEXT_SHAPER_VERSION
    assert shaped.metadata["text_shaper"] == TEXT_SHAPER_VERSION


def test_text_shaper_preserves_clean_source_context() -> None:
    intent = CommunicationIntentPlan(
        version=1,
        content_mode="news",
        format_profile="reported_update",
        scenes=(
            SceneCommunicationIntent(
                scene_id="scene-01",
                jobs=(
                    CommunicationJob(
                        id="source",
                        type="source_citation",
                        text="Reuters: Commerce guidance update",
                        source_ids=("source-01",),
                    ),
                ),
            ),
        ),
    )

    shaped = shape_communication_text(intent, _profile())

    assert shaped.scenes[0].jobs[0].text == "Reuters: Commerce guidance update"


def test_text_shaper_shortens_claim_before_layout_truncation() -> None:
    intent = CommunicationIntentPlan(
        version=1,
        content_mode="news",
        format_profile="reported_update",
        scenes=(
            SceneCommunicationIntent(
                scene_id="scene-01",
                jobs=(
                    CommunicationJob(
                        id="claim",
                        type="verified_claim",
                        text="headquarters in China advanced AI-chip licensing requirements apply",
                        claim_ids=("claim-01",),
                        source_ids=("source-01",),
                    ),
                ),
            ),
        ),
    )

    shaped = shape_communication_text(intent, _profile())
    job = shaped.scenes[0].jobs[0]

    assert job.text == "China HQ can trigger chip licensing"
    assert len(job.text) <= _profile().text_limits.fact_value


def test_text_shaper_rewrites_common_policy_claims() -> None:
    intent = CommunicationIntentPlan(
        version=1,
        content_mode="news",
        format_profile="reported_update",
        scenes=(
            SceneCommunicationIntent(
                scene_id="scene-01",
                jobs=(
                    CommunicationJob(
                        id="claim-1",
                        type="verified_claim",
                        text="scrapped before it took effect AI Diffusion Framework",
                        claim_ids=("claim-1",),
                        source_ids=("source-1",),
                    ),
                    CommunicationJob(
                        id="claim-2",
                        type="verified_claim",
                        text="outside mainland China licensing requirements can still apply",
                        claim_ids=("claim-2",),
                        source_ids=("source-1",),
                    ),
                    CommunicationJob(
                        id="claim-3",
                        type="verified_claim",
                        text="not, by itself, evidence of immediate revenue damage, shipment delays, or a measurable market hit compliance posture",
                        claim_ids=("claim-3",),
                        source_ids=("source-1",),
                    ),
                    CommunicationJob(
                        id="claim-4",
                        type="verified_claim",
                        text="earlier licence requirements still apply practical uncertainty for companies",
                        claim_ids=("claim-4",),
                        source_ids=("source-1",),
                    ),
                    CommunicationJob(
                        id="claim-5",
                        type="verified_claim",
                        text="is the customer outside China independent customer screening question",
                        claim_ids=("claim-5",),
                        source_ids=("source-1",),
                    ),
                    CommunicationJob(
                        id="claim-6",
                        type="verified_claim",
                        text="corporate parentage the test looks beyond geography",
                        claim_ids=("claim-6",),
                        source_ids=("source-1",),
                    ),
                    CommunicationJob(
                        id="claim-7",
                        type="verified_claim",
                        text="customer screening, licence applications, or public risk disclosures Second",
                        claim_ids=("claim-7",),
                        source_ids=("source-1",),
                    ),
                ),
            ),
        ),
    )

    shaped = shape_communication_text(intent, _profile())

    assert [job.text for job in shaped.scenes[0].jobs] == [
        "AI framework was scrapped before launch",
        "Licensing can apply outside mainland China",
        "No proven market hit yet",
        "Earlier license rules still apply",
        "Is the buyer independent?",
        "Parentage matters more than geography",
        "Watch screening and disclosures",
    ]


def test_text_shaper_leaves_clean_headline_unchanged() -> None:
    job = CommunicationJob(
        id="headline",
        type="headline",
        priority="primary",
        text="Control Follows the Company",
    )
    intent = CommunicationIntentPlan(
        version=1,
        content_mode="news",
        format_profile="reported_update",
        scenes=(SceneCommunicationIntent(scene_id="scene-01", jobs=(job,)),),
    )

    shaped = shape_communication_text(intent, _profile())

    assert shaped.scenes[0].jobs[0] == job
