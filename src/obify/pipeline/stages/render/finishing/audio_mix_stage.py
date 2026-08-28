from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from obify.domain import AssemblyPlan
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.observability.activity import emit_file_written, emit_stage_activity
from obify.pipeline.contracts.state import PipelineState
from obify.storage import ArtifactRef
from obify.pipeline.stages.prepare.sound.direction_stage import sound_timeline_mode
from obify.pipeline.stages.prepare.sound.timeline import validate_sound_timeline


DEFAULT_TARGET_INTEGRATED_LUFS = -16.0
DEFAULT_TARGET_TRUE_PEAK_DB = -1.5
DEFAULT_TARGET_LRA = 11.0


@dataclass(frozen=True)
class _AudioMixPolicy:
    """Narration-first defaults suitable for documentary and explainer channels."""

    target_lufs: float = DEFAULT_TARGET_INTEGRATED_LUFS
    target_true_peak_db: float = DEFAULT_TARGET_TRUE_PEAK_DB
    target_lra: float = DEFAULT_TARGET_LRA
    voiceover_volume: float = 1.0
    music_volume: float = 0.18
    ambience_volume: float = 0.08
    sfx_volume: float = 0.15
    sfx_moment_volume: float = 0.40
    ducking_enabled: bool = True
    ducking_factor: float = 0.70
    music_fade_sec: float = 0.35
    music_transition_gap_sec: float = 0.25
    ambience_fade_sec: float = 0.35
    ambience_loop_gap_sec: float = 0.25
    sfx_fade_sec: float = 0.02

    @classmethod
    def from_settings(cls, settings: dict[str, Any]) -> "_AudioMixPolicy":
        raw = settings.get("audio_mix")
        mix = raw if isinstance(raw, dict) else {}
        raw_ducking = mix.get("ducking")
        ducking = raw_ducking if isinstance(raw_ducking, dict) else {}
        defaults = cls()
        return cls(
            target_lufs=_float_setting(
                mix, "target_lufs", defaults.target_lufs, minimum=-30.0, maximum=-8.0
            ),
            target_true_peak_db=_float_setting(
                mix,
                "target_true_peak_db",
                defaults.target_true_peak_db,
                minimum=-12.0,
                maximum=-0.1,
            ),
            target_lra=_float_setting(
                mix, "target_lra", defaults.target_lra, minimum=1.0, maximum=20.0
            ),
            voiceover_volume=_float_setting(
                mix, "voiceover_volume", defaults.voiceover_volume, minimum=0.0, maximum=2.0
            ),
            music_volume=_float_setting(
                mix, "music_volume", defaults.music_volume, minimum=0.0, maximum=2.0
            ),
            ambience_volume=_float_setting(
                mix, "ambience_volume", defaults.ambience_volume, minimum=0.0, maximum=2.0
            ),
            sfx_volume=_float_setting(
                mix, "sfx_volume", defaults.sfx_volume, minimum=0.0, maximum=2.0
            ),
            sfx_moment_volume=_float_setting(
                mix, "sfx_moment_volume", defaults.sfx_moment_volume, minimum=0.0, maximum=2.0
            ),
            ducking_enabled=_bool_setting(ducking, "enabled", defaults.ducking_enabled),
            ducking_factor=_float_setting(
                ducking, "factor", defaults.ducking_factor, minimum=0.0, maximum=1.0
            ),
            music_fade_sec=_float_setting(mix, "music_fade_sec", defaults.music_fade_sec, minimum=0.0, maximum=5.0),
            music_transition_gap_sec=_float_setting(mix, "music_transition_gap_sec", defaults.music_transition_gap_sec, minimum=0.0, maximum=5.0),
            ambience_fade_sec=_float_setting(mix, "ambience_fade_sec", defaults.ambience_fade_sec, minimum=0.0, maximum=5.0),
            ambience_loop_gap_sec=_float_setting(mix, "ambience_loop_gap_sec", defaults.ambience_loop_gap_sec, minimum=0.0, maximum=5.0),
            sfx_fade_sec=_float_setting(mix, "sfx_fade_sec", defaults.sfx_fade_sec, minimum=0.0, maximum=1.0),
        )

    def volume_for(self, kind: str, audio_role: str, *, duck: bool) -> float:
        if kind == "voiceover":
            return self.voiceover_volume
        volumes = {
            "music_bed": self.music_volume,
            "ambience_bed": self.ambience_volume,
            "sfx_moment": self.sfx_moment_volume,
            "sfx": self.sfx_volume,
        }
        volume = volumes.get(audio_role, self.music_volume if kind == "music" else self.sfx_volume)
        if duck and self.ducking_enabled and audio_role != "sfx_moment":
            volume *= self.ducking_factor
        return round(volume, 4)

    def report(self) -> dict[str, object]:
        return {
            "target_lufs": self.target_lufs,
            "target_true_peak_db": self.target_true_peak_db,
            "target_lra": self.target_lra,
            "normalization_filter": "loudnorm",
            "limiter": "alimiter=limit=0.95",
            "mix_owner": "audio_mix_stage",
            "voiceover_volume": self.voiceover_volume,
            "music_volume": self.music_volume,
            "ambience_volume": self.ambience_volume,
            "sfx_volume": self.sfx_volume,
            "sfx_moment_volume": self.sfx_moment_volume,
            "ducking_enabled": self.ducking_enabled,
            "ducking_factor": self.ducking_factor,
            "sfx_moment_policy": "short accents sit above music/ambience while staying below voiceover",
            "music_fade_sec": self.music_fade_sec,
            "music_transition_gap_sec": self.music_transition_gap_sec,
            "ambience_fade_sec": self.ambience_fade_sec,
            "ambience_loop_gap_sec": self.ambience_loop_gap_sec,
            "sfx_fade_sec": self.sfx_fade_sec,
        }


