from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from typing import Any

from obify.agents import (
    AgentContractError,
    AgentInput,
    CreativeAgent,
    agent_trace_metadata,
    build_agent_creative_brief,
    validated_intent,
)
from obify.agents.runtime import DEFAULT_AGENT_TIMEOUT_SEC, run_agent_with_timeout
from obify.agents.structured_outputs import (
    NicheCandidateIntentOutput,
    NicheEvidenceReviewIntentOutput,
)
from obify.domain.market_catalog import MarketEvidenceCatalog
from obify.domain.market_intelligence import MarketProfile
from obify.domain.niche_discovery import (
    NicheAngle,
    NicheDiscoveryBrief,
    NicheDiscoveryReport,
)
from obify.intelligence.market.collection.query_plan import MarketResearchPlan


NICHE_DISCOVERY_VERSION = "niche-discovery-v1"
_ID_RE = re.compile(r"[^a-z0-9]+")


class NicheDiscoveryError(ValueError):
    """Raised when niche discovery cannot produce a safe, reviewable result."""


@dataclass(frozen=True)
class NicheDiscoveryOptions:
    candidate_count: int = 5
    queries_per_angle: int = 2
    generated_at: str = ""
    agent_timeout_sec: float = DEFAULT_AGENT_TIMEOUT_SEC
    role_direction: str | None = None

    def __post_init__(self) -> None:
        if not 3 <= self.candidate_count <= 8:
            raise NicheDiscoveryError("candidate_count must be between 3 and 8")
        if not 1 <= self.queries_per_angle <= 3:
            raise NicheDiscoveryError("queries_per_angle must be between 1 and 3")
        if self.agent_timeout_sec <= 0:
            raise NicheDiscoveryError("agent_timeout_sec must be positive")


def generate_niche_angles(
    brief: NicheDiscoveryBrief,
    *,
    agent: CreativeAgent,
    options: NicheDiscoveryOptions | None = None,
) -> NicheDiscoveryReport:
    """Ask the niche strategist for distinct pre-evidence channel hypotheses."""

    options = options or NicheDiscoveryOptions()
    _require_agent(agent)
    result = run_agent_with_timeout(
        agent,
        AgentInput(
            role="niche_strategist",
            creative_brief=_niche_creative_brief(brief, options.role_direction),
            task=(
                "Generate distinct, sustainable YouTube channel angle hypotheses for the "
                "creator brief. This is candidate generation, not market validation."
            ),
            context={
                "stage": "candidate_generation",
                "creator_brief": asdict(brief),
                "candidate_count": options.candidate_count,
                "queries_per_angle": options.queries_per_angle,
                "distribution_surfaces": brief.formats,
            },
            constraints=(
                f"Return exactly {options.candidate_count} angles.",
                "Set stage to candidate_generation and recommended_angle_id to null.",
                "Make every angle meaningfully distinct in audience, promise, or subject lens.",
                f"Return {options.queries_per_angle} plain YouTube search queries per angle.",
                "Do not claim demand, trends, profitability, competition, views, or expected success.",
                "Do not present any angle as selected before public evidence review.",
            ),
        ),
        timeout_sec=options.agent_timeout_sec,
    )
    parsed = _parsed_intent(result, stage="candidate_generation")
    if len(parsed.angles) != options.candidate_count:
        raise NicheDiscoveryError(
            f"niche strategist returned {len(parsed.angles)} angles; "
            f"expected {options.candidate_count}"
        )
    angles = _candidate_angles(parsed, queries_per_angle=options.queries_per_angle)
    generated_at = _iso_timestamp(options.generated_at)
    run_id = _run_id(brief, angles, generated_at)
    return NicheDiscoveryReport(
        run_id=run_id,
        status="draft",
        brief=brief,
        angles=angles,
        generated_at=generated_at,
        expires_at=None,
        analysis_mode="catalog",
        recommendation_basis=(
            "Agent-generated channel hypotheses awaiting public YouTube evidence review."
        ),
        warnings=("Draft angles are creative hypotheses, not validated market opportunities.",),
        agent_trace={
            "candidate_generation": _json_safe_trace(
                agent_trace_metadata(result, role="niche_strategist", source=agent.name)
            )
        },
    )


