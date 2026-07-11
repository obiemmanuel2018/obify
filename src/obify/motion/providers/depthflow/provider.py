from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Any, Protocol

from obify.domain.motion import MotionProviderRequest, MotionProviderResult
from obify.motion.duration import FFmpegMotionDurationAdapter, MotionDurationAdapter
from obify.motion.providers.base import MotionProviderError
from obify.motion.registry import DEPTHFLOW_MOTION_CAPABILITIES


class DepthFlowMotionProviderError(MotionProviderError):
    """Raised when DepthFlow local motion rendering fails."""


@dataclass(frozen=True)
class DepthFlowCommandResult:
    """Result returned by the DepthFlow command runner boundary."""

    returncode: int
    stdout: str = ""
    stderr: str = ""
    elapsed_sec: float | None = None


class DepthFlowCommandRunner(Protocol):
    """Execution boundary for DepthFlow CLI commands."""

    def run(self, command: list[str], *, timeout_sec: float) -> DepthFlowCommandResult:
        ...


@dataclass(frozen=True)
class SubprocessDepthFlowCommandRunner:
    """Run DepthFlow through the local command line executable."""

    def run(self, command: list[str], *, timeout_sec: float) -> DepthFlowCommandResult:
        started = time.perf_counter()
        env = os.environ.copy()
        env.setdefault("PYTHONIOENCODING", "utf-8")
        env.setdefault("PYTHONUTF8", "1")
        env.setdefault("NO_COLOR", "1")
        env.setdefault("TERM", "dumb")
        env.setdefault("TURBOPIPE", "0")
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                env=env,
                encoding="utf-8",
                errors="replace",
            )
        except FileNotFoundError as exc:
            raise DepthFlowMotionProviderError(
                "DepthFlow executable was not found. Install DepthFlow or set motion.depthflow.exe."
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise DepthFlowMotionProviderError(f"DepthFlow render timed out after {timeout_sec:.0f}s") from exc
        except OSError as exc:
            raise DepthFlowMotionProviderError(f"DepthFlow render could not start: {exc}") from exc
        return DepthFlowCommandResult(
            returncode=result.returncode,
            stdout=_clean_process_text(result.stdout or ""),
            stderr=_clean_process_text(result.stderr or ""),
            elapsed_sec=round(time.perf_counter() - started, 3),
        )


@dataclass(frozen=True)
class DepthFlowMotionProvider:
    """Render MotionProviderRequest objects through the local DepthFlow CLI."""

    root: Path | None = None
    executable: str = "depthflow"
    scene_executable: str | None = None
    keep_provider_raw: bool = False
    runner: DepthFlowCommandRunner = field(default_factory=SubprocessDepthFlowCommandRunner)
    duration_adapter: MotionDurationAdapter | None = field(default_factory=FFmpegMotionDurationAdapter)
    timeout_sec: float = 1800.0
    capabilities = DEPTHFLOW_MOTION_CAPABILITIES

    def render(self, request: MotionProviderRequest) -> MotionProviderResult:
        if request.provider != "depthflow":
            raise DepthFlowMotionProviderError(
                f"DepthFlowMotionProvider cannot render provider {request.provider!r}"
            )
        source_path = _resolve(self.root, request.source_path)
        output_path = _resolve(self.root, request.output_path)
        if not source_path.exists():
            raise DepthFlowMotionProviderError(f"DepthFlow source image does not exist: {source_path}")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        target_duration = _target_duration(request)
        raw_output_path = _raw_output_path(output_path)
        safe_crop = _safe_crop_factor(request.params)
        cropped_output_path: Path | None = None
        depth_path = _resolve_depth_path(self.root, request.params.get("depth_path"))
        scene_name = _scene_name(request.params)
        if scene_name:
            scene_executable = _scene_python_executable(self.scene_executable)
            if not _executable_available(scene_executable):
                raise DepthFlowMotionProviderError(
                    f"DepthFlow scene Python executable was not found: {scene_executable}. "
                    "Install DepthFlow or set motion.depthflow.scene_executable."
                )
            command = build_depthflow_scene_command(
                request,
                source_path=source_path,
                output_path=raw_output_path,
                executable=scene_executable,
                scene_name=scene_name,
                duration_sec=target_duration,
                depth_path=depth_path,
            )
        else:
            if not _executable_available(self.executable):
                raise DepthFlowMotionProviderError(
                    f"DepthFlow executable was not found: {self.executable}. "
                    "Install DepthFlow or set motion.depthflow.exe."
                )
            command = build_depthflow_command(
                request,
                source_path=source_path,
                output_path=raw_output_path,
                executable=self.executable,
                duration_sec=target_duration,
                depth_path=depth_path,
            )
        result = self.runner.run(command, timeout_sec=self.timeout_sec)
        report_path = _provider_report_path(self.root, request)
        if result.returncode != 0:
            _write_provider_report(
                report_path,
                request=request,
                source_path=source_path,
                raw_output_path=raw_output_path,
                output_path=output_path,
                depth_path=depth_path,
                target_duration=target_duration,
                command=command,
                result=result,
                duration_fit=None,
                safe_crop=safe_crop,
                cropped_output_path=None,
                status="failed",
            )
            raise DepthFlowMotionProviderError(_command_error_message(result))
        if not raw_output_path.exists() or raw_output_path.stat().st_size <= 0:
            _write_provider_report(
                report_path,
                request=request,
                source_path=source_path,
                raw_output_path=raw_output_path,
                output_path=output_path,
                depth_path=depth_path,
                target_duration=target_duration,
                command=command,
                result=result,
                duration_fit=None,
                safe_crop=safe_crop,
                cropped_output_path=None,
                status="failed",
            )
            raise DepthFlowMotionProviderError(f"DepthFlow did not write raw output video: {raw_output_path}")
        duration_source_path = raw_output_path
        if safe_crop > 1.0:
            cropped_output_path = _safe_crop_output_path(output_path)
            try:
                _apply_safe_crop(
                    raw_output_path,
                    cropped_output_path,
                    factor=safe_crop,
                    render=_render_params(request.params),
                )
            except DepthFlowMotionProviderError:
                _write_provider_report(
                    report_path,
                    request=request,
                    source_path=source_path,
                    raw_output_path=raw_output_path,
                    output_path=output_path,
                    depth_path=depth_path,
                    target_duration=target_duration,
                    command=command,
                    result=result,
                    duration_fit={"operation": "safe_crop_failed"},
                    safe_crop=safe_crop,
                    cropped_output_path=cropped_output_path,
                    status="failed",
                )
                raise
            duration_source_path = cropped_output_path
        duration_fit = None
        if self.duration_adapter is not None:
            duration_fit = self.duration_adapter.fit_to_duration(
                duration_source_path,
                output_path,
                target_duration_sec=target_duration,
            )
        elif cropped_output_path is not None:
            cropped_output_path.replace(output_path)
        elif raw_output_path != output_path:
            raw_output_path.replace(output_path)
        if not output_path.exists() or output_path.stat().st_size <= 0:
            _write_provider_report(
                report_path,
                request=request,
                source_path=source_path,
                raw_output_path=raw_output_path,
                output_path=output_path,
                depth_path=depth_path,
                target_duration=target_duration,
                command=command,
                result=result,
                duration_fit=duration_fit,
                safe_crop=safe_crop,
                cropped_output_path=cropped_output_path,
                status="failed",
            )
            raise DepthFlowMotionProviderError(f"DepthFlow duration fit did not write output video: {output_path}")
        if not self.keep_provider_raw and raw_output_path != output_path:
            raw_output_path.unlink(missing_ok=True)
        if cropped_output_path is not None and cropped_output_path != output_path and cropped_output_path.exists():
            cropped_output_path.unlink(missing_ok=True)
        _write_provider_report(
            report_path,
            request=request,
            source_path=source_path,
            raw_output_path=raw_output_path,
            output_path=output_path,
            depth_path=depth_path,
            target_duration=target_duration,
            command=command,
            result=result,
            duration_fit=duration_fit,
            safe_crop=safe_crop,
            cropped_output_path=cropped_output_path,
            status="rendered",
        )
        return MotionProviderResult(
            request_id=request.request_id,
            clip_id=request.clip_id,
            provider="depthflow",
            output_path=output_path.as_posix(),
            status="rendered",
            duration_sec=target_duration,
            report_path=report_path.as_posix(),
            metadata={
                "provider_report": report_path.as_posix(),
                "command": command,
                "render_mode": "depth_scene" if scene_name else "cli_camera",
                "duration_sec": target_duration,
                "elapsed_sec": result.elapsed_sec,
                "duration_adapter": type(self.duration_adapter).__name__ if self.duration_adapter is not None else None,
            },
        )


def build_depthflow_command(
    request: MotionProviderRequest,
    *,
    source_path: Path,
    output_path: Path,
    executable: str = "depthflow",
    duration_sec: float | None = None,
    depth_path: Path | None = None,
) -> list[str]:
    """Build the local DepthFlow command for a motion request."""

    params = request.params
    target_duration = _target_duration(request) if duration_sec is None else round(float(duration_sec), 3)
    render = _render_params(params)
    command = [
        executable,
        "input",
        "--image",
        source_path.as_posix(),
    ]
    if depth_path is not None:
        command.extend(["--depth", depth_path.as_posix()])
    command.extend(_camera_commands(params))
    command.extend(
        [
            "h264",
            "--preset",
            str(params.get("encoder_preset") or "veryfast"),
            "--tune",
            str(params.get("encoder_tune") or "stillimage"),
            "main",
            "--render",
            "--time",
            f"{target_duration:.3f}",
            "--output",
            output_path.as_posix(),
        ]
    )
    _append_int(command, "--width", render.get("width"))
    _append_int(command, "--height", render.get("height"))
    _append_float(command, "--fps", render.get("fps"))
    _append_float(command, "--ssaa", render.get("ssaa"))
    _append_float(command, "--quality", render.get("quality"))
    command.append("--turbo" if params.get("turbo") is True else "--no-turbo")
    return command


def build_depthflow_scene_command(
    request: MotionProviderRequest,
    *,
    source_path: Path,
    output_path: Path,
    executable: str,
    scene_name: str,
    duration_sec: float | None = None,
    depth_path: Path | None = None,
) -> list[str]:
    """Build the Python command that renders an approved custom DepthScene preset."""

    target_duration = _target_duration(request) if duration_sec is None else round(float(duration_sec), 3)
    render = _render_params(request.params)
    command = [
        executable,
        _scene_renderer_path().as_posix(),
        "--image",
        source_path.as_posix(),
        "--output",
        output_path.as_posix(),
        "--scene",
        scene_name,
        "--duration",
        f"{target_duration:.3f}",
    ]
    if depth_path is not None:
        command.extend(["--depth", depth_path.as_posix()])
    _append_int(command, "--width", render.get("width"))
    _append_int(command, "--height", render.get("height"))
    _append_float(command, "--fps", render.get("fps"))
    _append_float(command, "--ssaa", render.get("ssaa"))
    _append_float(command, "--quality", render.get("quality"))
    return command


def _camera_commands(params: dict[str, Any]) -> list[str]:
    camera = params.get("camera") if isinstance(params.get("camera"), dict) else {}
    zoom_start = _float_or_none(camera.get("zoom_start")) or 1.0
    zoom_end = _float_or_none(camera.get("zoom_end"))
    offset_x = _float_or_none(camera.get("offset_x")) or 0.0
    offset_y = _float_or_none(camera.get("offset_y")) or 0.0
    steady = _float_or_none(camera.get("steady"))
    focus = _float_or_none(camera.get("focus"))
    height = _float_or_none(camera.get("height"))
    isometric = _float_or_none(camera.get("isometric"))
    commands: list[str] = []

    if height is not None:
        commands.extend(["set", "--target", "height", "--value", _format_float(_clamp(height, 0.0, 2.0))])
    if focus is not None:
        commands.extend(["set", "--target", "focus", "--value", _format_float(_clamp(focus, -1.0, 2.0))])
    if isometric is not None:
        commands.extend(["set", "--target", "isometric", "--value", _format_float(_clamp(isometric, 0.0, 1.0))])

    zoom_delta = 0.04 if zoom_end is None else zoom_end - zoom_start
    if abs(zoom_delta) >= 0.005:
        zoom_intensity = _clamp(abs(zoom_delta) * 6.0, 0.18, 1.05)
        if zoom_delta > 0:
            commands.extend(["dolly", "--intensity", _format_float(zoom_intensity), "--no-loop"])

    if abs(offset_x) >= 0.01:
        commands.extend(["horizontal", "--intensity", _format_float(_clamp(abs(offset_x) * 1.5, 0.04, 0.18)), "--no-loop"])
        if offset_x < 0:
            commands.append("--reverse")
        if steady is not None:
            commands.extend(["--steady", _format_float(steady)])
        if isometric is not None:
            commands.extend(["--isometric", _format_float(_clamp(isometric, 0.0, 1.0))])
    if abs(offset_y) >= 0.01:
        commands.extend(["vertical", "--intensity", _format_float(_clamp(abs(offset_y) * 1.5, 0.04, 0.16)), "--no-loop"])
        if offset_y < 0:
            commands.append("--reverse")
        if steady is not None:
            commands.extend(["--steady", _format_float(steady)])
        if isometric is not None:
            commands.extend(["--isometric", _format_float(_clamp(isometric, 0.0, 1.0))])
    return commands


def _scene_name(params: dict[str, Any]) -> str | None:
    value = params.get("depthflow_scene", params.get("scene"))
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()


def _scene_renderer_path() -> Path:
    return Path(__file__).with_name("scene_renderer.py")


def _scene_python_executable(configured: str | None) -> str:
    if isinstance(configured, str) and configured.strip():
        return configured.strip()
    env_value = os.environ.get("OBIFY_DEPTHFLOW_SCENE_PYTHON")
    if env_value:
        return env_value
    uv_tool_python = Path.home() / "AppData" / "Roaming" / "uv" / "tools" / "depthflow" / "Scripts" / "python.exe"
    if uv_tool_python.exists():
        return uv_tool_python.as_posix()
    return sys.executable


def _render_params(params: dict[str, Any]) -> dict[str, Any]:
    nested = params.get("render") if isinstance(params.get("render"), dict) else {}
    return {
        "fps": nested.get("fps", params.get("fps")),
        "width": nested.get("width", params.get("width")),
        "height": nested.get("height", params.get("height")),
        "ssaa": nested.get("ssaa", params.get("ssaa")),
        "quality": nested.get("quality", params.get("quality")),
    }


def _safe_crop_factor(params: dict[str, Any]) -> float:
    factor = _float_or_none(params.get("safe_crop"))
    if factor is None or factor <= 1.0:
        return 1.0
    return round(_clamp(factor, 1.0, 1.5), 3)


def _target_duration(request: MotionProviderRequest) -> float:
    try:
        duration = float(request.duration_sec)
    except (TypeError, ValueError) as exc:
        raise DepthFlowMotionProviderError(f"{request.request_id}: duration_sec is required for DepthFlow motion") from exc
    if duration <= 0:
        raise DepthFlowMotionProviderError(f"{request.request_id}: duration_sec must be greater than zero")
    return round(duration, 3)


def _resolve(root: Path | None, path: str) -> Path:
    candidate = Path(path)
    if candidate.is_absolute() or root is None:
        return candidate
    return root / candidate


def _resolve_depth_path(root: Path | None, value: object) -> Path | None:
    if not isinstance(value, str) or not value.strip():
        return None
    path = _resolve(root, value.strip())
    if not path.exists():
        raise DepthFlowMotionProviderError(f"DepthFlow depth map does not exist: {path}")
    return path


def _provider_report_path(root: Path | None, request: MotionProviderRequest) -> Path:
    output = _resolve(root, request.output_path)
    try:
        motion_dir = output.parent.parent
    except IndexError:
        motion_dir = output.parent
    return motion_dir / "provider" / f"{request.clip_id}.depthflow.json"


def _raw_output_path(output_path: Path) -> Path:
    return output_path.with_suffix(output_path.suffix + ".provider-raw.mp4")


def _safe_crop_output_path(output_path: Path) -> Path:
    return output_path.with_suffix(output_path.suffix + ".safe-crop.mp4")


def _executable_available(executable: str) -> bool:
    path = Path(executable)
    if path.is_absolute() or path.parent != Path("."):
        return path.exists()
    return shutil.which(executable) is not None


def _append_int(command: list[str], key: str, value: object) -> None:
    if value is None:
        return
    command.extend([key, str(int(value))])


def _append_float(command: list[str], key: str, value: object) -> None:
    number = _float_or_none(value)
    if number is None:
        return
    command.extend([key, _format_float(number)])


def _float_or_none(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int_or_none(value: object) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


def _format_float(value: float) -> str:
    return f"{value:.3f}".rstrip("0").rstrip(".")


def _command_error_message(result: DepthFlowCommandResult) -> str:
    detail = result.stderr.strip() or result.stdout.strip() or "unknown DepthFlow error"
    return f"DepthFlow render failed: {detail}"


def _tail(text: str, *, limit: int = 4000) -> str:
    text = text or ""
    if len(text) <= limit:
        return text
    return text[-limit:]


def _clean_process_text(text: str) -> str:
    """Keep DepthFlow/Rich output readable in provider reports on Windows."""

    if not text:
        return ""
    if "â" in text:
        try:
            repaired = text.encode("cp1252", errors="ignore").decode("utf-8", errors="replace")
        except UnicodeError:
            repaired = text
        else:
            if repaired.count("�") <= text.count("�"):
                text = repaired
    return text


def _apply_safe_crop(
    source_path: Path,
    output_path: Path,
    *,
    factor: float,
    render: dict[str, Any],
    ffmpeg_exe: str = "ffmpeg",
) -> list[str]:
    width = _int_or_none(render.get("width"))
    height = _int_or_none(render.get("height"))
    crop_factor = _format_float(_clamp(factor, 1.0, 1.5))
    if width is not None and width > 0 and height is not None and height > 0:
        video_filter = f"crop=iw/{crop_factor}:ih/{crop_factor},scale={width}:{height}:flags=lanczos"
    else:
        video_filter = (
            f"crop=iw/{crop_factor}:ih/{crop_factor},"
            f"scale=trunc(iw*{crop_factor}/2)*2:trunc(ih*{crop_factor}/2)*2:flags=lanczos"
        )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    command = [
        ffmpeg_exe,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        source_path.as_posix(),
        "-vf",
        video_filter,
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        output_path.as_posix(),
    ]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0 or not output_path.exists() or output_path.stat().st_size <= 0:
        detail = _clean_process_text(result.stderr or result.stdout or "unknown ffmpeg crop error")
        raise DepthFlowMotionProviderError(f"DepthFlow safe crop failed: {detail}")
    return command


def _write_provider_report(
    report_path: Path,
    *,
    request: MotionProviderRequest,
    source_path: Path,
    raw_output_path: Path,
    output_path: Path,
    depth_path: Path | None,
    target_duration: float,
    command: list[str],
    result: DepthFlowCommandResult,
    duration_fit: object | None,
    status: str,
    safe_crop: float = 1.0,
    cropped_output_path: Path | None = None,
) -> None:
    report_path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(duration_fit, dict):
        duration_fit_payload = duration_fit
    elif duration_fit is not None and hasattr(duration_fit, "metadata"):
        duration_fit_payload = duration_fit.metadata
    else:
        duration_fit_payload = {"operation": "not_applied"}
    report = {
        "kind": "obify.v2.motion_provider_report",
        "provider": "depthflow",
        "status": status,
        "request_id": request.request_id,
        "clip_id": request.clip_id,
        "source_path": source_path.as_posix(),
        "depth_path": depth_path.as_posix() if depth_path is not None else None,
        "raw_output_path": raw_output_path.as_posix(),
        "output_path": output_path.as_posix(),
        "duration_sec": target_duration,
        "params": _safe_params(request.params),
        "command": command,
        "duration_fit": duration_fit_payload,
        "safe_crop": safe_crop,
        "cropped_output_path": cropped_output_path.as_posix() if cropped_output_path is not None else None,
        "cropped_output_exists": cropped_output_path.exists() if cropped_output_path is not None else False,
        "cropped_output_size": (
            cropped_output_path.stat().st_size
            if cropped_output_path is not None and cropped_output_path.exists()
            else 0
        ),
        "returncode": result.returncode,
        "stdout_tail": _tail(result.stdout),
        "stderr_tail": _tail(result.stderr),
        "elapsed_sec": result.elapsed_sec,
        "raw_output_exists": raw_output_path.exists(),
        "raw_output_size": raw_output_path.stat().st_size if raw_output_path.exists() else 0,
        "raw_output_kept": raw_output_path.exists() and raw_output_path != output_path,
        "output_exists": output_path.exists(),
        "output_size": output_path.stat().st_size if output_path.exists() else 0,
    }
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _safe_params(params: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in params.items() if key not in {"api_key", "key", "token"}}