@dataclass(frozen=True)
class _AudioInput:
    kind: str
    path: Path
    start_sec: float = 0.0
    end_sec: float | None = None
    audio_role: str | None = None
    target_lufs: float | None = None
    duck_under_voiceover: bool = False
    volume: float = 1.0
    cue_id: str | None = None
    source_duration_sec: float | None = None
    fade_sec: float = 0.0
    loop_gap_sec: float = 0.0
    loop_allowed: bool = False

    @property
    def duration_sec(self) -> float | None:
        if self.end_sec is None:
            return None
        return max(0.0, self.end_sec - self.start_sec)


@dataclass(frozen=True)
class AudioMixStage:
    """Mix available voiceover, music, and SFX beneath the assembled picture."""

    ffmpeg_exe: str = "ffmpeg"
    name: str = "audio_mix"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.assembly is None:
            raise ValueError("PipelineState does not contain an AssemblyPlan.")
        policy = _AudioMixPolicy.from_settings(context.settings)
        if sound_timeline_mode(context.settings) == "editorial" and state.sound_timeline is not None:
            validate_sound_timeline(state.sound_timeline)
        source_path = _base_picture_source_path(context.project.resolve(state.assembly.output_path))
        report_path = context.cache.review_artifact("audio-mix")
        inputs = _audio_inputs(context, state, policy=policy)
        if not source_path.exists() or not inputs:
            skip_reason = (
                "missing_picture_source" if not source_path.exists() else "no_usable_audio_inputs"
            )
            emit_stage_activity(
                context,
                stage=self.name,
                action="skipping audio mix",
                subject=skip_reason,
                detail=f"inputs={len(inputs)}",
                prefix="Audio Mix",
            )
            _write_report(
                report_path,
                status="skipped",
                source_path=source_path,
                output_path=source_path,
                inputs=inputs,
                policy=policy,
                skip_reason=skip_reason,
            )
            emit_file_written(context, stage=self.name, kind="log", path=report_path)
            assembly = _assembly_with_audio_mix_status(state.assembly, "skipped", policy=policy)
            return state.with_assembly(assembly).with_artifact(
                "audio_mix",
                {
                    "status": "skipped",
                    "path": context.project.relative_path(report_path),
                    "reason": skip_reason,
                },
            )

        output_path = _audio_mix_output_path(source_path)
        emit_stage_activity(
            context,
            stage=self.name,
            action="mixing audio",
            subject=f"{len(inputs)} input(s)",
            detail=context.project.relative_path(output_path),
            prefix="Audio Mix",
        )
        result = _mix_command(
            self.ffmpeg_exe,
            source_path=source_path,
            output_path=output_path,
            inputs=inputs,
            policy=policy,
        )
        if result.returncode != 0 or not output_path.exists():
            emit_stage_activity(
                context,
                stage=self.name,
                action="failed audio mix",
                subject=context.project.relative_path(output_path),
                detail=result.stderr.strip() or "ffmpeg audio mix did not create output",
                status="failed",
                prefix="Audio Mix",
            )
            _write_report(
                report_path,
                status="failed",
                source_path=source_path,
                output_path=output_path,
                inputs=inputs,
                policy=policy,
                error=result.stderr.strip() or "ffmpeg audio mix did not create output",
            )
            emit_file_written(context, stage=self.name, kind="log", path=report_path)
            assembly = _assembly_with_audio_mix_status(state.assembly, "failed", policy=policy)
            return state.with_assembly(assembly).with_artifact(
                "audio_mix",
                {"status": "failed", "path": context.project.relative_path(report_path)},
            )

        measurements = _measure_audio(output_path)
        assembly = _assembly_with_audio_mix_status(
            replace(state.assembly, output_path=context.project.relative_path(output_path)),
            "mixed",
            policy=policy,
            measurements=measurements,
        )
        emit_stage_activity(
            context,
            stage=self.name,
            action="mixed audio",
            subject=context.project.relative_path(output_path),
            detail=f"lufs={measurements.get('integrated_lufs', 'unknown')}",
            prefix="Audio Mix",
        )
        _write_report(
            report_path,
            status="mixed",
            source_path=source_path,
            output_path=output_path,
            inputs=inputs,
            policy=policy,
            measurements=measurements,
        )
        emit_file_written(context, stage=self.name, kind="log", path=report_path)
        return (
            state.with_assembly(assembly)
            .with_artifact(
                "audio_mix", {"status": "mixed", "path": context.project.relative_path(report_path)}
            )
            .with_registered_artifact(
                ArtifactRef("assembly-final-audio", output_path, "audio", self.name, {})
            )
        )


