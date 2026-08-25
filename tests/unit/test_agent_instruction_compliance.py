from __future__ import annotations

from pathlib import Path

import pytest

from obify.agents import AgentInput, AgentResult
from obify.agents.compliance import (
    AgentComplianceReport,
    ComplianceViolation,
    CompliantAgent,
    ModelComplianceReviewer,
    instruction_bundle,
)
from obify.app.projects import load_project_config
from obify.domain import EpisodePlan, ScriptPlan, ScriptSegment
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.quality.script_quality import build_script_quality_report


class _CyclingAgent:
    role = "scene_writer"
    name = "cycling_writer"

    def __init__(self, results: list[AgentResult]):
        self.results = results
        self.inputs: list[AgentInput] = []

    def run(self, inputs: AgentInput) -> AgentResult:
        self.inputs.append(inputs)
        return self.results[min(len(self.inputs) - 1, len(self.results) - 1)]


class _Reviewer:
    name = "independent_reviewer"

    def __init__(self, reports: list[AgentComplianceReport]):
        self.reports = reports
        self.calls = 0

    def review(self, inputs, result, bundle, deterministic):
        del inputs, result, bundle, deterministic
        report = self.reports[min(self.calls, len(self.reports) - 1)]
        self.calls += 1
        return report


class _MetadataClient:
    def run(self, **kwargs):
        del kwargs
        return {
            "status": "compliant",
            "score": 0.91,
            "violations": [],
            "summary": "The concrete hook and payoff follow the supplied direction.",
            "metadata": {
                "provider_api_latency_sec": 1.2,
                "provider_delivery_status": "confirmed",
            },
        }

def _writer_result(text: str) -> AgentResult:
    return AgentResult(
        intent={
            "segments": [
                {
                    "text": text,
                    "visual_anchor": "One person holds a root while the group waits.",
                }
            ]
        }
    )


def test_instruction_bundle_numbers_override_and_omits_agent_runtime_config() -> None:
    inputs = AgentInput(
        role="scene_writer",
        task="Write the episode.",
        context={
            "settings": {
                "agents": {
                    "compliance": {"mode": "hybrid"},
                    "timeout_sec": 900,
                    "prompt_overrides": {
                        "scene_writer": "Use dry wit. Never invent named people."
                    },
                }
            }
        },
        constraints=("End on the opening image.",),
    )

    bundle = instruction_bundle(inputs)

    assert bundle.has_override is True
    assert any(item.requirement_id == "OVERRIDE-001" for item in bundle.requirements)
    serialized = str(bundle.requirements)
    assert "Use dry wit" in serialized
    assert "timeout_sec" not in serialized
    assert "compliance" not in serialized


def test_hybrid_wrapper_repairs_once_and_selects_improved_candidate() -> None:
    primary = _CyclingAgent(
        [_writer_result("The oldest food safety system saved humanity."), _writer_result("One person takes a bite. The group waits.")]
    )
    revise = AgentComplianceReport(
        status="revise",
        score=0.4,
        violations=(
            ComplianceViolation(
                "OVERRIDE-001",
                "warning",
                "Unsupported universal claim.",
                repair_instruction="Use a narrow role-based human situation.",
            ),
        ),
    )
    compliant = AgentComplianceReport(status="compliant", score=0.95)
    reviewer = _Reviewer([revise, compliant])
    agent = CompliantAgent(primary=primary, reviewer=reviewer, mode="hybrid")

    result = agent.run(
        AgentInput(
            role="scene_writer",
            task="Write a hook.",
            context={"settings": {"agents": {"prompt_overrides": {"scene_writer": "Avoid universal claims."}}}},
        )
    )

    assert len(primary.inputs) == 2
    assert result.metadata["compliance_repair_attempted"] is True
    assert result.metadata["compliance_selected_candidate"] == "repair"
    assert result.metadata["compliance_status"] == "instruction_compliant"


def test_failed_compliance_repair_continues_with_instruction_risk() -> None:
    primary = _CyclingAgent([_writer_result("The oldest system saved humanity.")])
    revise = AgentComplianceReport(
        status="revise",
        score=0.3,
        violations=(
            ComplianceViolation(
                "CORE-002",
                "warning",
                "Unsupported scale claim.",
                repair_instruction="Narrow the claim.",
            ),
        ),
    )
    agent = CompliantAgent(primary=primary, reviewer=_Reviewer([revise, revise]), mode="hybrid")

    result = agent.run(
        AgentInput(role="scene_writer", task="Write.", context={"settings": {}})
    )

    assert len(primary.inputs) == 2
    assert result.intent
    assert result.metadata["compliance_status"] == "accepted_with_instruction_risk"


