from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from obify.app.settings import Settings
from obify.renderers.v2 import RenderJobRequest, RenderJobResult
from obify.templates.ae_v2 import (
    AETemplateError,
    Mapping,
    Package,
    SlotMapping,
    assess_security,
    resolve_package,
    validate_mapping,
)


class NexrenderBridgeError(RuntimeError):
    """Raised when a v2 render job cannot be converted to a Nexrender job."""


class NexrenderTrustError(NexrenderBridgeError):
    """Raised when production execution targets an unapproved template package."""


@dataclass(frozen=True)
class NexrenderJobExport:
    """Nexrender job JSON produced from one Obify v2 render job."""

    package: Package
    job_path: Path
    job: dict[str, Any]


@dataclass(frozen=True)
class NexrenderRunner:
    """Small boundary around local Nexrender execution."""

    command: str = "nexrender-cli"
    extra_args: tuple[str, ...] = ()

    def available(self) -> bool:
        return Path(self.command).exists() or shutil.which(self.command) is not None

    def run(self, job_path: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            (self.command, "--file", str(job_path), *self.extra_args),
            capture_output=True,
            text=True,
        )


def nexrender_runner_for_context(
    *,
    settings: Settings | None,
    project_root: Path,
) -> NexrenderRunner:
    """Resolve a local Nexrender CLI and the configured Adobe command-line renderer."""
    command = _resolve_nexrender_command(project_root)
    extra_args: tuple[str, ...] = ()
    if settings and settings.after_effects.aerender_exe:
        extra_args += ("--binary", settings.after_effects.aerender_exe)
    if settings and settings.after_effects.nexrender_work_dir:
        extra_args += ("--workpath", str(settings.after_effects.nexrender_work_dir))
    return NexrenderRunner(command=command, extra_args=extra_args)


