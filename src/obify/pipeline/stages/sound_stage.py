from __future__ import annotations

from dataclasses import dataclass

from obify.agents import AgentContractError, AgentInput, AgentRegistry, agent_failure_diagnostic, validated_intent
from obify.domain import AssetPlan, AssetRequest, ScenePlan
from obify.pipeline.context import PipelineContext
from obify.pipeline.stage_cache import (
    asset_requests_match_stage_cache,
    asset_request_stage_cache_fingerprint,
    cached_asset_requests_for_stage,
    merge_cached_asset_requests_for_stage,
    stage_cache_enabled,
    stamp_asset_requests_for_stage,
)
from obify.pipeline.state import PipelineState


SFX_PROMPT_MAX_CHARS = 450


@dataclass(frozen=True)
class SoundStage:
    """Create music and SFX requests from timed scenes."""

    agents: AgentRegistry | None = None
    include_music: bool = True
    include_sfx: bool = True
    name: str = "sound"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        timing = state.require_timing()
        existing = state.assets or AssetPlan()
        input_fingerprint = asset_request_stage_cache_fingerprint(context, state, self.name)
        existing_stage_requests = tuple(
            request for request in existing.requests if request.metadata.get("stage") == self.name
        )
        if existing_stage_requests and (
            not stage_cache_enabled(context.settings)
            or asset_requests_match_stage_cache(existing_stage_requests, input_fingerprint=input_fingerprint)
        ):
            return state
        cached_requests = cached_asset_requests_for_stage(
            context,
            stage_name=self.name,
            input_fingerprint=input_fingerprint,
        )
        if cached_requests:
            plan = merge_cached_asset_requests_for_stage(
                existing,
                stage_name=self.name,
                cached_requests=cached_requests,
                metadata={
                    "sound_request_count": len(cached_requests),
                    "sound_timing_duration_sec": timing.duration_sec,
                    "sound_cache_status": "reused",
                },
            )
            return state.with_assets(plan).with_artifact(
                "sound_stage_cache",
                {
                    "status": "reused",
                    "stage": self.name,
                    "fingerprint": input_fingerprint,
                    "request_count": len(cached_requests),
                },
            )

        requests: list[AssetRequest] = []
        diagnostics: list[dict] = []
        if self.include_music and timing.duration_sec > 0:
            agent_prompt, diagnostic = self._agent_prompt("music", None)
            if diagnostic:
                diagnostics.append(diagnostic)
            requests.append(_music_request(state=state, agent_prompt=agent_prompt, agent_diagnostic=diagnostic))
        if self.include_sfx:
            for index, scene in enumerate(state.scenes, start=1):
                if scene.actual_duration_sec is None or scene.actual_duration_sec <= 0:
                    continue
                agent_prompt, diagnostic = self._agent_prompt("sfx", scene)
                if diagnostic:
                    diagnostics.append(diagnostic)
                requests.append(_sfx_request(scene=scene, index=index, agent_prompt=agent_prompt, agent_diagnostic=diagnostic))

        plan = AssetPlan(
            requests=(
                *(request for request in existing.requests if request.metadata.get("stage") != self.name),
                *requests,
            ),
            assets=existing.assets,
            metadata={
                **existing.metadata,
                "sound_request_count": len(requests),
                "sound_timing_duration_sec": timing.duration_sec,
                **({"agent_diagnostics": tuple(diagnostics)} if diagnostics else {}),
            },
        )
        plan = stamp_asset_requests_for_stage(plan, stage_name=self.name, input_fingerprint=input_fingerprint)
        return state.with_assets(plan)

    def _agent_prompt(self, kind: str, scene: ScenePlan | None) -> tuple[str | None, dict | None]:
        if self.agents is None or self.agents.get("sound_director") is None:
            return None, None
        result = self.agents.run(
            AgentInput(
                role="sound_director",
                task=f"Create {kind} intent for the timed episode.",
                context={
                    "kind": kind,
                    "scene_id": scene.scene_id if scene else None,
                    "scene_title": scene.title if scene else None,
                    "scene_role": scene.role if scene else None,
                    "narration": scene.narration if scene else None,
                    "duration_sec": scene.actual_duration_sec if scene else None,
                },
                constraints=("support voiceover", "avoid overpowering narration", "fit scene timing"),
            )
        )
        try:
            intent = validated_intent(result, role="sound_director", required_keys=("prompt",))
        except AgentContractError as exc:
            return None, agent_failure_diagnostic(
                result,
                role="sound_director",
                source="sound_director_agent",
                error=exc,
                stage=self.name,
                fallback="deterministic sound prompt",
            )
        prompt = intent.get("prompt")
        return (str(prompt).strip() if prompt else None), None


def _music_request(*, state: PipelineState, agent_prompt: str | None, agent_diagnostic: dict | None) -> AssetRequest:
    episode = state.require_episode()
    timing = state.require_timing()
    prompt = agent_prompt or _default_music_prompt(title=episode.title, tone=episode.tone)
    return AssetRequest(
        request_id="sound-music-001",
        kind="music",
        prompt=prompt,
        duration_sec=timing.duration_sec,
        style_tags=tuple(tag for tag in ("music", "background", episode.tone or "") if tag),
        metadata={
            "stage": "sound",
            "scope": "episode",
            "start_sec": 0.0,
            "end_sec": timing.duration_sec,
            "duck_under_voiceover": True,
            **({"agent_diagnostics": (agent_diagnostic,)} if agent_diagnostic else {}),
        },
    )


def _sfx_request(*, scene: ScenePlan, index: int, agent_prompt: str | None, agent_diagnostic: dict | None) -> AssetRequest:
    start_sec = scene.metadata.get("start_sec")
    end_sec = scene.metadata.get("end_sec")
    raw_prompt = agent_prompt or _default_sfx_prompt(scene)
    prompt = _fit_provider_text(raw_prompt, max_chars=SFX_PROMPT_MAX_CHARS)
    return AssetRequest(
        request_id=f"sound-sfx-{index:03d}",
        kind="sfx",
        scene_id=scene.scene_id,
        prompt=prompt,
        duration_sec=scene.actual_duration_sec,
        style_tags=("sfx", "ambient", scene.role),
        required=False,
        metadata={
            "stage": "sound",
            "scope": "scene",
            "scene_role": scene.role,
            "start_sec": start_sec,
            "end_sec": end_sec,
            "duck_under_voiceover": True,
            "prompt_original_char_count": len(raw_prompt),
            "prompt_max_char_count": SFX_PROMPT_MAX_CHARS,
            "prompt_truncated": len(prompt) < len(raw_prompt),
            **({"agent_diagnostics": (agent_diagnostic,)} if agent_diagnostic else {}),
        },
    )


def _default_music_prompt(*, title: str, tone: str | None) -> str:
    parts = [
        f"subtle background score for {title}",
        "cinematic documentary",
        "slow evolving bed",
        "support narration",
        "do not overpower voiceover",
    ]
    if tone:
        parts.append(tone)
    return ", ".join(parts)


def _default_sfx_prompt(scene: ScenePlan) -> str:
    return ", ".join(
        (
            f"subtle ambience for scene: {scene.title}",
            f"narration context: {scene.narration}",
            "natural low-volume texture",
            "support voiceover",
        )
    )


def _fit_provider_text(value: str, *, max_chars: int) -> str:
    text = " ".join(value.split()).strip()
    if len(text) <= max_chars:
        return text
    suffix = "..."
    return text[: max_chars - len(suffix)].rstrip(" ,.;:-") + suffix