def test_model_compliance_reviewer_ignores_provider_transport_metadata() -> None:
    inputs = AgentInput(role="scene_writer", task="Write.", context={"settings": {}})
    reviewer = ModelComplianceReviewer(
        client=_MetadataClient(), model="review-model", provider="test"
    )

    report = reviewer.review(
        inputs,
        _writer_result("One person takes a bite. The group waits."),
        instruction_bundle(inputs),
        AgentComplianceReport(status="compliant", score=1.0),
    )

    assert report.status == "compliant"
    assert report.score == 0.91


def test_hybrid_review_failure_is_unscored_instead_of_perfect() -> None:
    class _BrokenReviewer:
        name = "broken_reviewer"

        def review(self, *args):
            del args
            raise ValueError("bad reviewer payload")

    agent = CompliantAgent(
        primary=_CyclingAgent(
            [_writer_result("One person takes a bite. The group waits.")]
        ),
        reviewer=_BrokenReviewer(),
        mode="hybrid",
    )

    result = agent.run(
        AgentInput(role="scene_writer", task="Write.", context={"settings": {}})
    )

    assert result.metadata["compliance_status"] == "accepted_with_instruction_risk"
    assert result.metadata["compliance_score"] is None


def test_scene_writer_flags_planned_cold_open_when_it_is_appended() -> None:
    primary = _CyclingAgent(
        [
            AgentResult(
                intent={
                    "segments": [
                        {
                            "text": "This is an explanation of food knowledge.",
                            "visual_anchor": "Tools.",
                        },
                        {
                            "text": "A hungry person takes one bite while the waiting group watches.",
                            "visual_anchor": "Root.",
                        },
                    ]
                }
            ),
            _writer_result(
                "A hungry person takes one bite while the waiting group watches."
            ),
        ]
    )
    agent = CompliantAgent(primary=primary, reviewer=None, mode="deterministic")

    result = agent.run(
        AgentInput(
            role="scene_writer",
            task="Write.",
            context={
                "settings": {},
                "retention": {
                    "opening_hook": "A hungry person takes one bite while the group waits."
                },
            },
        )
    )

    assert result.metadata["compliance_repair_attempted"] is True
    assert result.metadata["compliance_selected_candidate"] == "repair"
    assert result.metadata["compliance_candidates"]["repair"]["status"] == "compliant"