def export_nexrender_job(
    request: RenderJobRequest,
    *,
    settings: Settings | None = None,
    job_path: Path | None = None,
    require_template_trust: bool = False,
) -> NexrenderJobExport:
    settings = settings or Settings()
    template_id = _template_id(request)
    try:
        package = resolve_package(template_id, settings=settings, project_dir=request.context.project_root)
    except AETemplateError as exc:
        raise NexrenderBridgeError(str(exc)) from exc

    if require_template_trust:
        security = assess_security(package)
        if security.warnings:
            codes = ", ".join(issue.code for issue in security.warnings)
            raise NexrenderTrustError(
                "template trust is not approved for production execution"
                f": {codes}. Run `obify ae template security` and then `obify ae template trust --confirm-license`."
            )

    report = validate_mapping(package)
    if not report.ok or report.mapping is None:
        errors = "; ".join(report.errors)
        raise NexrenderBridgeError(
            "template mapping is not ready for Nexrender"
            + (f": {errors}" if errors else ". Run `obify ae template map validate`.")
        )

    job = build_nexrender_job(
        request,
        package=package,
        mapping=report.mapping,
        output_path=request.output_path,
    )
    job_path = job_path or _default_job_path(request)
    job_path.parent.mkdir(parents=True, exist_ok=True)
    job_path.write_text(json.dumps(job, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    return NexrenderJobExport(package=package, job_path=job_path, job=job)


def build_nexrender_job(
    request: RenderJobRequest,
    *,
    package: Package,
    mapping: Mapping,
    output_path: Path,
) -> dict[str, Any]:
    render_comp = mapping.render_comp or package.manifest.entry_comp
    assets = [
        *_package_script_assets(package),
        *_nexrender_assets(
            request=request,
            mapping=mapping,
        ),
    ]
    template = {
        "src": package.ae_project_path.resolve().as_uri(),
        "composition": render_comp,
    }
    frame_end = _frame_end_for_duration(request.job.duration_sec)
    if frame_end is not None:
        template["frameStart"] = 0
        template["frameEnd"] = frame_end
    if package.manifest.nexrender.output_module:
        template["outputModule"] = package.manifest.nexrender.output_module
    if package.manifest.nexrender.output_ext:
        template["outputExt"] = package.manifest.nexrender.output_ext
    return {
        "template": template,
        "assets": assets,
        "actions": {
            "postrender": [
                {
                    "module": "@nexrender/action-encode",
                    "preset": "mp4",
                    "output": output_path.resolve().as_posix(),
                }
            ]
        },
        "metadata": {
            "engine": "nexrender",
            "obify_version": 2,
            "job_id": request.job.job_id,
            "scene_id": request.job.scene_id,
            "duration_sec": request.job.duration_sec,
            "template_assignment_id": request.job.template_assignment_id,
            "template_id": package.id,
            "template_root": package.root.resolve().as_posix(),
            "routing_explanation": request.job.metadata.get("template_routing_explanation") or {},
            "template_timing_chunk_id": request.job.metadata.get("template_timing_chunk_id"),
            "template_timing": request.job.metadata.get("template_timing") or {},
        },
    }


def _frame_end_for_duration(duration_sec: float | None, *, frame_rate: float = 30.0) -> int | None:
    if duration_sec is None or duration_sec <= 0:
        return None
    return max(1, int(math.ceil(duration_sec * frame_rate)) - 1)


def execute_nexrender_job(
    request: RenderJobRequest,
    *,
    settings: Settings | None = None,
    runner: NexrenderRunner | None = None,
    require_template_trust: bool = False,
) -> RenderJobResult:
    runner = runner or nexrender_runner_for_context(
        settings=settings,
        project_root=request.context.project_root,
    )
    try:
        export = export_nexrender_job(
            request,
            settings=settings,
            require_template_trust=require_template_trust,
        )
    except NexrenderBridgeError as exc:
        failure_code = "template_trust_not_approved" if isinstance(exc, NexrenderTrustError) else "nexrender_job_not_ready"
        handoff_path = _write_failed_handoff(request, failure_code=failure_code, message=str(exc))
        return RenderJobResult(
            job_id=request.job.job_id,
            output_path=handoff_path,
            success=False,
            renderer="after_effects",
            message=str(exc),
        )

    if not runner.available():
        handoff_path = _write_nexrender_handoff(
            request,
            export=export,
            status="unavailable",
            failure_code="nexrender_cli_unavailable",
            message=(
                "Nexrender CLI is not available. Install @nexrender/cli or configure "
                "a local Nexrender runner before executing AE jobs."
            ),
        )
        return RenderJobResult(
            job_id=request.job.job_id,
            output_path=handoff_path,
            success=False,
            renderer="after_effects",
            message="nexrender cli is unavailable; job manifest was written",
        )

    completed = runner.run(export.job_path)
    if completed.returncode != 0:
        message = completed.stderr.strip() or completed.stdout.strip() or f"nexrender exited with {completed.returncode}"
        message = _diagnose_nexrender_failure(message)
        handoff_path = _write_nexrender_handoff(
            request,
            export=export,
            status="failed",
            failure_code="nexrender_execution_failed",
            message=message,
        )
        return RenderJobResult(
            job_id=request.job.job_id,
            output_path=handoff_path,
            success=False,
            renderer="after_effects",
            message=message,
        )

    if not request.output_path.exists():
        handoff_path = _write_nexrender_handoff(
            request,
            export=export,
            status="failed",
            failure_code="nexrender_output_missing",
            message=f"Nexrender completed but output was not written: {request.output_path}",
        )
        return RenderJobResult(
            job_id=request.job.job_id,
            output_path=handoff_path,
            success=False,
            renderer="after_effects",
            message="nexrender completed but output was not written",
        )

    trim_message = _trim_to_planned_duration(request.output_path, request.job.duration_sec, settings=settings)
    return RenderJobResult(
        job_id=request.job.job_id,
        output_path=request.output_path,
        success=True,
        renderer="after_effects",
        message="; ".join(item for item in ("nexrender render completed", trim_message) if item),
    )


def _nexrender_assets(
    *,
    request: RenderJobRequest,
    mapping: Mapping,
) -> list[dict[str, Any]]:
    fills = {
        str(fill.get("slot_id")): fill
        for fill in request.job.metadata.get("template_slots", ())
        if isinstance(fill, dict) and fill.get("slot_id")
    }
    assets: list[dict[str, Any]] = []
    for slot in mapping.slots:
        fill = fills.get(slot.slot_id)
        if fill is None:
            continue
        value = str(fill.get("value") or "").strip()
        if not value:
            continue
        assets.append(_asset_for_slot(request=request, slot=slot, value=value))
    return assets


def _package_script_assets(package: Package) -> list[dict[str, Any]]:
    relink_script = package.root / "scripts" / "obify-relink-footage.jsx"
    if not relink_script.exists():
        return []
    return [
        {
            "type": "script",
            "src": relink_script.resolve().as_uri(),
            "parameters": [
                {
                    "type": "string",
                    "key": "packageRoot",
                    "value": str(package.root.resolve()),
                }
            ],
        }
    ]


def _asset_for_slot(
    *,
    request: RenderJobRequest,
    slot: SlotMapping,
    value: str,
) -> dict[str, Any]:
    layer_name = _layer_name(slot)
    target = {"composition": slot.comp} if slot.comp else {}
    if slot.kind == "text":
        return {
            "type": "data",
            **target,
            "layerName": layer_name,
            "property": "Source Text",
            "value": value,
        }
    if slot.kind in {"image", "video", "audio"}:
        return {
            "type": slot.kind,
            **target,
            "layerName": layer_name,
            "src": request.context.resolve(value).resolve().as_uri(),
        }
    if slot.kind == "color":
        return {
            "type": "data",
            **target,
            "layerName": layer_name,
            "property": "Color",
            "value": value,
        }
    return {
        "type": "data",
        **target,
        "layerName": layer_name,
        "value": value,
    }


def _layer_name(slot: SlotMapping) -> str:
    if slot.layer:
        return slot.layer
    if slot.layer_path:
        return slot.layer_path.split("/")[-1]
    return slot.slot_id


def _template_id(request: RenderJobRequest) -> str:
    template_id = request.job.metadata.get("template_id")
    if isinstance(template_id, str) and template_id.strip():
        return template_id.strip()
    raise NexrenderBridgeError("render job is missing metadata.template_id")


def _default_job_path(request: RenderJobRequest) -> Path:
    return request.context.project_root / "cache" / "ae" / "nexrender" / f"{request.job.job_id}.json"


def _resolve_nexrender_command(project_root: Path) -> str:
    executable_names = ("nexrender-cli.cmd", "nexrender-cli")
    roots = (project_root, Path.cwd())
    for root in roots:
        for executable_name in executable_names:
            candidate = root / "node_modules" / ".bin" / executable_name
            if candidate.exists():
                return str(candidate)
    return "nexrender-cli"


def _diagnose_nexrender_failure(message: str) -> str:
    """Attach the actionable Adobe error when Nexrender exposes its work directory."""
    match = re.search(r"Couldn't find a result file:\s*([^\r\n]+)", message)
    if match is None:
        return message
    workpath = Path(match.group(1).strip()).parent
    logs = sorted(
        workpath.glob("*.aep Logs/AE *.txt"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    if not logs:
        return message
    log_path = logs[0]
    try:
        log_text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return message
    lowered = log_text.casefold()
    if "out of disk space" in lowered:
        diagnosis = "After Effects ran out of disk space while exporting. Free disk space or move its disk cache/work directory."
    elif "out of memory" in lowered or "unable to allocate" in lowered:
        diagnosis = "After Effects ran out of render memory. Close competing applications, reduce the render load, or increase available memory."
    else:
        diagnosis = "Adobe After Effects wrote a render log with additional diagnostics."
    return f"{message}\nAdobe diagnosis: {diagnosis}\nAdobe log: {log_path}"


def _trim_to_planned_duration(output_path: Path, duration_sec: float | None, *, settings: Settings | None) -> str | None:
    if duration_sec is None or duration_sec <= 0:
        return None
    current = _probe_duration(output_path, settings=settings)
    if current is None or current <= duration_sec + 0.25:
        return None
    ffmpeg = str(settings.ffmpeg.exe) if settings and settings.ffmpeg.exe else "ffmpeg"
    with tempfile.NamedTemporaryFile(prefix=output_path.stem + "-", suffix=output_path.suffix, delete=False) as handle:
        temp_path = Path(handle.name)
    command = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(output_path),
        "-t",
        f"{duration_sec:.3f}",
        "-c",
        "copy",
        str(temp_path),
    ]
    completed = subprocess.run(command, capture_output=True, text=True)
    if completed.returncode != 0 or not temp_path.exists() or temp_path.stat().st_size == 0:
        temp_path.unlink(missing_ok=True)
        return f"trim skipped: ffmpeg failed to trim AE output to {duration_sec:.3f}s"
    shutil.move(str(temp_path), str(output_path))
    return f"trimmed AE output from {current:.3f}s to {duration_sec:.3f}s"


def _probe_duration(path: Path, *, settings: Settings | None) -> float | None:
    ffprobe = "ffprobe"
    if settings and settings.ffmpeg.exe:
        ffmpeg_path = Path(settings.ffmpeg.exe)
        candidate = ffmpeg_path.with_name("ffprobe.exe" if ffmpeg_path.suffix.lower() == ".exe" else "ffprobe")
        if candidate.exists():
            ffprobe = str(candidate)
    command = [
        ffprobe,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=nw=1:nk=1",
        str(path),
    ]
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=30, check=False)
        if completed.returncode != 0:
            return None
        return float(completed.stdout.strip())
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _handoff_path(request: RenderJobRequest) -> Path:
    return request.output_path.with_suffix(request.output_path.suffix + ".handoff.json")


def _write_failed_handoff(
    request: RenderJobRequest,
    *,
    failure_code: str,
    message: str,
) -> Path:
    payload = {
        "renderer": "after_effects",
        "engine": "nexrender",
        "job_id": request.job.job_id,
        "scene_id": request.job.scene_id,
        "output_path": str(request.output_path),
        "template_assignment_id": request.job.template_assignment_id,
        "template_id": request.job.metadata.get("template_id"),
        "template_renderer": request.job.metadata.get("template_renderer"),
        "template_slots": request.job.metadata.get("template_slots", ()),
        "template_routing_explanation": request.job.metadata.get("template_routing_explanation") or {},
        "template_timing_chunk_id": request.job.metadata.get("template_timing_chunk_id"),
        "template_timing": request.job.metadata.get("template_timing") or {},
        "input_asset_ids": request.job.input_asset_ids,
        "status": "failed",
        "execution_supported": False,
        "failure_code": failure_code,
        "failure_message": message,
    }
    path = _handoff_path(request)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False), encoding="utf-8")
    return path


def _write_nexrender_handoff(
    request: RenderJobRequest,
    *,
    export: NexrenderJobExport,
    status: str,
    failure_code: str | None,
    message: str | None,
) -> Path:
    payload = {
        "renderer": "after_effects",
        "engine": "nexrender",
        "job_id": request.job.job_id,
        "scene_id": request.job.scene_id,
        "output_path": str(request.output_path),
        "template_assignment_id": request.job.template_assignment_id,
        "template_id": export.package.id,
        "template_renderer": request.job.metadata.get("template_renderer"),
        "template_slots": request.job.metadata.get("template_slots", ()),
        "template_routing_explanation": request.job.metadata.get("template_routing_explanation") or {},
        "template_timing_chunk_id": request.job.metadata.get("template_timing_chunk_id"),
        "template_timing": request.job.metadata.get("template_timing") or {},
        "input_asset_ids": request.job.input_asset_ids,
        "nexrender_job_path": str(export.job_path),
        "status": status,
        "execution_supported": failure_code is None,
        "failure_code": failure_code,
        "failure_message": message,
    }
    path = _handoff_path(request)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False), encoding="utf-8")
    return path
