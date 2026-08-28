from __future__ import annotations

import hashlib
import json
import re
import time
from functools import lru_cache
from pathlib import Path
from dataclasses import asdict, dataclass, replace
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from obify.agents.base import AgentInput, AgentMessage, AgentResult, AgentRole, CreativeAgent
from obify.agents.contracts import AgentContractError
from obify.agents.providers.role_agent import (
    ModelClient,
    instructions_for_role,
    parse_json_response,
)


ComplianceStatus = Literal["compliant", "revise", "review_unavailable"]


@dataclass(frozen=True)
class InstructionRequirement:
    requirement_id: str
    source: str
    priority: Literal["hard", "creative"]
    text: str


@dataclass(frozen=True)
class InstructionBundle:
    role: AgentRole
    requirements: tuple[InstructionRequirement, ...]
    fingerprint: str
    has_override: bool = False


@dataclass(frozen=True)
class ComplianceViolation:
    requirement_id: str
    severity: Literal["warning", "error"]
    message: str
    evidence: str = ""
    repair_instruction: str = ""


@dataclass(frozen=True)
class AgentComplianceReport:
    status: ComplianceStatus
    score: float | None
    violations: tuple[ComplianceViolation, ...] = ()
    reviewer: str | None = None
    summary: str = ""


class ComplianceViolationOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requirement_id: str
    severity: Literal["warning", "error"]
    message: str
    evidence: str = ""
    repair_instruction: str


class ComplianceReviewOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["compliant", "revise"]
    score: float | None = Field(ge=0, le=1)
    violations: list[ComplianceViolationOutput] = Field(default_factory=list)
    summary: str


class ComplianceReviewer(Protocol):
    name: str

    def review(
        self,
        inputs: AgentInput,
        result: AgentResult,
        bundle: InstructionBundle,
        deterministic: AgentComplianceReport,
    ) -> AgentComplianceReport: ...


SUBJECTIVE_REVIEW_ROLES: frozenset[AgentRole] = frozenset(
    {
        "opportunity_strategist",
        "producer",
        "story_editor",
        "retention_director",
        "scene_writer",
        "voice_director",
        "visual_director",
        "motion_director",
        "sound_director",
        "quality_reviewer",
        "publisher",
        "packaging_reviewer",
    }
)


@dataclass(frozen=True)
class ModelComplianceReviewer:
    client: ModelClient
    model: str
    provider: str
    temperature: float = 0.0
    name: str = "instruction_compliance_reviewer"

    def review(
        self,
        inputs: AgentInput,
        result: AgentResult,
        bundle: InstructionBundle,
        deterministic: AgentComplianceReport,
    ) -> AgentComplianceReport:
        started = time.perf_counter()
        payload = {
            "target_role": inputs.role,
            "task": inputs.task,
            "requirements": [asdict(item) for item in bundle.requirements],
            "candidate_intent": result.intent,
            "deterministic_findings": [asdict(item) for item in deterministic.violations],
        }
        raw = self.client.run(
            role="quality_reviewer",
            model=self.model,
            prompt=json.dumps(payload, ensure_ascii=False, default=str),
            instructions=(
                "You are Obify's independent instruction compliance reviewer. Judge only whether the "
                "candidate follows the supplied requirements. Do not reward prose that merely claims "
                "compliance. Cite concrete output evidence, preserve hard schema/evidence boundaries, "
                "and request revision for meaningful creative misses. Return the supplied schema only."
            ),
            temperature=self.temperature,
            output_model=ComplianceReviewOutput,
            output_schema=ComplianceReviewOutput.model_json_schema(),
        )
        payload = parse_json_response(raw, provider=self.provider)
        # Model clients append transport diagnostics after validating structured
        # output. Those diagnostics belong in traces, not in the reviewer schema.
        parsed = ComplianceReviewOutput.model_validate(
            {key: value for key, value in payload.items() if key != "metadata"}
        )
        violations = tuple(
            ComplianceViolation(**item.model_dump(mode="python"))
            for item in parsed.violations
        )
        return AgentComplianceReport(
            status=parsed.status,
            score=round(parsed.score, 3),
            violations=violations,
            reviewer=self.name,
            summary=f"{parsed.summary} ({time.perf_counter() - started:.2f}s)",
        )