def build_niche_market_profile(report: NicheDiscoveryReport) -> MarketProfile:
    """Translate draft angle queries into the existing quota-safe market scanner contract."""

    queries = tuple(dict.fromkeys(query for angle in report.angles for query in angle.seed_queries))
    return MarketProfile(
        channel_id=report.run_id,
        niche=report.brief.interest,
        audience=report.brief.audience,
        language=report.brief.language,
        regions=report.brief.regions,
        formats=report.brief.formats,
        horizon_days=report.brief.horizon_days,
        seed_queries=queries,
        exclusions=report.brief.constraints,
        objectives=("Identify source-backed channel angles without predicting performance.",),
        max_queries=max(
            1,
            len(queries) * max(1, len(report.brief.regions)) * max(1, len(report.brief.formats)),
        ),
    )


def review_niche_evidence(
    draft: NicheDiscoveryReport,
    *,
    catalog: MarketEvidenceCatalog,
    research_plan: MarketResearchPlan,
    agent: CreativeAgent,
    warnings: tuple[str, ...] = (),
    agent_timeout_sec: float = 300.0,
) -> NicheDiscoveryReport:
    """Apply source-linked creative judgment without deriving public-data market scores."""

    _require_agent(agent)
    if draft.status != "draft":
        raise NicheDiscoveryError("only draft niche reports can be evidence-reviewed")
    if catalog.channel_id != draft.run_id or research_plan.channel_id != draft.run_id:
        raise NicheDiscoveryError("niche draft, research plan, and catalog target different runs")
    record_by_id = {record.record_id: record for record in catalog.videos}
    channel_by_id = {record.channel_id: record for record in catalog.channels}
    query_ids_by_text: dict[str, list[str]] = {}
    for query in research_plan.queries:
        query_ids_by_text.setdefault(query.text.casefold(), []).append(query.query_id)
    available_by_angle: dict[str, tuple[str, ...]] = {}
    for angle in draft.angles:
        video_ids: list[str] = []
        for text in angle.seed_queries:
            for query_id in query_ids_by_text.get(text.casefold(), ()):
                video_ids.extend(catalog.query_video_ids.get(query_id, ()))
        available_by_angle[angle.angle_id] = tuple(
            record.record_id
            for video_id in dict.fromkeys(video_ids)
            if (
                record := next((item for item in catalog.videos if item.video_id == video_id), None)
            )
            is not None
        )
    supplied_ids = set(record_by_id)
    result = run_agent_with_timeout(
        agent,
        AgentInput(
            role="niche_strategist",
            creative_brief=_niche_creative_brief(draft.brief, None),
            task=(
                "Review the exact supplied niche angles against their source-linked public "
                "YouTube records. Recommend the strongest strategic channel concept only when "
                "the qualitative evidence is sufficient."
            ),
            context={
                "stage": "evidence_review",
                "creator_brief": asdict(draft.brief),
                "angles": tuple(
                    {
                        **asdict(angle),
                        "available_evidence_record_ids": available_by_angle[angle.angle_id],
                    }
                    for angle in draft.angles
                ),
                "public_records": tuple(
                    {
                        "record_id": record.record_id,
                        "title": record.title,
                        "description_excerpt": record.description[:600],
                        "published_at": record.published_at,
                        "source_url": record.source_url,
                        "channel_id": record.channel_id,
                        "channel_title": (
                            channel_by_id[record.channel_id].title
                            if record.channel_id in channel_by_id
                            else ""
                        ),
                    }
                    for record in catalog.videos
                ),
                "analysis_mode": catalog.analysis_mode,
                "approved_market_metrics": None,
                "creator_selection_required": True,
            },
            constraints=(
                "Set stage to evidence_review and return every supplied angle ID exactly once.",
                "Use only evidence record IDs listed as available for that angle.",
                "Link qualitative evidence summaries to exact supplied record IDs.",
                "Recommend at most one angle and provide at least two alternatives when recommending.",
                "Return no winner when evidence is thin, contradictory, or poorly matched.",
                "Do not calculate or claim demand, trends, views, engagement, market size, revenue, competition, saturation, or expected performance.",
                "Do not copy or closely paraphrase source titles as first video ideas.",
            ),
        ),
        timeout_sec=agent_timeout_sec,
    )
    parsed = _parsed_intent(result, stage="evidence_review")
    expected_ids = {angle.angle_id for angle in draft.angles}
    returned_ids = [angle.angle_id for angle in parsed.angles]
    if len(returned_ids) != len(set(returned_ids)) or set(returned_ids) != expected_ids:
        raise NicheDiscoveryError("evidence review must return the exact draft angle IDs once")
    draft_by_id = {angle.angle_id: angle for angle in draft.angles}
    reviewed: list[NicheAngle] = []
    source_titles = {_normalized_title(record.title) for record in catalog.videos}
    for raw in parsed.angles:
        allowed = set(available_by_angle[raw.angle_id])
        evidence_ids = tuple(dict.fromkeys(raw.evidence_record_ids))
        unknown = set(evidence_ids) - supplied_ids
        unrelated = set(evidence_ids) - allowed
        if unknown or unrelated:
            raise NicheDiscoveryError(
                f"angle {raw.angle_id} references evidence outside its supplied query results"
            )
        draft_angle = draft_by_id[raw.angle_id]
        if any(_normalized_title(title) in source_titles for title in draft_angle.first_video_ideas):
            raise NicheDiscoveryError(f"angle {raw.angle_id} copies a supplied public video title")
        reviewed.append(
            replace(
                draft_angle,
                risks=_unique_text([*draft_angle.risks, *raw.risks]),
                evidence_record_ids=evidence_ids,
                evidence_summary=raw.evidence_summary.strip(),
                unknowns=_unique_text([*draft_angle.unknowns, *raw.unknowns]),
            )
        )
    recommended_id = parsed.recommended_angle_id
    alternatives = tuple(dict.fromkeys(parsed.alternative_angle_ids))
    if recommended_id is not None:
        if recommended_id not in expected_ids:
            raise NicheDiscoveryError("niche recommendation references an unknown angle")
        if recommended_id in alternatives or len(alternatives) < 2:
            raise NicheDiscoveryError(
                "a niche recommendation requires at least two distinct alternatives"
            )
        if any(value not in expected_ids for value in alternatives):
            raise NicheDiscoveryError("niche alternatives reference an unknown angle")
        winner = next(angle for angle in reviewed if angle.angle_id == recommended_id)
        winner_channels = {
            record_by_id[record_id].channel_id
            for record_id in winner.evidence_record_ids
            if record_id in record_by_id
        }
        if len(winner.evidence_record_ids) < 2 or len(winner_channels) < 2:
            recommended_id = None
            alternatives = ()
            status = "insufficient_evidence"
        else:
            status = "recommended"
    else:
        alternatives = ()
        status = "manual_review" if catalog.videos else "insufficient_evidence"
    rationale = parsed.recommendation_rationale.strip()
    if status == "insufficient_evidence" and not rationale:
        rationale = "The current catalog does not provide enough independent evidence."
    return NicheDiscoveryReport(
        run_id=draft.run_id,
        status=status,
        brief=draft.brief,
        angles=tuple(reviewed),
        generated_at=catalog.generated_at,
        expires_at=catalog.expires_at,
        analysis_mode=catalog.analysis_mode,
        recommendation_basis=(
            "Source-linked qualitative strategy judgment over public YouTube catalog records; "
            "no custom demand, performance, or competition score was calculated."
        ),
        recommended_angle_id=recommended_id,
        alternative_angle_ids=alternatives,
        rationale=rationale,
        unknowns=tuple(parsed.unknowns),
        warnings=tuple(dict.fromkeys((*draft.warnings, *warnings))),
        scan_id=catalog.scan_id,
        catalog_path=catalog.catalog_path,
        agent_trace={
            **draft.agent_trace,
            "evidence_review": _json_safe_trace(
                agent_trace_metadata(result, role="niche_strategist", source=agent.name)
            ),
        },
    )