def test_compliance_config_rejects_unknown_fields_and_invalid_mode(tmp_path: Path) -> None:
    channel = tmp_path / "channel"
    video = channel / "videos" / "episode"
    video.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        "agents:\n  compliance:\n    mode: hybrid\n    retries: 3\n", encoding="utf-8"
    )
    (video / "obify.yaml").write_text("title: Test\n", encoding="utf-8")

    with pytest.raises(ValueError, match="unknown field.*retries"):
        load_project_config(video)

    (channel / "channel.yaml").write_text(
        "agents:\n  compliance:\n    mode: unknown\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="off, deterministic, or hybrid"):
        load_project_config(video)


def test_poison_script_regression_flags_corruption_scale_lecture_and_teaser(
    tmp_path: Path,
) -> None:
    script = ScriptPlan(
        title="The Poison Testers Who Saved Humanity",
        synopsis="\ufeff# Create a documentary about poison testers.",
        segments=(
            ScriptSegment("seg-001", "scene-001", "One person takes a bite while the group waits.", metadata={"visual_anchor": "A root and waiting faces."}),
            ScriptSegment("seg-002", "scene-002", "This is the story of how they built the first food knowledge.", metadata={"visual_anchor": "A bowl near a fire."}),
            ScriptSegment("seg-003", "scene-003", "Archaeology gives us evidence of plants.", metadata={"visual_anchor": "Charred seeds."}),
            ScriptSegment("seg-004", "scene-004", "Research shows preparation mattered.", metadata={"visual_anchor": "Hands grinding roots."}),
            ScriptSegment("seg-005", "scene-005", "The lesson survived in memory.", metadata={"visual_anchor": "A group around a fire."}),
            ScriptSegment("seg-006", "scene-006", "Next episode: ancient skull surgery.", metadata={"visual_anchor": "A stone tool."}),
        ),
    )
    state = PipelineState(
        episode=EpisodePlan(episode_id="poison", title=script.title),
        script=script,
    )

    report = build_script_quality_report(
        PipelineContext(project_root=tmp_path, episode_id="poison", settings={}),
        state,
    )
    codes = {item["code"] for item in report["findings"]}

    assert "corrupt_text" in codes
    assert "prompt_leaked_into_synopsis" in codes
    assert "unsupported_scale_claim" in codes
    assert "premature_thesis" in codes
    assert "lecture_like_middle" in codes
    assert "closing_payoff_mismatch" not in codes  # no retention plan was supplied


def test_script_quality_flags_planned_cold_open_appended_after_payoff(
    tmp_path: Path,
) -> None:
    from obify.domain import RetentionPlan

    script = ScriptPlan(
        title="How Dangerous Food Became Dinner",
        segments=(
            ScriptSegment(
                "seg-001",
                "scene-001",
                "This is not a story about one person. Communities developed food knowledge.",
                metadata={"visual_anchor": "Tools."},
            ),
            ScriptSegment(
                "seg-002",
                "scene-002",
                "Evidence accumulates through preparation and memory.",
                metadata={"visual_anchor": "A bowl."},
            ),
            ScriptSegment(
                "seg-003",
                "scene-003",
                "A hungry person takes one bite while the group waits in silence.",
                metadata={"visual_anchor": "A root."},
            ),
        ),
    )
    state = PipelineState(
        episode=EpisodePlan(episode_id="poison", title=script.title),
        retention=RetentionPlan(
            core_question="Who became the evidence?",
            opening_hook="A hungry person takes one bite while the group waits.",
            viewer_implication="The meal depends on inherited knowledge.",
            closing_payoff="The opening bite becomes inherited food knowledge.",
        ),
        script=script,
    )

    report = build_script_quality_report(
        PipelineContext(project_root=tmp_path, episode_id="poison", settings={}),
        state,
    )

    finding = next(
        item for item in report["findings"]
        if item["code"] == "misplaced_opening_hook"
    )
    assert finding["segment_id"] == "seg-003"
    assert finding["severity"] == "error"


def test_script_quality_does_not_enforce_generic_deterministic_retention_guidance(
    tmp_path: Path,
) -> None:
    from obify.domain import RetentionPlan

    script = ScriptPlan(
        title="Did Pele Really Stop a War?",
        segments=(
            ScriptSegment(
                "seg-001",
                "scene-001",
                "The story is usually told in one clean sentence: Pelé stopped a war.",
                metadata={"visual_anchor": "A stadium under wartime headlines."},
            ),
            ScriptSegment(
                "seg-002",
                "scene-002",
                "The opening image is memorable, but the evidence is less cinematic.",
                metadata={"visual_anchor": "A newspaper archive."},
            ),
        ),
    )
    state = PipelineState(
        episode=EpisodePlan(episode_id="pele", title=script.title),
        retention=RetentionPlan(
            core_question="What is really happening?",
            opening_hook="Start with a concrete doorway into the story.",
            viewer_implication="Show why the evidence matters.",
            closing_payoff="Return to the opening image and make it mean something different.",
            metadata={"source": "deterministic"},
        ),
        script=script,
    )

    report = build_script_quality_report(
        PipelineContext(project_root=tmp_path, episode_id="pele", settings={}),
        state,
    )

    codes = {item["code"] for item in report["findings"]}
    assert "misplaced_opening_hook" not in codes
    assert "retention_hook_mismatch" not in codes
    assert "closing_payoff_mismatch" not in codes


def test_compliance_modes_control_review_and_repair_cost() -> None:
    clean = _writer_result("One person takes a bite. The group waits.")
    risky = _writer_result("The oldest system saved humanity.")

    off_primary = _CyclingAgent([risky])
    off = CompliantAgent(primary=off_primary, reviewer=_Reviewer([]), mode="off")
    off_result = off.run(AgentInput(role="scene_writer", task="Write.", context={"settings": {}}))
    assert len(off_primary.inputs) == 1
    assert "compliance_status" not in off_result.metadata

    deterministic_primary = _CyclingAgent([clean])
    deterministic_reviewer = _Reviewer([])
    deterministic = CompliantAgent(
        primary=deterministic_primary,
        reviewer=deterministic_reviewer,
        mode="deterministic",
    )
    deterministic_result = deterministic.run(
        AgentInput(role="scene_writer", task="Write.", context={"settings": {}})
    )
    assert len(deterministic_primary.inputs) == 1
    assert deterministic_reviewer.calls == 0
    assert deterministic_result.metadata["compliance_status"] == "instruction_compliant"

    hybrid_primary = _CyclingAgent([clean])
    hybrid_reviewer = _Reviewer([AgentComplianceReport(status="compliant", score=0.95)])
    hybrid = CompliantAgent(
        primary=hybrid_primary,
        reviewer=hybrid_reviewer,
        mode="hybrid",
    )
    hybrid.run(AgentInput(role="scene_writer", task="Write.", context={"settings": {}}))
    assert hybrid_reviewer.calls == 1
