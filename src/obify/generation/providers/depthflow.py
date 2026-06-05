from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from obify.core.duration import FFprobeError, probe_duration_sec
from obify.core.settings import DepthFlowProviderSettings
from obify.generation.errors import NonRetryableProviderError, RetryableProviderError
from obify.generation.models import GenerationJob
from obify.generation.providers.base import ProgressCallback, ProviderResult, emit_progress


DEFAULT_DURATION_SEC = 5.0
MIN_MOTION_DURATION_SEC = 0.25


@dataclass(frozen=True)
class DepthFlowMotionProvider:
    settings: DepthFlowProviderSettings

    def generate_video(
        self,
        job: GenerationJob,
        *,
        progress_callback: ProgressCallback | None = None,
    ) -> ProviderResult:
        _validate_job(job)
        depth_path = ensure_depthflow_depthmap(
            job,
            self.settings,
            progress_callback=progress_callback,
        )
        command = depthflow_command(job, self.settings)
        emit_progress(
            progress_callback,
            {
                "event": "provider_started",
                "provider": "depthflow",
                "scene_id": job.scene_id,
                "asset_type": job.asset_type.value,
                "stage": "starting local depthflow render",
                "command": _redacted_command(command),
            },
        )

        job.output_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                env=_depthflow_env(),
            )
        except FileNotFoundError as exc:
            raise NonRetryableProviderError(
                f"DepthFlow executable not found: {self.settings.exe!r}"
            ) from exc
        except OSError as exc:
            raise RetryableProviderError(f"DepthFlow execution failed: {exc}") from exc

        if completed.returncode != 0:
            stderr = (completed.stderr or "").strip()
            stdout = (completed.stdout or "").strip()
            detail = stderr or stdout or f"exit code {completed.returncode}"
            _discard_partial_output(job.output_path)
            raise RetryableProviderError(f"DepthFlow render failed: {detail}")

        if not job.output_path.exists():
            raise RetryableProviderError(
                f"DepthFlow completed but did not create output: {job.output_path}"
            )
        _validate_motion_output(job)

        emit_progress(
            progress_callback,
            {
                "event": "provider_completed",
                "provider": "depthflow",
                "scene_id": job.scene_id,
                "asset_type": job.asset_type.value,
                "stage": "motion saved",
            },
        )
        return ProviderResult(
            output_path=str(job.output_path),
            metadata={
                "model_id": job.model or self.settings.default_model,
                "command": _redacted_command(command),
                "depth_path": str(depth_path) if depth_path is not None else None,
                "motion_intent": job.params.get("motion_intent"),
            },
        )


def ensure_depthflow_depthmap(
    job: GenerationJob,
    settings: DepthFlowProviderSettings,
    *,
    progress_callback: ProgressCallback | None = None,
) -> Path | None:
    raw = job.params.get("depth_path")
    if raw is None:
        return None
    if job.source_path is None:
        raise NonRetryableProviderError(f"motion job {job.scene_id!r} requires source image")
    depth_path = Path(str(raw))
    if depth_path.exists() and depth_path.stat().st_size > 0:
        emit_progress(
            progress_callback,
            {
                "event": "provider_cached",
                "provider": "depthflow",
                "scene_id": job.scene_id,
                "asset_type": job.asset_type.value,
                "stage": "depth map cache hit",
                "depth_path": str(depth_path),
            },
        )
        return depth_path

    command = depthflow_depth_command(job, settings, depth_path)
    emit_progress(
        progress_callback,
        {
            "event": "provider_depthmap",
            "provider": "depthflow",
            "scene_id": job.scene_id,
            "asset_type": job.asset_type.value,
            "stage": "generating depth map",
            "command": _redacted_command(command),
        },
    )
    depth_path.parent.mkdir(parents=True, exist_ok=True)
    completed = _run_depthflow_command(command)
    if completed.returncode != 0:
        detail = (completed.stderr or "").strip() or (completed.stdout or "").strip()
        raise RetryableProviderError(f"DepthFlow depth map generation failed: {detail}")
    if not depth_path.exists():
        raise RetryableProviderError(
            f"DepthFlow depth map generation did not create output: {depth_path}"
        )
    if depth_path.stat().st_size <= 0:
        raise RetryableProviderError(f"DepthFlow depth map output is empty: {depth_path}")
    return depth_path


