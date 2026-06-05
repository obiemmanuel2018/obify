from pathlib import Path

import pytest

from obify.presentation.communication import (
    CommunicationIntentPlan,
    CommunicationJob,
    SceneCommunicationIntent,
)
from obify.presentation.models import PresentationError


def test_communication_intent_plan_serializes_semantic_jobs() -> None:
    plan = CommunicationIntentPlan(
        version=1,
        content_mode="news",
        format_profile="reported_update",
        scenes=(
            SceneCommunicationIntent(
                scene_id="scene-01",
                purpose="Open the verified headline.",
                jobs=(
                    CommunicationJob(
                        id="scene-01-headline",
                        type="headline",
                        priority="primary",
                        text="Control Follows the Company",
                    ),
                    CommunicationJob(
                        id="scene-01-source",
                        type="source_citation",
                        priority="secondary",
                        text="Commerce/BIS guidance",
                        source_ids=("source_29",),
                        props={"reference": Path("cache/research/sources.json")},
                    ),
                    CommunicationJob(
                        id="scene-01-claim",
                        type="verified_claim",
                        text="Licensing applies by headquarters or parent company.",
                        claim_ids=("claim_source_29",),
                        source_ids=("source_29",),
                    ),
                ),
            ),
        ),
        metadata={"channel": "the-friday-ledger"},
    )

    assert plan.to_dict() == {
        "version": 1,
        "content_mode": "news",
        "format_profile": "reported_update",
        "scenes": [
            {
                "scene_id": "scene-01",
                "purpose": "Open the verified headline.",
                "jobs": [
                    {
                        "id": "scene-01-headline",
                        "type": "headline",
                        "priority": "primary",
                        "text": "Control Follows the Company",
                    },
                    {
                        "id": "scene-01-source",
                        "type": "source_citation",
                        "priority": "secondary",
                        "text": "Commerce/BIS guidance",
                        "source_ids": ["source_29"],
                        "props": {"reference": "cache/research/sources.json"},
                    },
                    {
                        "id": "scene-01-claim",
                        "type": "verified_claim",
                        "priority": "secondary",
                        "text": "Licensing applies by headquarters or parent company.",
                        "claim_ids": ["claim_source_29"],
                        "source_ids": ["source_29"],
                    },
                ],
            },
        ],
        "metadata": {"channel": "the-friday-ledger"},
    }


def test_communication_jobs_flatten_from_episode_plan() -> None:
    headline = CommunicationJob(
        id="scene-01-headline",
        type="headline",
        priority="primary",
        text="Control Follows the Company",
    )
    source = CommunicationJob(
        id="scene-01-source",
        type="source_citation",
        source_ids=("source_29",),
    )
    plan = CommunicationIntentPlan(
        version=1,
        content_mode="news",
        format_profile="reported_update",
        scenes=(
            SceneCommunicationIntent(
                scene_id="scene-01",
                jobs=(headline, source),
            ),
        ),
    )

    assert plan.jobs() == (headline, source)


def test_verified_claim_requires_claim_ids() -> None:
    with pytest.raises(PresentationError, match="verified_claim.*require claim_ids"):
        CommunicationJob(
            id="claim",
            type="verified_claim",
            text="A claim without provenance.",
        )


def test_source_citation_requires_source_ids() -> None:
    with pytest.raises(PresentationError, match="source_citation.*require source_ids"):
        CommunicationJob(
            id="source",
            type="source_citation",
            text="Reuters",
        )


def test_quote_requires_quote_ids() -> None:
    with pytest.raises(PresentationError, match="quote.*require quote_ids"):
        CommunicationJob(
            id="quote",
            type="quote",
            text="A quoted line.",
        )


def test_communication_plan_rejects_duplicate_scene_ids() -> None:
    scene = SceneCommunicationIntent(scene_id="scene-01")

    with pytest.raises(PresentationError, match="duplicate communication intent plan scene"):
        CommunicationIntentPlan(
            version=1,
            content_mode="news",
            format_profile="reported_update",
            scenes=(scene, scene),
        )


def test_communication_plan_rejects_duplicate_job_ids_across_scenes() -> None:
    job = CommunicationJob(id="headline", type="headline", text="Headline")

    with pytest.raises(PresentationError, match="duplicate communication intent plan communication job"):
        CommunicationIntentPlan(
            version=1,
            content_mode="news",
            format_profile="reported_update",
            scenes=(
                SceneCommunicationIntent(scene_id="scene-01", jobs=(job,)),
                SceneCommunicationIntent(scene_id="scene-02", jobs=(job,)),
            ),
        )


def test_communication_job_rejects_unknown_type() -> None:
    with pytest.raises(PresentationError, match="unsupported communication job type"):
        CommunicationJob(
            id="unknown",
            type="lower_third",  # type: ignore[arg-type]
        )