@dataclass(frozen=True)
class CompliantAgent:
    primary: CreativeAgent
    reviewer: ComplianceReviewer | None = None
    mode: str = "hybrid"
    name: str = "compliant_agent"

    @property
    def role(self) -> AgentRole:
        return self.primary.role

    @property
    def model(self) -> str | None:
        return getattr(self.primary, "model", None)

    @property
    def client(self) -> Any:
        return getattr(self.primary, "client", None)

    @property
    def provider(self) -> str | None:
        return getattr(self.primary, "provider", None)

    @property
    def temperature(self) -> float | None:
        return getattr(self.primary, "temperature", None)
    def run(self, inputs: AgentInput) -> AgentResult:
        if self.mode == "off" and inputs.creative_brief is None:
            return self.primary.run(inputs)
        bundle = instruction_bundle(inputs)
        initial = self.primary.run(inputs)
        initial_report = self._evaluate(inputs, initial, bundle)
        final = initial
        final_report = initial_report
        repair_attempted = False
        repair_result: AgentResult | None = None
        repair_report: AgentComplianceReport | None = None
        repair_error: str | None = None
        selection = "initial"
        if initial_report.status == "revise" or _has_unresolved_brief_alignment(
            initial_report
        ):
            repair_attempted = True
            try:
                repaired = self.primary.run(_repair_input(inputs, initial, initial_report))
                repaired_report = self._evaluate(inputs, repaired, bundle)
                repair_result = repaired
                repair_report = repaired_report
                if _report_rank(repaired_report) > _report_rank(initial_report):
                    final = repaired
                    final_report = repaired_report
                    selection = "repair"
            except Exception as exc:
                repair_error = str(exc)
                final_report = replace(
                    final_report,
                    status="review_unavailable",
                    summary=f"Repair attempt failed: {exc}",
                )
        accepted_status = (
            "instruction_compliant"
            if final_report.status == "compliant"
            else "accepted_with_instruction_risk"
        )
        messages = final.messages
        if _has_unresolved_brief_alignment(final_report):
            messages = (
                *messages,
                AgentMessage(
                    level="error",
                    code="creative_brief_alignment_failed",
                    message=(
                        "The agent did not prove alignment with the creative brief after one "
                        "complete repair attempt."
                    ),
                ),
            )
        resolved = replace(
            final,
            messages=messages,
            metadata={
                **final.metadata,
                "instruction_fingerprint": bundle.fingerprint,
                "instruction_override_applied": bundle.has_override,
                "instruction_requirement_count": len(bundle.requirements),
                "compliance_status": accepted_status,
                "compliance_score": final_report.score,
                "compliance_violations": tuple(asdict(item) for item in final_report.violations),
                "compliance_summary": final_report.summary,
                "compliance_reviewer": final_report.reviewer,
                "compliance_repair_attempted": repair_attempted,
                "compliance_selected_candidate": selection,
                "compliance_candidates": {
                    "initial": _candidate_audit(initial, initial_report),
                    "repair": (
                        _candidate_audit(repair_result, repair_report)
                        if repair_result is not None and repair_report is not None
                        else {"attempted": repair_attempted, "error": repair_error}
                    ),
                },
            },
        )
        if _has_unresolved_brief_alignment(final_report) and _fallback_policy(inputs) == "block":
            error = AgentContractError(
                f"{inputs.role} agent failed creative brief alignment after one repair attempt."
            )
            error.metadata = dict(resolved.metadata)  # type: ignore[attr-defined]
            raise error
        return resolved

    def _evaluate(
        self,
        inputs: AgentInput,
        result: AgentResult,
        bundle: InstructionBundle,
    ) -> AgentComplianceReport:
        deterministic = deterministic_compliance(inputs, result, bundle)
        should_review = (
            self.mode == "hybrid"
            and self.reviewer is not None
            and (
                bundle.has_override
                or bool(deterministic.violations)
                or inputs.role in SUBJECTIVE_REVIEW_ROLES
            )
        )
        if not should_review:
            return deterministic
        try:
            reviewed = self.reviewer.review(inputs, result, bundle, deterministic)
        except Exception as exc:
            return AgentComplianceReport(
                status="review_unavailable",
                score=None,
                violations=deterministic.violations,
                reviewer=self.reviewer.name,
                summary=f"Independent compliance review unavailable: {exc}",
            )
        violations = _dedupe_violations((*deterministic.violations, *reviewed.violations))
        return replace(
            reviewed,
            status="revise" if violations else reviewed.status,
            score=min(deterministic.score, reviewed.score) if violations else reviewed.score,
            violations=violations,
        )


