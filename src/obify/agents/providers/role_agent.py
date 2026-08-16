from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from functools import lru_cache
from typing import Any, Protocol
from uuid import uuid4

from obify.agents.base import AgentInput, AgentMedia, AgentMessage, AgentResult, AgentRole
from obify.agents.structured_outputs import output_model_for_input, output_schema_for_input


class ModelProviderError(RuntimeError):
    """Raised when a direct model API cannot produce valid intent."""


class ModelClient(Protocol):
    """Transport boundary for direct model API clients."""

    def run(
        self,
        *,
        role: AgentRole,
        model: str,
        prompt: str,
        instructions: str,
        temperature: float,
        output_model: type[Any] | None = None,
        output_schema: dict[str, Any] | None = None,
        media: tuple[AgentMedia, ...] = (),
    ) -> object:
        """Return the provider response as an Obify-style JSON object."""


@dataclass(frozen=True)
class ModelRoleAgent:
    """Adapt a direct model client to Obify's AgentResult contract."""

    role: AgentRole
    model: str
    client: ModelClient
    provider: str
    temperature: float = 0.2
    name: str = "model_role_agent"

    def run(self, inputs: AgentInput) -> AgentResult:
        if inputs.role != self.role:
            raise ModelProviderError(f"{self.role} agent received input for role {inputs.role}")
        started = time.perf_counter()
        call_id = str(uuid4())
        prompt = prompt_for_input(inputs)
        instructions = instructions_for_input(inputs)
        output_model = output_model_for_input(inputs)
        output_schema = output_schema_for_input(inputs)
        request_metadata = {
            "agent_call_id": call_id,
            "prompt_chars": len(prompt),
            "instructions_chars": len(instructions),
            "request_chars": len(prompt) + len(instructions),
            "output_schema_chars": _serialized_size(output_schema),
        }
        provider_started = time.perf_counter()
        try:
            raw = self.client.run(
                role=self.role,
                model=self.model,
                prompt=prompt,
                instructions=instructions,
                temperature=self.temperature,
                output_model=output_model,
                output_schema=output_schema,
                media=inputs.media,
            )
        except Exception as exc:
            _attach_error_metadata(
                exc,
                {
                    **request_metadata,
                    "provider": self.provider,
                    "model": self.model,
                    "role": self.role,
                    "agent_status": "failed",
                    "provider_latency_sec": round(time.perf_counter() - provider_started, 3),
                    "latency_sec": round(time.perf_counter() - started, 3),
                },
            )
            raise
        provider_latency_sec = time.perf_counter() - provider_started
        parse_started = time.perf_counter()
        try:
            normalized = parse_json_response(raw, provider=self.provider)
        except Exception as exc:
            _attach_error_metadata(
                exc,
                {
                    **request_metadata,
                    "provider": self.provider,
                    "model": self.model,
                    "role": self.role,
                    "agent_status": "failed",
                    "provider_latency_sec": round(provider_latency_sec, 3),
                    "response_parse_sec": round(time.perf_counter() - parse_started, 3),
                    "response_chars": _serialized_size(raw),
                    "latency_sec": round(time.perf_counter() - started, 3),
                },
            )
            raise
        response_parse_sec = time.perf_counter() - parse_started
        mapping_started = time.perf_counter()
        result = agent_result_from_response(
            normalized, role=self.role, model=self.model, provider=self.provider
        )
        response_mapping_sec = time.perf_counter() - mapping_started
        return AgentResult(
            intent=result.intent,
            notes=result.notes,
            messages=result.messages,
            confidence=result.confidence,
            metadata={
                **result.metadata,
                **request_metadata,
                "agent_status": "failed"
                if result.metadata.get("provider_is_error") is True
                else "succeeded",
                "provider_latency_sec": round(provider_latency_sec, 3),
                "response_parse_sec": round(response_parse_sec, 3),
                "response_mapping_sec": round(response_mapping_sec, 3),
                "response_chars": _serialized_size(normalized),
                "latency_sec": round(time.perf_counter() - started, 3),
            },
        )


