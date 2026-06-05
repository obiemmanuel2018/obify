import json

import pytest

from obify.presentation.communication import (
    CommunicationIntentPlan,
    CommunicationJob,
    SceneCommunicationIntent,
)
from obify.presentation.contract import (
    PresentationContractError,
    build_presentation_contract,
    write_presentation_contract,
)
from obify.presentation.grammar import ChannelPresentationGrammar
from obify.presentation.layout import compile_episode_layout_plan
from obify.presentation.planner import plan_presentation_jobs
from obify.presentation.profiles import FormatProfile, load_builtin_format_profiles


def _intent() -> CommunicationIntentPlan:
    return CommunicationIntentPlan(
        version=1,
        content_mode="news",
        format_profile="reported_update",
        scenes=(
            SceneCommunicationIntent(
                scene_id="scene-01",
                jobs=(
                    CommunicationJob(
                        id="headline",
                        type="headline",
                        priority="primary",
                        text="Control Follows the Company",
                    ),
                    CommunicationJob(
                        id="source",
                        type="source_citation",
                        priority="secondary",
                        source_ids=("source_29",),
                    ),
                ),
            ),
        ),
    )


def _profile() -> FormatProfile:
    profile = load_builtin_format_profiles("news").profile("reported_update")
    assert profile is not None
    return profile


def _contract():
    intent = _intent()
    profile = _profile()
    grammar = ChannelPresentationGrammar(
        density="low_to_medium",
        max_active_overlays=1,
        source_policy="visible",
        motion_style="restrained",
    )
    draft = plan_presentation_jobs(intent, profile, grammar)
    layout = compile_episode_layout_plan(draft, intent, profile)
    return build_presentation_contract(
        intent,
        profile,
        grammar,
        draft,
        layout,
        metadata={"channel": "the-friday-ledger"},
    )


def test_presentation_contract_serializes_operating_system_payload() -> None:
    contract = _contract()

    payload = contract.to_dict()

    assert payload["version"] == 1
    assert payload["content_mode"] == "news"
    assert payload["format_profile"] == "reported_update"
    assert payload["metadata"] == {"channel": "the-friday-ledger"}
    assert payload["communication"]["scenes"][0]["jobs"][0]["id"] == "headline"
    assert payload["profile"]["preferred_patterns"]["headline"] == "headline_card"
    assert payload["grammar"]["source_policy"] == "visible"
    assert payload["draft"]["scenes"][0]["base_pattern"] == "headline_card"
    assert payload["layout"]["scenes"][0]["elements"][0]["zone_id"] == "headline_main"


def test_presentation_contract_rejects_mismatched_profile() -> None:
    contract = _contract()
    wrong_profile = FormatProfile(
        id="market_brief",
        content_mode="news",
        allowed_jobs=("headline",),
    )

    with pytest.raises(PresentationContractError, match="format_profile must match profile"):
        build_presentation_contract(
            contract.communication,
            wrong_profile,
            contract.grammar,
            contract.draft,
            contract.layout,
        )


def test_write_presentation_contract_writes_json(tmp_path) -> None:
    contract = _contract()
    path = tmp_path / "presentation" / "contract.json"

    result = write_presentation_contract(path, contract)

    assert result == path
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["layout"]["width"] == 1920
    assert payload["layout"]["scenes"][0]["scene_id"] == "scene-01"
