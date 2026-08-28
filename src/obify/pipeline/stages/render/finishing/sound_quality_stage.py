from __future__ import annotations

import json
from dataclasses import dataclass, replace
from typing import Any

from obify.agents import AgentContractError, AgentInput, AgentRegistry, agent_failure_diagnostic, validated_intent
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.observability.activity import emit_file_written, emit_stage_activity
from obify.pipeline.shared.creative_brief import creative_brief_for_role
from obify.pipeline.stages.prepare.sound.direction_stage import sound_timeline_mode
from obify.pipeline.stages.prepare.sound.timeline import SoundTimelineError, validate_sound_timeline
from obify.pipeline.stages.render.finishing.audio_mix_stage import AudioMixStage


@dataclass(frozen=True)
class SoundQualityStage:
    """Audit the completed editorial mix and make one safe, asset-free repair attempt."""

    agents: AgentRegistry | None = None
    ffmpeg_exe: str = "ffmpeg"
    name: str = "sound_quality"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if sound_timeline_mode(context.settings) == "legacy":
            return self._write(context, state, status="legacy", initial={}, final={}, repair=None)
        initial = _audit(context, state)
        story = self._story_review(context, state, initial)
        initial["story_review"] = story
        repair = _safe_repair(initial)
        current = state
        if repair is not None:
            emit_stage_activity(
                context,
                stage=self.name,
                action="repairing final audio mix",
                subject=repair["reason"],
                prefix="Sound Quality",
            )
            repaired_context = replace(context, settings=_settings_with_repair(context.settings, repair))
            current = AudioMixStage(ffmpeg_exe=self.ffmpeg_exe).run(repaired_context, current)
            final = _audit(repaired_context, current)
            final["story_review"] = self._story_review(repaired_context, current, final)
            status = "fixed" if _approved(final) else "blocked"
        else:
            final = initial
            status = "approved" if _approved(final) else "blocked"
        return self._write(
            context,
            current,
            status=status,
            initial=initial,
            final=final,
            repair=repair,
        )

    def _story_review(
        self, context: PipelineContext, state: PipelineState, audit: dict[str, Any]
    ) -> dict[str, Any]:
        if self.agents is None or self.agents.get("quality_reviewer") is None:
            return {"status": "unavailable", "reason": "quality_reviewer_not_configured"}
        timeline = state.sound_timeline
        result = self.agents.run(
            AgentInput(
                role="quality_reviewer",
                creative_brief=creative_brief_for_role(context, state, "quality_reviewer"),
                task=(
                    "Act as Obify's internal Sound Quality Reviewer. Judge whether the completed "
                    "editorial sound supports the episode's emotional arc, reveals, pacing, and "
                    "narration clarity. This is not creator feedback: approve only if the supplied "
                    "sound plan and mix evidence are ready to deliver. A revision that needs new "
                    "music, SFX, or narration must be blocked rather than assumed repairable."
                ),
                context={
                    "stage": "sound_quality",
                    "sound_timeline": _timeline_payload(timeline),
                    "audio_audit": audit,
                    "script_segments": tuple(
                        {"segment_id": item.segment_id, "text": item.text}
                        for item in (state.script.segments if state.script else ())
                    ),
                },
                constraints=(
                    "judge only supplied evidence",
                    "treat narration clarity and intended silence as higher priority than decoration",
                    "return approved, revise, or blocked with audio-category findings",
                ),
            )
        )
        try:
            intent = validated_intent(result, role="quality_reviewer", required_keys=("status", "reason"))
        except AgentContractError as exc:
            return {
                "status": "unavailable",
                "reason": "quality_reviewer_contract_failure",
                "diagnostic": agent_failure_diagnostic(
                    result,
                    role="quality_reviewer",
                    source="sound_quality_reviewer",
                    error=exc,
                    stage=self.name,
                    fallback="deterministic sound review only",
                ),
            }
        return {
            "status": intent.get("status"),
            "reason": intent.get("reason"),
            "audio_score": intent.get("audio_score"),
            "recommendations": tuple(intent.get("recommendations") or ()),
            "findings": tuple(item for item in intent.get("findings") or () if isinstance(item, dict)),
        }

    def _write(
        self,
        context: PipelineContext,
        state: PipelineState,
        *,
        status: str,
        initial: dict[str, Any],
        final: dict[str, Any],
        repair: dict[str, Any] | None,
    ) -> PipelineState:
        path = context.cache.review_artifact("sound-quality")
        payload = {
            "kind": "obify.v2.sound_quality",
            "status": status,
            "initial": initial,
            "repair": repair,
            "final": final,
            "next_action": _next_action(status, final),
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        emit_file_written(context, stage=self.name, kind="log", path=path)
        emit_stage_activity(
            context,
            stage=self.name,
            action="approved sound" if status == "approved" else "fixed sound" if status == "fixed" else "blocked sound",
            subject=status,
            detail=_next_action(status, final),
            status="done" if status in {"approved", "fixed", "legacy"} else "failed",
            prefix="Sound Quality",
        )
        if state.assembly is None:
            return state.with_artifact("sound_quality", payload)
        assembly = replace(
            state.assembly,
            metadata={
                **state.assembly.metadata,
                "sound_quality_status": status,
                "sound_quality_report_path": context.project.relative_path(path),
            },
        )
        return state.with_assembly(assembly).with_artifact("sound_quality", payload)


def _audit(context: PipelineContext, state: PipelineState) -> dict[str, Any]:
    findings: list[dict[str, str]] = []
    if state.assembly is None:
        findings.append(_finding("error", "final assembly is missing", "render the final assembly first"))
        return {"approved": False, "findings": findings}
    status = state.assembly.metadata.get("audio_mix_status")
    if status != "mixed":
        findings.append(_finding("error", f"audio mix status is {status or 'missing'}", "rerun audio mix"))
    try:
        if state.sound_timeline is not None:
            validate_sound_timeline(state.sound_timeline)
    except SoundTimelineError as exc:
        findings.append(_finding("error", str(exc), "repair the editorial sound timeline"))
    report = _read_json(context.cache.review_artifact("audio-mix"))
    measurements = report.get("measurements") if isinstance(report.get("measurements"), dict) else {}
    inputs = report.get("inputs") if isinstance(report.get("inputs"), list) else []
    policy = report.get("policy") if isinstance(report.get("policy"), dict) else {}
    mean = _number(measurements.get("mean_volume_db"))
    peak = _number(measurements.get("max_volume_db"))
    if mean is None or peak is None:
        findings.append(_finding("error", "final mix has no measurable loudness", "rerun FFmpeg audio mix"))
    elif peak > -0.1:
        findings.append(_finding("repairable", f"final mix peaks too close to clipping ({peak:.1f} dB)", "increase headroom"))
    elif mean > -10.0:
        findings.append(_finding("repairable", f"final mix is too hot ({mean:.1f} dB mean)", "lower program loudness"))
    elif mean < -28.0:
        findings.append(_finding("repairable", f"final mix is too quiet ({mean:.1f} dB mean)", "raise program loudness"))
    music_inputs = sorted(
        (item for item in inputs if isinstance(item, dict) and item.get("kind") == "music"),
        key=lambda item: float(item.get("start_sec") or 0.0),
    )
    if music_inputs and _number(policy.get("music_fade_sec")) == 0:
        findings.append(_finding("repairable", "music cue has no edge fade", "restore safe music fades"))
    if _number(policy.get("music_transition_gap_sec")) == 0 and any(
        abs(float(left.get("end_sec") or 0.0) - float(right.get("start_sec") or 0.0)) < 0.01
        for left, right in zip(music_inputs, music_inputs[1:])
    ):
        findings.append(
            _finding("repairable", "adjacent music cues lack an intentional gap", "restore music gap")
        )
    for cue in state.sound_timeline.cues if state.sound_timeline else ():
        if cue.kind == "silence" or cue.kind not in _enabled_sound_kinds(context.settings):
            continue
        if not _cue_asset_ready(state, cue.cue_id):
            findings.append(_finding("error", f"cue {cue.cue_id} has no ready source asset", "supply or approve a replacement audio asset"))
    return {"approved": not findings, "measurements": measurements, "findings": findings}


def _approved(audit: dict[str, Any]) -> bool:
    story = audit.get("story_review") if isinstance(audit.get("story_review"), dict) else {}
    return not audit.get("findings") and story.get("status") not in {"revise", "blocked"}


def _safe_repair(audit: dict[str, Any]) -> dict[str, Any] | None:
    findings = audit.get("findings") if isinstance(audit.get("findings"), list) else []
    repairable = [item for item in findings if isinstance(item, dict) and item.get("severity") == "repairable"]
    if not repairable or any(item.get("severity") == "error" for item in findings if isinstance(item, dict)):
        return None
    messages = " ".join(str(item.get("message") or "") for item in repairable)
    repair: dict[str, Any] = {"reason": []}
    if "peaks too close" in messages:
        repair.update({"target_true_peak_db": -2.0})
        repair["reason"].append("increase_headroom")
    if "too hot" in messages:
        repair.update({"target_lufs_delta": -2.0})
        repair["reason"].append("lower_program_loudness")
    if "too quiet" in messages:
        repair.update({"target_lufs_delta": 2.0})
        repair["reason"].append("raise_program_loudness")
    if "no edge fade" in messages:
        repair.update({"music_fade_sec": 0.35})
        repair["reason"].append("restore_music_fades")
    if "lack an intentional gap" in messages:
        repair.update({"music_transition_gap_sec": 0.25})
        repair["reason"].append("restore_music_gap")
    repair["reason"] = ",".join(repair["reason"])
    return repair if repair["reason"] else None


def _settings_with_repair(settings: dict[str, Any], repair: dict[str, Any]) -> dict[str, Any]:
    updated = dict(settings)
    mix = dict(updated.get("audio_mix") or {})
    if "target_true_peak_db" in repair:
        mix["target_true_peak_db"] = repair["target_true_peak_db"]
    if "target_lufs_delta" in repair:
        current = _number(mix.get("target_lufs")) or -16.0
        mix["target_lufs"] = max(-30.0, min(-8.0, current + float(repair["target_lufs_delta"])))
    for key in ("music_fade_sec", "music_transition_gap_sec"):
        if key in repair:
            mix[key] = repair[key]
    updated["audio_mix"] = mix
    return updated


def _cue_asset_ready(state: PipelineState, cue_id: str) -> bool:
    if state.assets is None:
        return False
    return any(
        asset.metadata.get("sound_cue_id") == cue_id and asset.metadata.get("sound_cue_ready") is True
        for asset in state.assets.assets
    )


def _enabled_sound_kinds(settings: dict[str, Any]) -> set[str]:
    generation = settings.get("generation") if isinstance(settings.get("generation"), dict) else {}
    kinds: set[str] = set()
    if isinstance(generation.get("music"), dict) and generation["music"].get("enabled") is True:
        kinds.add("music")
    if isinstance(generation.get("sfx"), dict) and generation["sfx"].get("enabled") is True:
        kinds.update({"ambience", "sfx"})
    return kinds


def _timeline_payload(timeline: Any) -> tuple[dict[str, Any], ...]:
    if timeline is None:
        return ()
    return tuple(
        {
            "cue_id": cue.cue_id,
            "kind": cue.kind,
            "playback_mode": cue.playback_mode,
            "start_sec": cue.start_sec,
            "end_sec": cue.end_sec,
            "story_purpose": cue.story_purpose,
            "mood": cue.mood,
        }
        for cue in timeline.cues
    )


def _finding(severity: str, message: str, fix_hint: str) -> dict[str, str]:
    return {"severity": severity, "category": "audio", "message": message, "fix_hint": fix_hint}


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _read_json(path: Any) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _next_action(status: str, final: dict[str, Any]) -> str:
    if status == "approved":
        return "Sound approved automatically; continue to final review."
    if status == "fixed":
        return "Sound was repaired automatically with existing assets; continue to final review."
    if status == "legacy":
        return "Legacy sound mode retains its existing review path."
    story = final.get("story_review") if isinstance(final.get("story_review"), dict) else {}
    if story.get("status") in {"revise", "blocked"}:
        return "Sound needs a creative revision that may require new media or narration approval."
    return "Resolve the reported sound issue, then rerun finalize and review."