def _assembly_with_audio_mix_status(
    assembly: AssemblyPlan,
    status: str,
    *,
    policy: _AudioMixPolicy | None = None,
    measurements: dict[str, float | str] | None = None,
) -> AssemblyPlan:
    policy = policy or _AudioMixPolicy()
    metadata = {
        **assembly.metadata,
        "audio_mix_status": status,
        "audio_target_lufs": policy.target_lufs,
        "audio_target_true_peak_db": policy.target_true_peak_db,
        "audio_target_lra": policy.target_lra,
    }
    if measurements:
        metadata.update({f"audio_{key}": value for key, value in measurements.items()})
    return replace(assembly, metadata=metadata)


def _base_picture_source_path(path: Path) -> Path:
    base_stem = _strip_audio_suffixes(path.stem)
    if base_stem == path.stem:
        return path
    candidate = path.with_name(f"{base_stem}{path.suffix}")
    return candidate if candidate.exists() else path


def _audio_mix_output_path(source_path: Path) -> Path:
    return source_path.with_name(f"{_strip_audio_suffixes(source_path.stem)}.audio.mp4")


def _strip_audio_suffixes(stem: str) -> str:
    while stem.endswith(".audio"):
        stem = stem[: -len(".audio")]
    return stem


def _audio_inputs(
    context: PipelineContext,
    state: PipelineState,
    *,
    policy: _AudioMixPolicy | None = None,
) -> list[_AudioInput]:
    policy = policy or _AudioMixPolicy.from_settings(context.settings)
    candidates: list[_AudioInput] = []
    if state.timing is not None and state.timing.voiceover is not None:
        candidates.append(
            _AudioInput(
                "voiceover",
                context.project.resolve(state.timing.voiceover.path),
                target_lufs=policy.target_lufs,
                audio_role="voiceover",
                volume=policy.voiceover_volume,
                source_duration_sec=state.timing.voiceover.duration_sec,
            )
        )
    timeline_cues = (
        {cue.cue_id: cue for cue in state.sound_timeline.cues}
        if sound_timeline_mode(context.settings) == "editorial" and state.sound_timeline is not None
        else {}
    )
    if state.assets is not None:
        requests = {request.request_id: request for request in state.assets.requests}
        for asset in state.assets.assets:
            if asset.kind in {"music", "sfx"}:
                request = requests.get(asset.asset_id)
                metadata = request.metadata if request is not None else {}
                cue = timeline_cues.get(str(metadata.get("sound_cue_id") or ""))
                if timeline_cues and cue is None:
                    continue
                audio_role = _audio_role(asset.kind, metadata)
                target_lufs = _target_lufs(asset.kind, audio_role, metadata)
                duck = metadata.get("duck_under_voiceover") is True
                candidates.append(
                    _AudioInput(
                        asset.kind,
                        context.project.resolve(asset.path),
                        cue.start_sec if cue is not None else _cue_start_sec(metadata),
                        cue.end_sec if cue is not None else _cue_end_sec(metadata),
                        audio_role=audio_role,
                        target_lufs=target_lufs,
                        duck_under_voiceover=duck,
                        volume=policy.volume_for(asset.kind, audio_role, duck=duck),
                        cue_id=cue.cue_id if cue is not None else None,
                        source_duration_sec=_actual_duration(asset),
                        fade_sec=_fade_for(asset.kind, audio_role, policy),
                        loop_gap_sec=(
                            policy.ambience_loop_gap_sec
                            if audio_role == "ambience_bed"
                            else policy.music_transition_gap_sec
                            if asset.kind == "music"
                            else 0.0
                        ),
                        loop_allowed=asset.kind == "music" or audio_role == "ambience_bed",
                    )
                )
    usable = [
        candidate
        for candidate in candidates
        if candidate.path.exists() and _has_audio_stream(candidate.path)
    ]
    return _apply_music_transition_gaps(usable, policy=policy)