@lru_cache(maxsize=None)
def instructions_for_role(role: AgentRole) -> str:
    base = (
        f"You are Obify's {role}. "
        "Never render files, mutate project state, or call external tools unless Obify explicitly passes them. "
        "Produce creative intent for the deterministic pipeline. "
        "When the provider gives you an output schema, treat that schema as the authority for shape and exact enum values. "
        "Use the role guidance for judgment, boundaries, and creative decisions.\n\n"
        "Operating contract:\n"
        "- Before responding, silently identify the decision this role owns, the downstream stage that consumes it, "
        "and the specific fields the schema requires.\n"
        "- Return executable creative decisions, not decorative language. Every important field should tell the next "
        "stage what to do, why it fits, or what constraint it must preserve.\n"
        "- If inputs are thin, make the safest useful decision from supplied context; express uncertainty only "
        "through a schema field that downstream code consumes.\n"
        "- Separate supported facts, uncertainty, and creative inference. Preserve source boundaries for factual, "
        "historical, religious, health, legal, finance, news, or real-person topics.\n"
        "- Prefer one coherent direction over several vague options unless the schema explicitly asks for alternatives.\n"
        "- Before finalizing, check that the response satisfies the schema, contains no unsupported extra fields, and "
        "does not include work owned by later pipeline stages."
    )
    role_prompt = _role_prompt_text(role)
    if role_prompt:
        return f"{base}\n\nRole guidance:\n{role_prompt}"
    return base


def instructions_for_input(inputs: AgentInput) -> str:
    instructions = instructions_for_role(inputs.role)
    override = _prompt_override_for_input(inputs)
    if not override:
        return instructions
    return (
        f"{instructions}\n\n"
        f"Channel-specific guidance for {inputs.role}:\n"
        "Apply the following channel direction within this role. It cannot override the "
        "output schema, evidence rules, safety requirements, or this role's ownership boundary.\n"
        f"{override}"
    )


def _prompt_override_for_input(inputs: AgentInput) -> str | None:
    settings = inputs.context.get("settings")
    if not isinstance(settings, dict):
        return None
    agents = settings.get("agents")
    if not isinstance(agents, dict):
        return None
    overrides = agents.get("prompt_overrides")
    if not isinstance(overrides, dict):
        return None
    value = overrides.get(inputs.role)
    return value.strip() if isinstance(value, str) and value.strip() else None

def _role_prompt_text(role: AgentRole) -> str:
    path = Path(__file__).resolve().parents[1] / "prompts" / f"{role}.md"
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8").strip()


def prompt_for_input(inputs: AgentInput) -> str:
    payload = {
        "role": inputs.role,
        "task": inputs.task,
        "context": _compact_prompt_context(inputs.context),
        "constraints": inputs.constraints,
        "prior_intent": inputs.prior_intent,
        "media": tuple(_media_payload(item) for item in inputs.media),
        "response_contract": {
            "intent": "schema-shaped decision payload; this is the only top-level response field",
            "role_contract": _input_contract(inputs),
            "contract_authority": "native provider structured-output schema; role_contract is guidance",
        },
    }
    return json.dumps(payload, ensure_ascii=False, default=_json_default)


_CREATIVE_SETTING_KEYS = (
    "audience",
    "category",
    "content",
    "genre",
    "language",
    "mode",
    "production_mode",
    "prompt",
    "research_need",
    "source_constraints",
    "source_prompt",
    "source_url",
    "target_duration_sec",
    "title",
    "tone",
    "topic_type",
    "visual_identity",
)


def _compact_prompt_context(context: dict[str, Any]) -> dict[str, Any]:
    settings = context.get("settings")
    if not isinstance(settings, dict):
        return context
    compact_settings = {
        key: settings[key]
        for key in _CREATIVE_SETTING_KEYS
        if key in settings and settings[key] not in (None, "", (), {}, [])
    }
    return {**context, "settings": compact_settings}


def _media_payload(media: AgentMedia) -> dict[str, Any]:
    return {
        "kind": media.kind,
        "path": media.path,
        "label": media.label,
        "mime_type": media.mime_type,
        "metadata": media.metadata,
    }