def _parsed_intent(
    result: Any, *, stage: str
) -> NicheCandidateIntentOutput | NicheEvidenceReviewIntentOutput:
    intent = validated_intent(
        result,
        role="niche_strategist",
        required_keys=("stage", "angles"),
    )
    model = (
        NicheEvidenceReviewIntentOutput
        if stage == "evidence_review"
        else NicheCandidateIntentOutput
    )
    try:
        return model.model_validate(intent)
    except ValueError as exc:
        raise AgentContractError(f"niche_strategist schema validation failed: {exc}") from exc


def _candidate_angles(
    parsed: NicheCandidateIntentOutput,
    *,
    queries_per_angle: int,
) -> tuple[NicheAngle, ...]:
    used: set[str] = set()
    result: list[NicheAngle] = []
    for index, raw in enumerate(parsed.angles, start=1):
        base = _slug(raw.angle_id or raw.name) or f"angle-{index}"
        angle_id = base
        suffix = 2
        while angle_id in used:
            angle_id = f"{base}-{suffix}"
            suffix += 1
        used.add(angle_id)
        queries = _unique_text(raw.seed_queries)[:queries_per_angle]
        result.append(
            _angle_from_output(
                raw,
                angle_id=angle_id,
                seed_queries=queries,
            )
        )
    return tuple(result)


