from __future__ import annotations

import json
import math
import subprocess
from dataclasses import dataclass, replace
from pathlib import Path

from obify.domain import AssemblyPlan
from obify.pipeline.context import PipelineContext
from obify.pipeline.stage_activity import emit_file_written, emit_stage_activity
from obify.pipeline.state import PipelineState
from obify.storage import ArtifactRef


TARGET_INTEGRATED_LUFS = -16.0
TARGET_TRUE_PEAK_DB = -1.5
TARGET_LRA = 11.0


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
        source_path = _base_picture_source_path(context.project.resolve(state.assembly.output_path))
        report_path = context.cache.review_artifact("audio-mix")
        inputs = _audio_inputs(context, state)
        if not source_path.exists() or not inputs:
            skip_reason = "missing_picture_source" if not source_path.exists() else "no_usable_audio_inputs"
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
                skip_reason=skip_reason,
            )
            emit_file_written(context, stage=self.name, kind="log", path=report_path)
            assembly = _assembly_with_audio_mix_status(state.assembly, "skipped")
            return state.with_assembly(assembly).with_artifact(
                "audio_mix", {"status": "skipped", "path": context.project.relative_path(report_path), "reason": skip_reason}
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
        result = _mix_command(self.ffmpeg_exe, source_path=source_path, output_path=output_path, inputs=inputs)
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
                error=result.stderr.strip() or "ffmpeg audio mix did not create output",
            )
            emit_file_written(context, stage=self.name, kind="log", path=report_path)
            assembly = _assembly_with_audio_mix_status(state.assembly, "failed")
            return state.with_assembly(assembly).with_artifact(
                "audio_mix", {"status": "failed", "path": context.project.relative_path(report_path)}
            )

        measurements = _measure_audio(output_path)
        assembly = _assembly_with_audio_mix_status(
            replace(state.assembly, output_path=context.project.relative_path(output_path)),
            "mixed",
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
            measurements=measurements,
        )
        emit_file_written(context, stage=self.name, kind="log", path=report_path)
        return (
            state.with_assembly(assembly)
            .with_artifact("audio_mix", {"status": "mixed", "path": context.project.relative_path(report_path)})
            .with_registered_artifact(ArtifactRef("assembly-final-audio", output_path, "audio", self.name, {}))
        )


def _assembly_with_audio_mix_status(
    assembly: AssemblyPlan,
    status: str,
    *,
    measurements: dict[str, float | str] | None = None,
) -> AssemblyPlan:
    metadata = {
        **assembly.metadata,
        "audio_mix_status": status,
        "audio_target_lufs": TARGET_INTEGRATED_LUFS,
        "audio_target_true_peak_db": TARGET_TRUE_PEAK_DB,
        "audio_target_lra": TARGET_LRA,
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


def _audio_inputs(context: PipelineContext, state: PipelineState) -> list[_AudioInput]:
    candidates: list[_AudioInput] = []
    if state.timing is not None and state.timing.voiceover is not None:
        candidates.append(
            _AudioInput(
                "voiceover",
                context.project.resolve(state.timing.voiceover.path),
                target_lufs=TARGET_INTEGRATED_LUFS,
                audio_role="voiceover",
                volume=1.0,
            )
        )
    if state.assets is not None:
        requests = {request.request_id: request for request in state.assets.requests}
        for asset in state.assets.assets:
            if asset.kind in {"music", "sfx"}:
                request = requests.get(asset.asset_id)
                metadata = request.metadata if request is not None else {}
                audio_role = _audio_role(asset.kind, metadata)
                target_lufs = _target_lufs(asset.kind, audio_role, metadata)
                duck = metadata.get("duck_under_voiceover") is True
                candidates.append(
                    _AudioInput(
                        asset.kind,
                        context.project.resolve(asset.path),
                        _cue_start_sec(metadata),
                        _cue_end_sec(metadata),
                        audio_role=audio_role,
                        target_lufs=target_lufs,
                        duck_under_voiceover=duck,
                        volume=_volume_for_audio_input(asset.kind, audio_role=audio_role, target_lufs=target_lufs, duck=duck),
                    )
                )
    return [candidate for candidate in candidates if candidate.path.exists() and _has_audio_stream(candidate.path)]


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


def _volume_for_audio_input(kind: str, *, audio_role: str, target_lufs: float, duck: bool) -> float:
    if kind == "voiceover":
        return 1.0
    role_caps = {
        "music_bed": 0.25,
        "ambience_bed": 0.12,
        "sfx_moment": 0.55,
        "sfx": 0.20,
    }
    role_floors = {
        "music_bed": 0.06,
        "ambience_bed": 0.025,
        "sfx_moment": 0.09,
        "sfx": 0.04,
    }
    relative = math.pow(10.0, (target_lufs - TARGET_INTEGRATED_LUFS) / 20.0)
    if duck and audio_role != "sfx_moment":
        relative *= 0.82
    floor = role_floors.get(audio_role, role_floors.get(kind, 0.04))
    cap = role_caps.get(audio_role, role_caps.get(kind, 0.2))
    return round(min(cap, max(floor, relative)), 4)


def _has_audio_stream(path: Path) -> bool:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_type", "-of", "json", str(path)],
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
) -> subprocess.CompletedProcess[str]:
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
    for index, audio in enumerate(inputs, start=2):
        args.extend(["-i", str(audio.path)])
        delay_ms = int(round(audio.start_sec * 1000))
        delay = f",adelay={delay_ms}:all=1" if delay_ms else ""
        trim = ""
        if audio.duration_sec is not None and audio.duration_sec > 0:
            trim = f",atrim=0:{audio.duration_sec:.6f},asetpts=PTS-STARTPTS"
        filters.append(f"[{index}:a]aresample=48000{trim},volume={audio.volume:.4f}{delay}[a{index}]")
        labels.append(f"[a{index}]")
    filters.append(
        f"{''.join(labels)}amix=inputs={len(labels)}:duration=first:dropout_transition=0:normalize=0,"
        f"alimiter=limit=0.95,loudnorm=I={TARGET_INTEGRATED_LUFS}:TP={TARGET_TRUE_PEAK_DB}:LRA={TARGET_LRA}[mix]"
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


def _source_duration_sec(path: Path) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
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
    measurements: dict[str, float | str] | None = None,
    error: str | None = None,
    skip_reason: str | None = None,
) -> None:
    payload = {
        "kind": "obify.v2.audio_mix",
        "status": status,
        "policy": {
            "target_lufs": TARGET_INTEGRATED_LUFS,
            "target_true_peak_db": TARGET_TRUE_PEAK_DB,
            "target_lra": TARGET_LRA,
            "normalization_filter": "loudnorm",
            "limiter": "alimiter=limit=0.95",
            "mix_owner": "audio_mix_stage",
            "voiceover_volume": 1.0,
            "music_default_target_lufs": -24.0,
            "ambience_default_target_lufs": -30.0,
            "sfx_default_target_lufs": -19.0,
            "sfx_moment_policy": "short accents sit above music/ambience while staying below voiceover",
        },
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
                "target_lufs": audio.target_lufs,
                "duck_under_voiceover": audio.duck_under_voiceover,
                "volume": audio.volume,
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