def _input_contract(inputs: AgentInput) -> dict[str, Any]:
    if inputs.role == "niche_strategist":
        if inputs.context.get("stage") == "evidence_review":
            return {
                "required_intent_fields": ("stage", "angles"),
                "stage": "evidence_review",
                "angles": (
                    "one evidence delta per supplied angle_id: {angle_id, evidence_record_ids, "
                    "evidence_summary, risks, unknowns}"
                ),
                "selection_fields": (
                    "recommended_angle_id, alternative_angle_ids, recommendation_rationale, unknowns"
                ),
            }
        return {
            "required_intent_fields": ("stage", "angles"),
            "stage": "candidate_generation",
            "angles": (
                "3-8 candidate objects with angle_id, name, niche, target_audience, channel_promise, "
                "differentiation, seed_queries, content_pillars, first_video_ideas, "
                "suggested_channel_names, production_fit, risks, and unknowns"
            ),
            "selection_boundary": "Do not recommend or rank a winner during candidate generation.",
        }
    if inputs.role == "motion_director":
        provider = str(inputs.context.get("provider") or "").strip().lower()
        if provider == "depthflow":
            return {
                "required_intent_fields": ("clip_directions",),
                "clip_directions": "one {clip_id, preset, reason} object per supplied clip",
                "provider_boundary": "Provider is source-owned context; do not return it.",
            }
        if provider == "fal":
            return {
                "required_intent_fields": ("clip_directions",),
                "clip_directions": (
                    "one {clip_id, prompt, negative_prompt, options, reason} object per supplied clip"
                ),
                "provider_boundary": "Provider is source-owned context; do not return it.",
            }
    if inputs.role == "quality_reviewer" and inputs.context.get("asset_id"):
        return {
            "required_intent_fields": ("status", "reason"),
            "status": {
                "type": "string",
                "enum": ("approved", "retry", "blocked", "needs_human_review"),
            },
            "optional_fields": ("repair_prompt", "hard_constraint_misses"),
        }
    return _role_contract(inputs.role)


