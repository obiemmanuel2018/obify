from __future__ import annotations

from obify.agents.compliance import compliance_runtime_fingerprint
from obify.domain import SoundDirectionPlan
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.runtime.cache import stamp_stage_cache_metadata


def test_agent_runtime_fingerprints_are_stage_scoped() -> None:
    assert compliance_runtime_fingerprint("voiceover_direction") != compliance_runtime_fingerprint(
        "visual"
    )


def test_unknown_stage_retains_broad_runtime_fingerprint() -> None:
    assert compliance_runtime_fingerprint("unknown-stage") == compliance_runtime_fingerprint(None)


def test_sound_direction_output_can_be_stamped_for_stage_cache() -> None:
    state = PipelineState().with_sound_direction(SoundDirectionPlan())

    updated = stamp_stage_cache_metadata(
        state,
        stage_name="sound_direction",
        input_fingerprint="sound-direction-fingerprint",
    )

    assert updated.sound_direction is not None
    assert updated.sound_direction.metadata["stage_cache"] == {
        "schema": 2,
        "stage": "sound_direction",
        "input_fingerprint": "sound-direction-fingerprint",
    }