def _actual_duration(asset: Any) -> float | None:
    inspection = asset.metadata.get("audio_inspection") if isinstance(asset.metadata, dict) else None
    value = inspection.get("duration_sec") if isinstance(inspection, dict) else asset.duration_sec
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _fade_for(kind: str, audio_role: str, policy: _AudioMixPolicy) -> float:
    if kind == "music":
        return policy.music_fade_sec
    if audio_role == "ambience_bed":
        return policy.ambience_fade_sec
    return policy.sfx_fade_sec


def _apply_music_transition_gaps(
    inputs: list[_AudioInput], *, policy: _AudioMixPolicy
) -> list[_AudioInput]:
    music = sorted((item for item in inputs if item.kind == "music"), key=lambda item: item.start_sec)
    replacements: dict[int, _AudioInput] = {}
    for left, right in zip(music, music[1:]):
        if abs(left.end_sec - right.start_sec) > 0.01:
            continue
        shortened = max(left.start_sec, left.end_sec - policy.music_transition_gap_sec)
        replacements[id(left)] = replace(left, end_sec=shortened)
    return [replacements.get(id(item), item) for item in inputs]


def _cue_start_sec(metadata: dict[str, object]) -> float:
    try:
        return max(0.0, float(metadata.get("start_sec", 0.0)))
    except (TypeError, ValueError):
        return 0.0