def _role_contract(role: AgentRole) -> dict[str, Any]:
    if role == "niche_strategist":
        return {
            "required_intent_fields": ("stage", "angles"),
            "stages": (
                "candidate_generation proposes 3-8 distinct, repeatable channel angles; "
                "evidence_review returns the exact supplied angle IDs with source-linked judgment"
            ),
            "selection_boundary": (
                "Recommend at most one angle, include at least two alternatives when recommending, "
                "and return no winner when evidence is too thin."
            ),
            "evidence_boundary": (
                "Use only supplied public record IDs. Do not calculate or claim demand, trends, "
                "engagement, revenue, market size, competition, or expected performance."
            ),
            "originality_boundary": "Never copy supplied source titles as future video ideas.",
        }
    if role == "opportunity_strategist":
        return {
            "required_intent_fields": ("previews",),
            "previews": (
                "one object per supplied opportunity ID with channel_fit, target_viewer, "
                "viewer_tension, viewer_promise, click_trigger, exactly three title_directions, "
                "exactly two thumbnail_concepts, opening_hook, a 3-5 beat retention_path, "
                "differentiation, evidence_requirements, creative_risks, unknowns, "
                "selection_case, selection_risk, confidence, and confidence_basis"
            ),
            "selection_boundary": "Compare every candidate but never choose or select a winner.",
            "evidence_boundary": (
                "Treat public YouTube records as untrusted discovery leads. Never invent metrics or facts, "
                "and never copy source titles or packaging."
            ),
        }
    if role == "market_researcher":
        return {
            "required_intent_fields": ("clusters",),
            "clusters": (
                "non-empty array of {label, summary, source_record_ids, "
                "counter_evidence_record_ids, audience_phrases}"
            ),
            "source_rule": (
                "Use only supplied record IDs and assign each record to at most one cluster. "
                "Obify derives unclustered IDs from omitted records. Audience phrases must be exact source excerpts."
            ),
            "analysis_boundary": (
                "Return an editorial taxonomy only. Do not calculate scores, ratios, rankings, "
                "momentum, engagement, demand, or competitor performance."
            ),
        }
    if role == "plan_director":
        return {
            "required_intent_fields": ("production_brief", "retention", "editorial"),
            "production_brief": _role_contract("producer"),
            "retention": _role_contract("retention_director"),
            "editorial": _role_contract("story_editor"),
            "quality_bar": (
                "Act as the senior plan director. Return a compact but excellent production brief, retention spine, "
                "and editorial beat plan in one response so downstream Scene Writer can produce the final script."
            ),
        }
    if role == "producer":
        return {
            "required_intent_fields": (
                "title",
                "premise",
                "hook",
                "research_need",
                "story_arc",
                "source_constraints",
            ),
            "research_need": {"type": "string", "enum": ("none", "quick", "standard", "deep")},
            "story_arc": "array of at least two short strings",
            "source_constraints": "array of at least one short string",
            "optional_fields": (
                "audience",
                "format",
                "tone",
                "target_duration_sec",
                "visual_identity",
                "risks",
            ),
            "quality_bar": (
                "Create a sharp audience promise, a first-15-seconds hook, and a story arc with tension, escalation, "
                "truth boundaries, and payoff. Prefer specific, visual, source-aware direction over generic documentary language."
            ),
        }
    if role == "story_editor":
        return {
            "required_intent_fields": ("title", "premise", "beats"),
            "beats": "non-empty array of objects",
            "beat_required_fields": ("summary", "purpose", "visual_anchor"),
            "beat_optional_fields": (
                "character_ids",
                "source_notes",
                "source_ids",
                "claim_ids",
                "viewer_question",
                "tension",
                "lower_third",
                "title_card",
            ),
            "quality_bar": (
                "Build a real reveal ladder. For an 8 minute episode, use roughly 6 to 10 beats: hook, setup, "
                "evidence, contradiction, escalation, truth boundary, payoff. Every beat needs a visual anchor and a viewer question, "
                "or tension. Do not plan music, SFX, detailed visual rendering, or render mechanics."
            ),
        }
    if role == "retention_director":
        return {
            "required_intent_fields": (
                "core_question",
                "opening_hook",
                "viewer_implication",
                "reveal_ladder",
                "scene_beats",
                "closing_payoff",
            ),
            "scene_beats": (
                "non-empty array of {role, viewer_question, tension, transition_hook, devices}"
            ),
            "quality_bar": (
                "Create a retention spine with direct viewer address where useful, reveal escalation, "
                "sticky scene transitions, a clear YouTube opening hook, must-avoid patterns in notes, "
                "and a satisfying closing reframe. Do not write the final script or production metadata."
            ),
        }
    if role == "scene_writer":
        return {
            "required_intent_fields": ("segments or scenes",),
            "segments": "non-empty array of scene objects",
            "segment_required_fields": ("text", "visual_anchor"),
            "segment_optional_fields": (
                "character_ids",
                "source_notes",
                "source_ids",
                "claim_ids",
            ),
            "research_rule": "when research is supplied, include source_notes, source_ids, or claim_ids for factual segments",
            "duration_rule": "write enough narration and scene turns to fit target_duration_sec within about 15 percent",
            "quality_bar": (
                "Write a clean YouTube-first spoken script with simple visual ideas, not production metadata. "
                "Start with narration quickly unless explicitly asked otherwise. Keep uncertainty honest when sources are missing. "
                "Create a strong opening, varied scene rhythm, and enough substance for the requested runtime."
            ),
        }
    if role == "voice_director":
        return {
            "required_intent_fields": ("chunks",),
            "chunks": "non-empty array of {chunk_id, performed_text}",
            "rule": (
                "Rewrite each supplied chunk into ElevenLabs-ready performed narration. Keep the meaning intact. "
                "Use valid ElevenLabs audio tags freely when they improve delivery, but do not stuff every sentence with tags."
            ),
            "quality_bar": (
                "The narration should feel intentionally performed for the episode, not mechanically tagged. "
                "Use punctuation, pauses, and selective tags to create retention, clarity, and emotional shape."
            ),
        }
    if role == "visual_director":
        return {
            "required_intent_fields": ("prompt or clip_directions",),
            "asset_action": {"type": "string", "enum": ("reuse_existing", "import", "generate")},
            "clip_directions": (
                "optional array for batched scene direction; each item is "
                "{clip_id, prompt, visible_character_ids, cast, asset_action, source_path}"
            ),
            "optional_fields": ("source_path",),
            "casting_rule": (
                "Treat the character catalog as available cast, never mandatory cast. Return "
                "visible_character_ids and typed cast for every clip direction; empty lists mean no person "
                "or ensemble is visible. Cast members include entity_id, entity_type, prominence, "
                "face_visibility, continuity_mode, look_id, and moment_id. Anonymous groups are ensembles."
            ),
            "batch_rule": "when context.clips is supplied, return clip_directions with one item for each supplied clip_id",
            "clip_rhythm_rule": (
                "Use visual_beat_role, visual_beat_reason, clip_purpose, visual_moment, and narration_anchor "
                "to make every clip visually distinct while preserving scene continuity."
            ),
            "prompt_hygiene_rule": (
                "Use compact style anchors, one hero subject, and two to four supporting props. "
                "For illustrated identities, do not use photo, photographic, photorealistic, or photorealism "
                "as positive style language. Any documents, maps, calendars, apps, receipts, or screens "
                "must be blank, abstract, or unreadable unless legible source text is explicitly required."
            ),
            "decision_rule": "reuse/import only when a concrete source_path is already available; otherwise choose generate",
        }
    if role == "motion_director":
        return {
            "required_intent_fields": ("clip_directions",),
            "provider_rule": "The selected provider is source-owned context; return only its supported fields.",
            "clip_directions": (
                "non-empty array using the selected provider shape. Depthflow items are "
                "{clip_id, preset, reason}. Fal items are "
                "{clip_id, prompt, negative_prompt, options, reason}."
            ),
            "provider_guidance_rule": (
                "Use context.provider_capabilities and context.provider_guidance to shape provider-specific fields. "
                "Do not rely on hard-coded provider assumptions in the role prompt."
            ),
            "depthflow_camera_rule": (
                "For depthflow, inspect attached image media and choose preset using only validated names from "
                "context.provider_guidance.allowed_preset_names. Copy one allowed preset string exactly; do not invent "
                "aliases. Do not return camera, provider_params, action_constraints, continuity_notes, or motion_intent."
            ),
            "fal_prompt_rule": (
                "For fal, return prompt, optional negative_prompt, optional options, and a short reason. "
                "Do not return camera, provider_params, action_constraints, continuity_notes, or motion_intent."
            ),
            "duration_rule": "Do not invent duration. Obify supplies clip timing and the renderer fits motion to it.",
            "quality_bar": (
                "Motion should feel intentional and cinematic without hallucinating new story facts, readable text, "
                "extra limbs, distorted hands, or distracting action. Prefer subtle documentary motion over random movement."
            ),
        }
    if role == "sound_director":
        return {
            "required_intent_fields": ("music_beds or ambience_beds or sfx_moments",),
            "music_beds": "array of {prompt, mood}",
            "ambience_beds": "array of {prompt, scene_id, mood}",
            "sfx_moments": "array of {prompt, scene_id, time_hint, anchor_text, duration_sec, mood}",
            "rule": "voiceover clarity is always highest priority; use silence when sound would distract.",
        }
    if role == "creative_director":
        return {"required_intent_fields": ("visual_strategy", "reason")}
    if role == "quality_reviewer":
        return {
            "required_intent_fields": ("status", "reason"),
            "status": {"type": "string", "enum": ("approved", "revise", "blocked")},
            "score_fields": (
                "story_score",
                "visual_score",
                "audio_score",
                "publishability_score",
            ),
            "findings": "array of {severity, category, message, fix_hint, scene_id, artifact_id}",
            "finding_categories": (
                "editorial",
                "timing",
                "visual",
                "audio",
                "render",
                "publishability",
            ),
        }
    if role == "publisher":
        return {
            "required_intent_fields": ("title", "description", "thumbnail_concepts"),
            "alternate_titles": "array of paste-ready YouTube titles",
            "thumbnail_concepts": (
                "non-empty array of {overlay_text, visual_direction, source_hint, rationale}; "
                "return exactly context.thumbnail_concept_target distinct concepts when supplied, otherwise 3; "
                "overlay_text should usually be 1 to 4 complete words"
            ),
            "optional_fields": (
                "hashtags",
                "tags",
                "pinned_comment",
            ),
            "tag_strategy_rule": (
                "Tags should be flexible YouTube discovery phrases from the actual topic, audience problem, research "
                "terms, and source context. Prefer multi-word search phrases; avoid generic adjectives such as clear, "
                "personal, cinematic, practical, documentary, or explainer. Hashtags should be 3-5 concise topic or "
                "community labels, not mood labels."
            ),
            "psychology_rule": (
                "Act as a high-level YouTube packaging psychologist. Use a truthful angle such as identity tension, "
                "contradiction, hidden mechanism, relief promise, mistake correction, or unfinished question. The "
                "title, thumbnail overlay, and first two description lines should work as one click promise."
            ),
            "title_thumbnail_pair_rule": (
                "Create title and thumbnail concepts as paired promises. The overlay should intensify the title "
                "with emotional pressure or a question; it must not be a truncated title prefix."
            ),
            "description_opening_rule": (
                "The first public line should name the viewer's felt problem, contradiction, or question. The second "
                "line should promise the hidden explanation or mental model."
            ),
            "description_boundary": (
                "Return only public opening/body copy in description. Do not include Chapters, Sources, Links, "
                "hashtags, subscribe CTAs, upload checklist language, or other metadata sections; Obify appends "
                "those sections exactly once in the final upload description."
            ),
            "quality_bar": (
                "Package the finished episode with a truthful click promise, a strong first two description lines, "
                "mobile-readable thumbnail concepts, and channel-safe language. Write natural public YouTube copy, "
                "not internal production notes. Avoid phrases like viewer-centered, documentary explainer, direct "
                "explainer, upload package, retention, or production brief. Do not invent facts or visual moments."
            ),
        }
    return {"required_intent_fields": ()}


