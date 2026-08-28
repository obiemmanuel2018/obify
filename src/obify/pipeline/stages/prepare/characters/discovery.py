"""Source-grounded automatic character discovery before visual direction."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import re
from typing import Any

from obify.agents import AgentInput, AgentRegistry, AgentResult, agent_failure_diagnostic, validated_intent
from obify.agents.runtime import agent_timeout_sec, run_agent_with_timeout
from obify.characters.registry import load_character_catalog
from obify.domain import CharacterCatalog, CharacterProfile
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.observability.activity import emit_stage_activity
from obify.pipeline.runtime.persistence import PipelineStatePersistence
from obify.pipeline.shared.creative_brief import creative_brief_for_role

_DISCOVERY_VERSION = 1
_GENERIC_PREFIXES = {"anon", "anonymous", "generic", "extra", "background", "unknown", "unnamed"}
_GROUP_WORDS = {"crowd", "group", "people", "soldiers", "workers", "villagers", "community", "family", "audience"}


@dataclass(frozen=True)
class CharacterDiscoveryStage:
    """Build a conservative, source-linked cast catalog before Visual Direction."""

    agents: AgentRegistry | None = None
    name: str = "character_discovery"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        configured = load_character_catalog(context.project.root, context.settings.get("characters"))
        enabled = auto_discovery_enabled(context.settings)
        fingerprint = _fingerprint(context.settings, state)
        if _is_current(state.characters, fingerprint):
            return state
        candidates = _candidates(state)
        report: dict[str, Any] = {
            "schema_version": _DISCOVERY_VERSION,
            "enabled": enabled,
            "fingerprint": fingerprint,
            "configured_character_ids": [item.character_id for item in configured.profiles],
            "candidates": list(candidates),
            "excluded": [],
            "diagnostic": None,
        }
        discovered: tuple[CharacterProfile, ...] = ()
        if enabled and candidates:
            emit_stage_activity(context, stage=self.name, action="discovering source-supported people", subject=f"{len(candidates)} candidate(s)", prefix="Character Discovery")
            intent, diagnostic = _agent_discovery(context, state, self.agents, candidates)
            if diagnostic:
                report["diagnostic"] = diagnostic
                emit_stage_activity(context, stage=self.name, action="using conservative character fallback", subject=f"{len(candidates)} candidate(s)", detail="visual director discovery unavailable", prefix="Character Discovery")
            discovered, excluded = _profiles_from_intent_or_fallback(state, candidates, intent, fingerprint, context.project.root)
            report["excluded"] = excluded
        merged = _merge(configured, discovered, fingerprint=fingerprint)
        report["profiles"] = [_report_profile(item) for item in merged.profiles]
        report_path = context.cache.plan_artifact("character-discovery")
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        updated = state.with_characters(merged).with_artifact("character_discovery", report)
        PipelineStatePersistence().persist(context, updated, stage_name=self.name, prune_missing_plans=False)
        emit_stage_activity(context, stage=self.name, action="prepared character catalog", subject=f"{len(merged.profiles)} profile(s)", detail=f"discovered={len(discovered)} configured={len(configured.profiles)}", prefix="Character Discovery")
        return updated


def auto_discovery_enabled(settings: dict[str, Any]) -> bool:
    characters = settings.get("characters")
    if not isinstance(characters, dict):
        return True
    raw = characters.get("auto_discovery")
    if raw is None:
        return True
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, dict):
        return raw.get("enabled", True) is not False
    return True


def catalog_entries(catalog: CharacterCatalog | None) -> tuple[dict[str, Any], ...]:
    if catalog is None:
        return ()
    return tuple({
        "character_id": item.character_id, "scope": item.scope, "entity_type": "named_identity",
        "description": item.visual_description, "aliases": item.aliases,
        "name": item.name, "source_ids": item.source_ids, "claim_ids": item.claim_ids,
        "depiction_policy": item.depiction_policy,
    } for item in catalog.profiles)


def _candidates(state: PipelineState) -> tuple[str, ...]:
    values: list[str] = []
    for segment in state.script.segments if state.script is not None else ():
        values.extend(_strings(segment.metadata.get("character_ids")))
    for clip in state.clips.clips if state.clips is not None else ():
        values.extend(clip.character_ids)
        values.extend(_strings(clip.metadata.get("candidate_character_ids")))
    return tuple(dict.fromkeys(value for value in values if _named(value)))


def _named(value: str) -> bool:
    tokens = re.sub(r"[^a-z]+", " ", value.lower()).split()
    return bool(tokens) and tokens[0] not in _GENERIC_PREFIXES and not any(token in _GROUP_WORDS for token in tokens)


def _agent_discovery(context: PipelineContext, state: PipelineState, agents: AgentRegistry | None, candidates: tuple[str, ...]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    agent = agents.get("visual_director") if agents is not None else None
    if agent is None:
        return None, None
    research = state.research
    packet = {
        "claims": tuple({"claim_id": item.claim_id, "text": item.text, "status": item.status, "source_ids": item.source_ids} for item in (research.claims if research else ()) if item.status != "unsupported"),
        "uncertainties": research.uncertainties if research else (),
    }
    try:
        result = run_agent_with_timeout(agent, AgentInput(role="visual_director", creative_brief=creative_brief_for_role(context, state, "visual_director"), task="Discover only source-supported named people who need visual continuity. Return conservative provisional profiles; never infer distinctive appearance, ethnicity, private traits, or likeness.", context={"character_discovery_task": True, "candidate_character_ids": candidates, "script_segments": tuple({"segment_id": item.segment_id, "text": item.text, "character_ids": item.metadata.get("character_ids", ()), "claim_ids": item.metadata.get("claim_ids", ()), "source_ids": item.metadata.get("source_ids", ())} for item in (state.script.segments if state.script else ())), "research": packet}), timeout_sec=agent_timeout_sec(context.settings))
        return validated_intent(result, role="visual_director", required_keys=("characters",)), None
    except Exception as exc:
        return None, agent_failure_diagnostic(AgentResult(), role="visual_director", source="character_discovery", error=exc, stage="character_discovery", fallback="deterministic conservative profiles")


def _profiles_from_intent_or_fallback(state: PipelineState, candidates: tuple[str, ...], intent: dict[str, Any] | None, fingerprint: str, project_root) -> tuple[tuple[CharacterProfile, ...], list[str]]:
    allowed = set(candidates)
    items = intent.get("characters", ()) if isinstance(intent, dict) else ()
    by_id = {str(item.get("character_id")).strip(): item for item in items if isinstance(item, dict) and str(item.get("character_id") or "").strip() in allowed}
    profiles: list[CharacterProfile] = []
    excluded: list[str] = []
    for character_id in candidates:
        evidence = _evidence_for(state, character_id)
        if not evidence[0]:
            excluded.append(f"{character_id}: no source-backed script evidence")
            continue
        item = by_id.get(character_id, {})
        name = str(item.get("name") or _display_name(character_id)).strip()
        description = str(item.get("visual_description") or _fallback_description(name, state)).strip()
        profiles.append(CharacterProfile(character_id=character_id, name=name, visual_description=description, scope="episode", reference_image=_reference_path(project_root, character_id), source="discovered", aliases=tuple(_strings(item.get("aliases"))), source_ids=evidence[0], claim_ids=evidence[1], confidence=float(item.get("confidence", 0.55)) if str(item.get("confidence", "")).strip() else 0.55, depiction_policy="conservative_illustrated", discovery_fingerprint=fingerprint))
    return tuple(profiles), excluded


def _evidence_for(state: PipelineState, character_id: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    source_ids: list[str] = []
    claim_ids: list[str] = []
    for segment in state.script.segments if state.script else ():
        if character_id in _strings(segment.metadata.get("character_ids")):
            source_ids.extend(_strings(segment.metadata.get("source_ids")))
            claim_ids.extend(_strings(segment.metadata.get("claim_ids")))
    if not source_ids and state.research is not None:
        name = _display_name(character_id).casefold()
        for claim in state.research.claims:
            if claim.status != "unsupported" and name in claim.text.casefold():
                source_ids.extend(claim.source_ids)
                claim_ids.append(claim.claim_id)
    return tuple(dict.fromkeys(source_ids)), tuple(dict.fromkeys(claim_ids))


def _fallback_description(name: str, state: PipelineState) -> str:
    topic = state.research.topic if state.research else "the documented historical setting"
    return f"Original non-distinctive illustrated historical depiction of {name}, grounded only in documented role, period, and setting from {topic}; no claimed likeness or invented physical traits."


def _reference_path(project_root, character_id: str) -> str:
    return str(project_root / "assets" / "characters" / character_id / "reference.png")


def _merge(
    configured: CharacterCatalog,
    discovered: tuple[CharacterProfile, ...],
    *,
    fingerprint: str,
) -> CharacterCatalog:
    items = {item.character_id: item for item in configured.profiles}
    for item in discovered:
        items.setdefault(item.character_id, item)
    return CharacterCatalog(profiles=tuple(items.values()), discovery_fingerprint=fingerprint)


def _fingerprint(settings: dict[str, Any], state: PipelineState) -> str:
    payload = {"version": _DISCOVERY_VERSION, "enabled": auto_discovery_enabled(settings), "script": [(item.segment_id, item.text, item.metadata.get("character_ids"), item.metadata.get("source_ids"), item.metadata.get("claim_ids")) for item in (state.script.segments if state.script else ())], "claims": [(item.claim_id, item.text, item.status, item.source_ids) for item in (state.research.claims if state.research else ())]}
    return sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def _is_current(catalog: CharacterCatalog | None, fingerprint: str) -> bool:
    return bool(catalog and catalog.discovery_fingerprint == fingerprint)


def _report_profile(item: CharacterProfile) -> dict[str, Any]:
    return {"character_id": item.character_id, "name": item.name, "source": item.source, "source_ids": item.source_ids, "claim_ids": item.claim_ids, "depiction_policy": item.depiction_policy}


def _strings(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()


def _display_name(value: str) -> str:
    return " ".join(part.capitalize() for part in re.split(r"[_-]+", value) if part)