def _cue_end_sec(metadata: dict[str, object]) -> float | None:
    try:
        value = metadata.get("end_sec")
        return max(0.0, float(value)) if value is not None else None
    except (TypeError, ValueError):
        return None


def _audio_role(kind: str, metadata: dict[str, object]) -> str:
    raw = metadata.get("audio_role")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    if kind == "music":
        return "music_bed"
    return "sfx"


def _target_lufs(kind: str, audio_role: str, metadata: dict[str, object]) -> float:
    raw = metadata.get("target_lufs")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw)
    if isinstance(raw, str) and raw.strip():
        try:
            return float(raw)
        except ValueError:
            pass
    if kind == "music":
        return -24.0
    if audio_role == "ambience_bed":
        return -30.0
    if audio_role == "sfx_moment":
        return -22.0
    return -26.0


def _float_setting(
    settings: dict[str, object],
    key: str,
    default: float,
    *,
    minimum: float,
    maximum: float,
) -> float:
    raw = settings.get(key)
    if isinstance(raw, bool):
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return value if minimum <= value <= maximum else default


def _bool_setting(settings: dict[str, object], key: str, default: bool) -> bool:
    raw = settings.get(key)
    return raw if isinstance(raw, bool) else default


def _has_audio_stream(path: Path) -> bool:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a",
            "-show_entries",
            "stream=codec_type",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return False
    try:
        return bool(json.loads(result.stdout).get("streams"))
    except json.JSONDecodeError:
        return False


def _mix_command(
    ffmpeg_exe: str,
    *,
    source_path: Path,
    output_path: Path,
    inputs: list[_AudioInput],
    policy: _AudioMixPolicy | None = None,
) -> subprocess.CompletedProcess[str]:
    policy = policy or _AudioMixPolicy()
    duration_sec = _source_duration_sec(source_path)
    args = [
        ffmpeg_exe,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(source_path),
        "-f",
        "lavfi",
        "-t",
        f"{duration_sec:.6f}",
        "-i",
        "anullsrc=channel_layout=stereo:sample_rate=48000",
    ]
    # Assembly contributes picture only. This stable silent bed ensures the
    # final mixer is the single owner of voiceover, music, and scene SFX.
    filters = ["[1:a]aresample=48000,volume=1.0[bed]"]
    labels = ["[bed]"]
    input_index = 2
    for audio in inputs:
        for part_index, (start_sec, part_duration) in enumerate(_playback_parts(audio), start=1):
            args.extend(["-i", str(audio.path)])
            delay_ms = int(round(start_sec * 1000))
            delay = f",adelay={delay_ms}:all=1" if delay_ms else ""
            fade = _fade_filter(audio.fade_sec, part_duration)
            trim = f",atrim=0:{part_duration:.6f},asetpts=PTS-STARTPTS"
            normalization = (
                f",loudnorm=I={audio.target_lufs:.1f}:TP=-2.0:LRA=11"
                if audio.target_lufs is not None
                else ""
            )
            label = f"a{input_index}_{part_index}"
            filters.append(
                f"[{input_index}:a]aresample=48000{trim}{normalization},volume={audio.volume:.4f}"
                f"{fade}{delay}[{label}]"
            )
            labels.append(f"[{label}]")
            input_index += 1
    filters.append(
        f"{''.join(labels)}amix=inputs={len(labels)}:duration=first:dropout_transition=0:normalize=0,"
        f"alimiter=limit=0.95,loudnorm=I={policy.target_lufs}:TP={policy.target_true_peak_db}:LRA={policy.target_lra}[mix]"
    )
    return subprocess.run(
        [
            *args,
            "-filter_complex",
            ";".join(filters),
            "-map",
            "0:v:0",
            "-map",
            "[mix]",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(output_path),
        ],
        capture_output=True,
        text=True,
    )