def instruction_bundle(inputs: AgentInput) -> InstructionBundle:
    requirements: list[InstructionRequirement] = [
        InstructionRequirement("CORE-001", "core", "hard", "Return output matching the required schema."),
        InstructionRequirement("CORE-002", "core", "hard", "Preserve safety and evidence boundaries."),
        InstructionRequirement("CORE-003", "core", "hard", "Stay within this agent role's ownership boundary."),
    ]
    for index, text in enumerate(_instruction_lines(instructions_for_role(inputs.role)), start=1):
        requirements.append(InstructionRequirement(f"ROLE-{index:03d}", "role", "creative", text))
    requirements.append(InstructionRequirement("TASK-001", "task", "creative", inputs.task.strip()))
    for index, text in enumerate(inputs.constraints, start=1):
        if str(text).strip():
            requirements.append(
                InstructionRequirement(f"CONSTRAINT-{index:03d}", "constraint", "hard", str(text).strip())
            )
    override = _prompt_override(inputs)
    override_in_brief = bool(
        override
        and inputs.creative_brief is not None
        and any(
            directive.text.strip() == override
            for directive in inputs.creative_brief.directives
        )
    )
    legacy_override = None if override_in_brief else override
    for index, text in enumerate(_instruction_lines(legacy_override or ""), start=1):
        requirements.append(
            InstructionRequirement(f"OVERRIDE-{index:03d}", "override", "creative", text)
        )
    if inputs.creative_brief is not None:
        for directive in inputs.creative_brief.directives:
            requirements.append(
                InstructionRequirement(
                    f"BRIEF-{directive.directive_id}",
                    directive.source,
                    "hard" if directive.required else "creative",
                    directive.text,
                )
            )
    serialized = json.dumps([asdict(item) for item in requirements], sort_keys=True, ensure_ascii=False)
    return InstructionBundle(
        role=inputs.role,
        requirements=tuple(requirements),
        fingerprint=hashlib.sha256(serialized.encode("utf-8")).hexdigest(),
        has_override=bool(override),
    )


def deterministic_compliance(
    inputs: AgentInput,
    result: AgentResult,
    bundle: InstructionBundle,
) -> AgentComplianceReport:
    del bundle
    violations: list[ComplianceViolation] = []
    serialized = json.dumps(result.intent, ensure_ascii=False, default=str)
    if any(marker in serialized for marker in ("\ufeff", "ï»¿", "â€”", "â€™", "�")):
        violations.append(
            ComplianceViolation(
                "CORE-001",
                "error",
                "Output contains BOM or mojibake text.",
                repair_instruction="Remove corrupted characters and return clean UTF-8 text.",
            )
        )
    if inputs.role in {"scene_writer", "publisher", "packaging_reviewer"}:
        violations.extend(_public_claim_violations(result.intent))
    if inputs.role == "scene_writer":
        violations.extend(_scene_writer_violations(inputs, result.intent))
    violations.extend(_creative_brief_violations(inputs, result))
    violations = list(_dedupe_violations(tuple(violations)))
    score = max(0.0, 1.0 - sum(0.3 if item.severity == "error" else 0.12 for item in violations))
    return AgentComplianceReport(
        status="revise" if violations else "compliant",
        score=round(score, 3),
        violations=tuple(violations),
        reviewer="deterministic",
        summary="Deterministic instruction checks passed." if not violations else "Deterministic instruction checks found repairable violations.",
    )