def depthflow_depth_command(
    job: GenerationJob,
    settings: DepthFlowProviderSettings,
    depth_path: Path,
) -> list[str]:
    if job.source_path is None:
        raise NonRetryableProviderError(f"motion job {job.scene_id!r} requires source image")
    context = {
        "exe": settings.exe,
        "input": str(job.source_path),
        "output": str(depth_path),
        "depth_estimator": settings.depth_estimator,
        "depth_model": settings.depth_model,
        "depth_dtype": settings.depth_dtype,
    }
    if settings.depth_command_template is not None:
        return _expand_command_template(settings.depth_command_template, context)
    command = [
        settings.exe,
        "estimator",
        settings.depth_estimator,
        "-i",
        str(job.source_path),
        "-o",
        str(depth_path),
        "--dtype",
        settings.depth_dtype,
    ]
    if settings.depth_model:
        command.extend(["--model", settings.depth_model])
    return command


def depthflow_command(job: GenerationJob, settings: DepthFlowProviderSettings) -> list[str]:
    if job.source_path is None:
        raise NonRetryableProviderError(f"motion job {job.scene_id!r} requires source image")

    intent = _motion_intent(job.params.get("motion_intent"))
    context = _command_context(job, settings, intent)
    if settings.command_template is not None:
        return _expand_command_template(settings.command_template, context)

    command = [
        settings.exe,
        "input",
        "-i",
        str(job.source_path),
    ]
    depth_path = job.params.get("depth_path")
    if depth_path is not None:
        command.extend(["-d", str(depth_path)])
    command.extend(_depthflow_animation_args(intent))
    command.extend(
        [
            "main",
            "--render",
            "--no-turbo",
            "-o",
            str(job.output_path),
            "--time",
            context["duration"],
        ]
    )
    command.extend(_resolution_args(job.params.get("resolution")))
    return command


def _command_context(
    job: GenerationJob,
    settings: DepthFlowProviderSettings,
    intent: dict[str, object],
) -> dict[str, str | list[str]]:
    animation_args = _depthflow_animation_args(intent)
    return {
        "exe": settings.exe,
        "input": str(job.source_path),
        "output": str(job.output_path),
        "depth": str(job.params.get("depth_path") or ""),
        "model": str(job.model or settings.default_model),
        "duration": _number(job.params.get("duration_sec"), default=DEFAULT_DURATION_SEC),
        "resolution": str(job.params.get("resolution") or ""),
        "seed": str(job.params.get("seed") or ""),
        "motion": str(intent["move"]),
        "direction": str(intent["direction"]),
        "intensity": str(intent["intensity"]),
        "anchor": str(intent["anchor"]),
        "zoom_scale": _number(intent["zoom_scale"], default=1.0),
        "parallax_strength": _number(intent["parallax_strength"], default=0.45),
        "settle_last_sec": _number(intent["settle_last_sec"], default=0.0),
        "animation": animation_args[0] if animation_args else "",
        "animation_args": animation_args,
        "resolution_args": _resolution_args(job.params.get("resolution")),
    }


def _expand_command_template(
    template: tuple[str, ...],
    context: dict[str, str | list[str]],
) -> list[str]:
    command: list[str] = []
    for part in template:
        if part == "{animation_args}":
            command.extend(str(value) for value in context["animation_args"])
            continue
        if part == "{resolution_args}":
            command.extend(str(value) for value in context["resolution_args"])
            continue
        formatted = part.format(**context)
        if formatted:
            command.append(formatted)
    return command


