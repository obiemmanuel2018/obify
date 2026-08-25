from __future__ import annotations

from obify.agents.compliance import compliance_runtime_fingerprint


def test_agent_runtime_fingerprints_are_stage_scoped() -> None:
    assert compliance_runtime_fingerprint("voiceover_direction") != compliance_runtime_fingerprint(
        "visual"
    )


def test_unknown_stage_retains_broad_runtime_fingerprint() -> None:
    assert compliance_runtime_fingerprint("unknown-stage") == compliance_runtime_fingerprint(None)