_STAGE_RUNTIME_SCOPES: dict[str, tuple[str, ...]] = {
    "production_brief": ("pipeline/stages/plan/foundation", "agents/prompts/producer.md"),
    "retention": ("pipeline/stages/plan/story", "agents/prompts/retention_director.md"),
    "editorial": ("pipeline/stages/plan/story", "agents/prompts/story_editor.md"),
    "script": ("pipeline/stages/plan/story", "agents/prompts/scene_writer.md"),
    "script_quality": ("pipeline/stages/plan", "agents/prompts/quality_reviewer.md"),
    "voiceover_direction": (
        "pipeline/stages/prepare/voiceover",
        "agents/prompts/voice_director.md",
    ),
    "visual": ("pipeline/stages/prepare/visuals", "agents/prompts/visual_director.md"),
    "sound": ("pipeline/stages/prepare/sound", "agents/prompts/sound_director.md"),
    "motion": ("pipeline/stages/prepare/motion", "agents/prompts/motion_director.md"),
    "review": ("pipeline/stages/review", "agents/prompts/quality_reviewer.md"),
}


@lru_cache(maxsize=None)
def compliance_runtime_fingerprint(stage_name: str | None = None) -> str:
    """Fingerprint only the shared and stage-specific code for a cached stage."""

    root = Path(__file__).resolve().parents[1]
    common = [
        Path(__file__),
        root / "agents" / "base.py",
        root / "agents" / "contracts.py",
        root / "agents" / "providers" / "role_agent.py",
    ]
    scopes = _STAGE_RUNTIME_SCOPES.get(stage_name)
    if scopes is None:
        paths = [
            *common,
            *sorted((root / "agents" / "prompts").glob("*.md")),
            *sorted((root / "pipeline" / "stages").rglob("*.py")),
        ]
    else:
        paths = list(common)
        for scope in scopes:
            candidate = root / scope
            if candidate.is_dir():
                paths.extend(sorted(candidate.rglob("*.py")))
            elif candidate.is_file():
                paths.append(candidate)
    digest = hashlib.sha256()
    for path in paths:
        digest.update(path.relative_to(root).as_posix().encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()

def compliance_metadata(result: AgentResult) -> dict[str, Any]:
    return {
        key: result.metadata[key]
        for key in (
            "instruction_fingerprint",
            "instruction_override_applied",
            "instruction_requirement_count",
            "compliance_status",
            "compliance_score",
            "compliance_violations",
            "compliance_summary",
            "compliance_reviewer",
            "compliance_repair_attempted",
            "compliance_selected_candidate",
            "creative_brief_fingerprint",
            "creative_brief_applied_directive_ids",
            "creative_brief_decision_summary",
        )
        if key in result.metadata
    }


def _creative_brief_violations(
    inputs: AgentInput,
    result: AgentResult,
) -> tuple[ComplianceViolation, ...]:
    brief = inputs.creative_brief
    if brief is None:
        return ()
    application = result.metadata.get("creative_brief_application")
    if not isinstance(application, dict):
        return (
            ComplianceViolation(
                "BRIEF-APPLICATION",
                "error",
                "Response is missing the creative brief application trace.",
                repair_instruction=(
                    "Return brief_application with the exact brief fingerprint, every applied "
                    "required directive ID, and a short decision summary."
                ),
            ),
        )
    violations: list[ComplianceViolation] = []
    fingerprint = application.get("brief_fingerprint")
    if fingerprint != brief.fingerprint:
        violations.append(
            ComplianceViolation(
                "BRIEF-FINGERPRINT",
                "error",
                "Response used the wrong creative brief fingerprint.",
                evidence=str(fingerprint or "missing"),
                repair_instruction=f"Use this exact fingerprint: {brief.fingerprint}",
            )
        )
    raw_ids = application.get("applied_directive_ids")
    applied_ids = {
        str(item).strip()
        for item in raw_ids
        if isinstance(item, str) and item.strip()
    } if isinstance(raw_ids, list) else set()
    known_ids = {item.directive_id for item in brief.directives}
    unknown_ids = sorted(applied_ids - known_ids)
    if unknown_ids:
        violations.append(
            ComplianceViolation(
                "BRIEF-DIRECTIVES",
                "error",
                "Response claims unknown creative brief directive IDs.",
                evidence=", ".join(unknown_ids),
                repair_instruction="Use only directive IDs present in the supplied creative brief.",
            )
        )
    missing_ids = sorted(set(brief.required_directive_ids) - applied_ids)
    if missing_ids:
        violations.append(
            ComplianceViolation(
                "BRIEF-DIRECTIVES",
                "error",
                "Response omitted required creative brief directive IDs.",
                evidence=", ".join(missing_ids),
                repair_instruction=(
                    "Apply and list every required directive ID from the supplied creative brief."
                ),
            )
        )
    if not str(application.get("decision_summary") or "").strip():
        violations.append(
            ComplianceViolation(
                "BRIEF-SUMMARY",
                "error",
                "Response did not explain which decisions the brief affected.",
                repair_instruction="Add a short, concrete decision_summary to brief_application.",
            )
        )
    return tuple(violations)


def _has_unresolved_brief_alignment(report: AgentComplianceReport) -> bool:
    return any(item.requirement_id.startswith("BRIEF-") for item in report.violations)


def _fallback_policy(inputs: AgentInput) -> str:
    settings = inputs.context.get("settings")
    agents = settings.get("agents") if isinstance(settings, dict) else None
    policy = agents.get("fallback_policy") if isinstance(agents, dict) else None
    return policy if policy in {"block", "warn"} else "block"


def _candidate_audit(
    result: AgentResult, report: AgentComplianceReport
) -> dict[str, Any]:
    return {
        "status": report.status,
        "score": report.score,
        "violation_count": len(report.violations),
        "violations": tuple(asdict(item) for item in report.violations),
        "provider": result.metadata.get("provider"),
        "model": result.metadata.get("model"),
        "latency_sec": result.metadata.get("latency_sec"),
        "cost_usd": result.metadata.get("cost_usd")
        or result.metadata.get("estimated_cost_usd"),
        "agent_call_id": result.metadata.get("agent_call_id"),
    }

def _repair_input(
    inputs: AgentInput,
    result: AgentResult,
    report: AgentComplianceReport,
) -> AgentInput:
    repairs = tuple(
        f"{item.requirement_id}: {item.repair_instruction or item.message}"
        for item in report.violations
    )
    return replace(
        inputs,
        task=f"{inputs.task}\n\nReturn a complete corrected replacement for the prior intent.",
        constraints=(*inputs.constraints, *repairs, "Do not discuss the repair; return the corrected schema only."),
        prior_intent=result.intent,
    )


def _report_rank(report: AgentComplianceReport) -> tuple[int, int, float]:
    hard = sum(item.severity == "error" for item in report.violations)
    return (-hard, -len(report.violations), report.score if report.score is not None else -1.0)


def _prompt_override(inputs: AgentInput) -> str | None:
    settings = inputs.context.get("settings")
    agents = settings.get("agents") if isinstance(settings, dict) else None
    overrides = agents.get("prompt_overrides") if isinstance(agents, dict) else None
    value = overrides.get(inputs.role) if isinstance(overrides, dict) else None
    return value.strip() if isinstance(value, str) and value.strip() else None


def _instruction_lines(value: str) -> tuple[str, ...]:
    lines: list[str] = []
    for raw in value.splitlines():
        text = re.sub(r"^\s*(?:#{1,6}\s*|[-*]\s+|\d+[.)]\s+)", "", raw).strip()
        if text and not text.endswith(":"):
            lines.append(text)
    return tuple(lines)


def _public_claim_violations(intent: dict[str, Any]) -> tuple[ComplianceViolation, ...]:
    public = " ".join(_public_strings(intent))
    patterns = (
        r"\bsaved humanity\b",
        r"\boldest\b",
        r"\bfirst (?:in history|ever|human|food|system|surgery|city|currency)\b",
        r"\bevery(?:one|where| culture| society)\b",
        r"\ball (?:humans|cultures|societies|people)\b",
    )
    return tuple(
        ComplianceViolation(
            "CORE-002",
            "warning",
            "Public-facing output may contain an unsupported universal, first, or superlative claim.",
            evidence=match.group(0),
            repair_instruction="Narrow or qualify the claim unless supplied evidence directly proves its scale.",
        )
        for pattern in patterns
        for match in re.finditer(pattern, public, flags=re.IGNORECASE)
    )


def _scene_writer_violations(
    inputs: AgentInput, intent: dict[str, Any]
) -> tuple[ComplianceViolation, ...]:
    raw_segments = intent.get("segments") or intent.get("scenes")
    if not isinstance(raw_segments, list):
        return ()
    texts = [
        str(item.get("text") or item.get("narration") or "").strip()
        for item in raw_segments
        if isinstance(item, dict)
    ]
    violations: list[ComplianceViolation] = []
    normalized = [re.sub(r"\W+", " ", text).strip().casefold() for text in texts]
    if any(text and normalized.count(text) > 1 for text in normalized):
        violations.append(
            ComplianceViolation(
                "ROLE-001",
                "warning",
                "Script contains duplicated narration segments.",
                repair_instruction="Remove repeated narration and make each scene advance the story.",
            )
        )
    if len(texts) >= 3 and re.search(r"\b(next time|next episode|coming up)\b", texts[-1], re.I):
        violations.append(
            ComplianceViolation(
                "ROLE-001",
                "warning",
                "The final spoken segment is a next-episode teaser rather than the episode payoff.",
                evidence=texts[-1][:180],
                repair_instruction="Move the teaser before the final segment and end on the opening-image payoff.",
            )
        )
    targeted_repair = inputs.context.get("script_repair_scope") == "targeted_segments"
    first_segment_id = str(inputs.context.get("first_segment_id") or "")
    target_segment_ids = inputs.context.get("target_segment_ids")
    repairs_opening = not targeted_repair or (
        isinstance(target_segment_ids, (tuple, list, set))
        and first_segment_id in target_segment_ids
    )
    opening_hook = _context_value(inputs.context.get("retention"), "opening_hook")
    if repairs_opening and opening_hook and len(texts) >= 2:
        first_overlap = _meaningful_overlap(texts[0], opening_hook)
        later_index, later_overlap = max(
            enumerate((_meaningful_overlap(text, opening_hook) for text in texts[1:]), start=1),
            key=lambda item: item[1],
        )
        if later_overlap >= 3 and later_overlap >= first_overlap + 2:
            violations.append(
                ComplianceViolation(
                    "ROLE-001",
                    "error",
                    "The planned opening hook appears later in the script instead of opening it.",
                    evidence=texts[later_index][:180],
                    repair_instruction=(
                        "Put the planned concrete hook in the first segment and replace its later occurrence "
                        "with escalation or the final opening-image payoff."
                    ),
                )
            )
    return tuple(violations)


def _context_value(value: Any, key: str) -> str:
    if isinstance(value, dict):
        item = value.get(key)
    else:
        item = getattr(value, key, None)
    return str(item).strip() if item is not None else ""


def _meaningful_overlap(left: str, right: str) -> int:
    ignored = {"about", "after", "before", "from", "into", "that", "their", "then", "this", "while", "with"}
    def tokens(value: str) -> set[str]:
        return {
            token for token in re.findall(r"[a-z0-9]+", value.casefold())
            if len(token) >= 4 and token not in ignored
        }

    return len(tokens(left) & tokens(right))


def _public_strings(value: Any, *, key: str = "") -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,) if key in {"title", "text", "narration", "overlay_text", "description", "pinned_comment"} else ()
    if isinstance(value, dict):
        return tuple(
            text
            for child_key, child in value.items()
            for text in _public_strings(child, key=str(child_key))
        )
    if isinstance(value, (list, tuple)):
        return tuple(text for child in value for text in _public_strings(child, key=key))
    return ()


def _dedupe_violations(values: tuple[ComplianceViolation, ...]) -> tuple[ComplianceViolation, ...]:
    result: list[ComplianceViolation] = []
    seen: set[tuple[str, str, str]] = set()
    for item in values:
        key = (item.requirement_id, item.message, item.evidence)
        if key not in seen:
            seen.add(key)
            result.append(item)
    return tuple(result)