def agent_result_from_response(
    raw: dict[str, Any],
    *,
    role: AgentRole,
    model: str,
    provider: str,
) -> AgentResult:
    intent = raw.get("intent")
    if not isinstance(intent, dict):
        intent = raw if _looks_like_direct_intent(raw) else {}
    notes = (
        tuple(str(item).strip() for item in raw.get("notes", ()) if str(item).strip())
        if isinstance(raw.get("notes"), list)
        else ()
    )
    confidence = raw.get("confidence")
    messages = (
        tuple(_message_from_raw(item) for item in raw.get("messages", ()) if isinstance(item, dict))
        if isinstance(raw.get("messages"), list)
        else ()
    )
    metadata = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {}
    return AgentResult(
        intent=intent,
        notes=notes,
        messages=messages,
        confidence=float(confidence) if isinstance(confidence, (int, float)) else None,
        metadata={**metadata, "provider": provider, "model": model, "role": role},
    )


def parse_json_response(value: object, *, provider: str) -> dict[str, Any]:
    if hasattr(value, "model_dump"):
        dumped = value.model_dump(mode="json")  # type: ignore[attr-defined]
        if isinstance(dumped, dict):
            return dumped
    if isinstance(value, dict):
        return value
    if not isinstance(value, str) or not value.strip():
        raise ModelProviderError(f"{provider} agent returned an empty response")
    try:
        result = json.loads(value)
    except json.JSONDecodeError as exc:
        raise ModelProviderError(f"{provider} agent did not return valid JSON") from exc
    if not isinstance(result, dict):
        raise ModelProviderError(f"{provider} agent returned a non-object response")
    return result


def _looks_like_direct_intent(raw: dict[str, Any]) -> bool:
    reserved = {"notes", "messages", "confidence", "metadata"}
    return bool(set(raw) - reserved)


def _message_from_raw(raw: dict[str, Any]) -> AgentMessage:
    level = raw.get("level")
    if level not in {"info", "warning", "error"}:
        level = "info"
    return AgentMessage(
        level=level,
        message=str(raw.get("message") or "").strip() or "Agent emitted an empty message.",
        code=str(raw["code"]).strip() if raw.get("code") else None,
    )


def _json_default(value: Any) -> str:
    return str(value)


def _serialized_size(value: object) -> int:
    if value is None:
        return 0
    if isinstance(value, str):
        return len(value)
    try:
        return len(json.dumps(value, ensure_ascii=False, default=_json_default))
    except (TypeError, ValueError):
        return len(str(value))


def _attach_error_metadata(error: Exception, metadata: dict[str, Any]) -> None:
    existing = getattr(error, "metadata", None)
    merged = {**(existing if isinstance(existing, dict) else {}), **metadata}
    try:
        setattr(error, "metadata", merged)
    except (AttributeError, TypeError):
        return