def _angle_from_output(
    raw: Any,
    *,
    angle_id: str | None = None,
    seed_queries: tuple[str, ...] | None = None,
) -> NicheAngle:
    return NicheAngle(
        angle_id=angle_id or raw.angle_id.strip(),
        name=raw.name.strip(),
        niche=raw.niche.strip(),
        target_audience=raw.target_audience.strip(),
        channel_promise=raw.channel_promise.strip(),
        differentiation=raw.differentiation.strip(),
        seed_queries=seed_queries or _unique_text(raw.seed_queries),
        content_pillars=_unique_text(raw.content_pillars),
        first_video_ideas=_unique_text(raw.first_video_ideas),
        suggested_channel_names=_unique_text(raw.suggested_channel_names),
        production_fit=raw.production_fit.strip(),
        risks=_unique_text(raw.risks),
        unknowns=_unique_text(raw.unknowns),
    )


def _require_agent(agent: CreativeAgent) -> None:
    if agent.role != "niche_strategist":
        raise NicheDiscoveryError(f"expected niche_strategist agent, got {agent.role}")


def _unique_text(values: list[str]) -> tuple[str, ...]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = value.strip()
        key = text.casefold()
        if text and key not in seen:
            seen.add(key)
            result.append(text)
    return tuple(result)


def _slug(value: str) -> str:
    return _ID_RE.sub("-", value.casefold()).strip("-")[:64]


def _normalized_title(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))


def _json_safe_trace(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_safe_trace(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe_trace(item) for item in value]
    return value


def _iso_timestamp(value: str) -> str:
    if value.strip():
        candidate = value.strip().replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(candidate)
        except ValueError as exc:
            raise NicheDiscoveryError("generated_at must be an ISO 8601 timestamp") from exc
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        parsed = parsed.astimezone(timezone.utc)
    else:
        parsed = datetime.now(timezone.utc)
    return parsed.isoformat().replace("+00:00", "Z")


def _run_id(
    brief: NicheDiscoveryBrief,
    angles: tuple[NicheAngle, ...],
    generated_at: str,
) -> str:
    material = json.dumps(
        {
            "brief": asdict(brief),
            "angles": tuple(asdict(angle) for angle in angles),
            "generated_at": generated_at,
            "version": NICHE_DISCOVERY_VERSION,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return "niche-run-" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]


def _niche_creative_brief(brief: NicheDiscoveryBrief, role_direction: str | None):
    return build_agent_creative_brief(
        role="niche_strategist",
        channel={
            "promise": brief.interest,
            "target_audience": brief.audience,
            "content_pillars": (brief.interest,),
            "exclusions": brief.constraints,
        },
        channel_role_direction=role_direction,
        provenance={"source": "niche_discovery_brief"},
    )