def _depthflow_animation_args(intent: dict[str, object]) -> list[str]:
    move = str(intent["move"])
    direction = str(intent["direction"])
    strength = _number(intent["parallax_strength"], default=0.45)
    zoom_target = _depthflow_zoom_target(intent.get("zoom_scale"))
    if move == "locked":
        return []
    if move == "pan":
        command = "vertical" if direction in {"up", "down"} else "horizontal"
        args = [command, "--intensity", strength, "--no-loop"]
        if direction in {"left", "down"}:
            args.append("--reverse")
        return args
    if move == "diagonal_pan":
        horizontal = ["horizontal", "--intensity", strength, "--no-loop"]
        vertical = ["vertical", "--intensity", strength, "--no-loop"]
        if "left" in direction:
            horizontal.append("--reverse")
        if "down" in direction:
            vertical.append("--reverse")
        return horizontal + vertical
    if move == "push_pan":
        command = "vertical" if direction in {"up", "down"} else "horizontal"
        args = [command, "--intensity", strength, "--no-loop"]
        if direction in {"left", "down"}:
            args.append("--reverse")
        args.extend([
            "linear",
            "--target",
            "zoom",
            "--low",
            "1",
            "--high",
            zoom_target,
            "zoom",
            "--intensity",
            strength,
        ])
        return args
    if move == "pull":
        return [
            "linear",
            "--target",
            "zoom",
            "--low",
            zoom_target,
            "--high",
            "1",
            "zoom",
            "--intensity",
            strength,
            "--reverse",
        ]
    if move == "drift":
        return ["circle", "--intensity", strength]
    if move == "settle":
        return ["dolly", "--intensity", strength]
    if move == "orbit":
        return ["orbital", "--intensity", strength]
    if move == "dolly_zoom":
        return ["dolly", "--intensity", strength, "--no-loop"]
    if move == "rack_focus":
        blur_strength = _number(max(_float(intent.get("parallax_strength"), default=0.45), 0.35), default=0.45)
        return ["blur", "--intensity", blur_strength, "--start", "0.35", "--end", "1", "--quality", "6"]
    return [
        "linear",
        "--target",
        "zoom",
        "--low",
        "1",
        "--high",
        zoom_target,
        "zoom",
        "--intensity",
        strength,
    ]


def _resolution_args(resolution: Any) -> list[str]:
    if resolution is None:
        return []
    value = str(resolution).strip().lower()
    if not value:
        return []
    if "x" in value:
        width, height = value.split("x", 1)
        args: list[str] = []
        if width:
            args.extend(["-w", width])
        if height:
            args.extend(["-h", height])
        return args
    if value.endswith("p"):
        value = value[:-1]
    return ["-h", value]


def _validate_job(job: GenerationJob) -> None:
    if job.source_path is None:
        raise NonRetryableProviderError(f"motion job {job.scene_id!r} requires source image")
    if not job.source_path.exists():
        raise NonRetryableProviderError(f"motion source image missing: {job.source_path}")


def _validate_motion_output(job: GenerationJob) -> None:
    if job.output_path.stat().st_size <= 0:
        _discard_partial_output(job.output_path)
        raise RetryableProviderError(f"DepthFlow created an empty output: {job.output_path}")
    try:
        duration = probe_duration_sec(job.output_path)
    except FFprobeError as exc:
        _discard_partial_output(job.output_path)
        raise RetryableProviderError(
            f"DepthFlow output could not be probed: {job.output_path}: {exc}"
        ) from exc
    requested = _float(job.params.get("duration_sec"), default=DEFAULT_DURATION_SEC)
    minimum = max(MIN_MOTION_DURATION_SEC, requested * 0.5)
    if duration < minimum:
        _discard_partial_output(job.output_path)
        raise RetryableProviderError(
            "DepthFlow created a truncated output: "
            f"{job.output_path} duration {duration:.3f}s, expected at least {minimum:.3f}s"
        )


def _discard_partial_output(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _run_depthflow_command(command: list[str]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            env=_depthflow_env(),
        )
    except FileNotFoundError as exc:
        raise NonRetryableProviderError("DepthFlow executable not found") from exc
    except OSError as exc:
        raise RetryableProviderError(f"DepthFlow execution failed: {exc}") from exc


def _motion_intent(raw: Any) -> dict[str, object]:
    if not isinstance(raw, dict):
        return {
            "move": "push",
            "direction": "in",
            "intensity": "subtle",
            "anchor": "center",
            "zoom_scale": 1.08,
            "parallax_strength": 0.35,
            "settle_last_sec": 0.0,
        }
    return {
        "move": raw.get("move") or "push",
        "direction": raw.get("direction") or "in",
        "intensity": raw.get("intensity") or "subtle",
        "anchor": raw.get("anchor") or "center",
        "zoom_scale": raw.get("zoom_scale") or 1.08,
        "parallax_strength": raw.get("parallax_strength") or 0.35,
        "settle_last_sec": raw.get("settle_last_sec") or 0.0,
    }


def _number(value: Any, *, default: float) -> str:
    number = _float(value, default=default)
    return f"{number:g}"


def _float(value: Any, *, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _depthflow_zoom_target(value: Any) -> str:
    zoom_scale = max(_float(value, default=1.08), 1.001)
    return _number(1 / zoom_scale, default=0.92)


def _redacted_command(command: list[str]) -> list[str]:
    return [str(part) for part in command]


def _depthflow_env() -> dict[str, str]:
    env = dict(os.environ)
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("BROKEN_TORCH", "0")
    return env