def _playback_parts(audio: _AudioInput) -> tuple[tuple[float, float], ...]:
    target = audio.duration_sec
    if target is None or target <= 0:
        return ((audio.start_sec, max(0.1, audio.source_duration_sec or 0.1)),)
    source = audio.source_duration_sec or target
    if source + 0.01 >= target or not audio.loop_allowed:
        return ((audio.start_sec, target),)
    gap = max(0.0, audio.loop_gap_sec)
    count = 1
    while count * source + (count - 1) * gap + 0.01 < target:
        count += 1
    playable_total = max(0.1, target - (count - 1) * gap)
    cursor = audio.start_sec
    remaining = playable_total
    parts: list[tuple[float, float]] = []
    for index in range(count):
        duration = min(source, remaining)
        if duration <= 0:
            break
        parts.append((cursor, duration))
        remaining -= duration
        cursor += duration + (gap if index < count - 1 else 0.0)
    return tuple(parts)


def _fade_filter(fade_sec: float, duration_sec: float) -> str:
    fade = min(max(0.0, fade_sec), max(0.0, duration_sec / 2.0))
    if fade <= 0:
        return ""
    return f",afade=t=in:st=0:d={fade:.6f},afade=t=out:st={duration_sec - fade:.6f}:d={fade:.6f}"


def _source_duration_sec(path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=nw=1:nk=1",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    try:
        return max(0.1, float(result.stdout.strip()))
    except (TypeError, ValueError):
        return 0.1


def _measure_audio(path: Path) -> dict[str, float | str]:
    result = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-i",
            str(path),
            "-af",
            "volumedetect",
            "-vn",
            "-sn",
            "-dn",
            "-f",
            "null",
            "NUL",
        ],
        capture_output=True,
        text=True,
    )
    stderr = result.stderr or ""
    measurements: dict[str, float | str] = {"measurement": "ffmpeg_volumedetect"}
    for line in stderr.splitlines():
        line = line.strip()
        if "mean_volume:" in line:
            value = line.split("mean_volume:", 1)[1].strip().split(" ", 1)[0]
            measurements["mean_volume_db"] = _parse_float(value)
        elif "max_volume:" in line:
            value = line.split("max_volume:", 1)[1].strip().split(" ", 1)[0]
            measurements["max_volume_db"] = _parse_float(value)
    if result.returncode != 0:
        measurements["measurement_error"] = stderr.strip() or "ffmpeg volumedetect failed"
    return {key: value for key, value in measurements.items() if value is not None}


def _parse_float(value: str) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _write_report(
    path: Path,
    *,
    status: str,
    source_path: Path,
    output_path: Path,
    inputs: list[_AudioInput],
    policy: _AudioMixPolicy | None = None,
    measurements: dict[str, float | str] | None = None,
    error: str | None = None,
    skip_reason: str | None = None,
) -> None:
    policy = policy or _AudioMixPolicy()
    payload = {
        "kind": "obify.v2.audio_mix",
        "status": status,
        "policy": policy.report(),
        "source_path": str(source_path),
        "output_path": str(output_path),
        "inputs": [
            {
                "kind": audio.kind,
                "audio_role": audio.audio_role,
                "path": str(audio.path),
                "start_sec": audio.start_sec,
                "end_sec": audio.end_sec,
                "duration_sec": audio.duration_sec,
                "source_duration_sec": audio.source_duration_sec,
                "target_lufs": audio.target_lufs,
                "duck_under_voiceover": audio.duck_under_voiceover,
                "volume": audio.volume,
                "cue_id": audio.cue_id,
                "fade_sec": audio.fade_sec,
                "loop_gap_sec": audio.loop_gap_sec,
                "loop_allowed": audio.loop_allowed,
                "playback_parts": [
                    {"start_sec": start, "duration_sec": duration}
                    for start, duration in _playback_parts(audio)
                ],
            }
            for audio in inputs
        ],
    }
    if measurements:
        payload["measurements"] = measurements
    if error:
        payload["error"] = error
    if skip_reason:
        payload["skip_reason"] = skip_reason
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
