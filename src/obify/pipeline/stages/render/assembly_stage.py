from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

from obify.domain import AssemblyPlan, RenderJob
from obify.pipeline.context import PipelineContext
from obify.pipeline.stage_activity import emit_file_written, emit_stage_activity
from obify.pipeline.state import PipelineState
from obify.storage import ArtifactRef


@dataclass(frozen=True)
class AssemblyStage:
    """Create the final assembly plan from scene render outputs."""

    require_rendered: bool = False
    ffmpeg_exe: str = "ffmpeg"
    name: str = "assembly"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.render is None:
            raise ValueError("PipelineState does not contain a RenderPlan.")

        jobs = _eligible_jobs(context, state.render.jobs, require_rendered=self.require_rendered)
        if state.assembly is not None and _assembly_output_is_current(context, state.assembly, jobs):
            emit_stage_activity(
                context,
                stage=self.name,
                action="reusing current assembly",
                subject=f"{len(jobs)} segment(s)",
                detail=context.project.relative_path(context.project.final_output_path),
                prefix="Assembly",
            )
            return state
        voiceover = state.timing.voiceover if state.timing is not None else None
        assembly_manifest = context.project.dist_dir / "final.obify.json"
        emit_stage_activity(
            context,
            stage=self.name,
            action="checking render segments",
            subject=f"{len(jobs)} segment(s)",
            detail=f"require_rendered={self.require_rendered}",
            prefix="Assembly",
        )
        final_status, final_error = _assemble_final_output(
            context,
            jobs=jobs,
            output_path=context.project.final_output_path,
            ffmpeg_exe=self.ffmpeg_exe,
        )
        _write_assembly_manifest(
            assembly_manifest,
            jobs=jobs,
            output_path=context.project.relative_path(context.project.final_output_path),
            audio_path=voiceover.path if voiceover is not None else None,
            require_rendered=self.require_rendered,
            final_output_status=final_status,
            final_output_error=final_error,
        )
        emit_stage_activity(
            context,
            stage=self.name,
            action="wrote assembly manifest",
            subject=context.project.relative_path(assembly_manifest),
            detail=f"final_output_status={final_status}",
            prefix="Assembly",
        )
        emit_file_written(context, stage=self.name, kind="handoff", path=assembly_manifest)
        metadata = {
            "stage": self.name,
            "segment_count": len(jobs),
            "require_rendered": self.require_rendered,
            "source_job_ids": tuple(job.job_id for job in jobs),
            "assembly_manifest_path": context.project.relative_path(assembly_manifest),
            "final_output_status": final_status,
        }
        if final_error:
            metadata["final_output_error"] = final_error
        plan = AssemblyPlan(
            segment_paths=tuple(job.output_path for job in jobs),
            output_path=context.project.relative_path(context.project.final_output_path),
            audio_path=voiceover.path if voiceover is not None else None,
            metadata=metadata,
        )
        updated = state.with_assembly(plan).with_registered_artifact(
            ArtifactRef(
                artifact_id="assembly-final-manifest",
                path=assembly_manifest,
                kind="assembly",
                stage=self.name,
                metadata={
                    "segment_count": len(jobs),
                    "require_rendered": self.require_rendered,
                    "final_output_path": context.project.relative_path(context.project.final_output_path),
                },
            )
        )
        if final_status == "assembled":
            emit_file_written(context, stage=self.name, kind="output", path=context.project.final_output_path)
            updated = updated.with_registered_artifact(
                ArtifactRef(
                    artifact_id="assembly-final-video",
                    path=context.project.final_output_path,
                    kind="video",
                    stage=self.name,
                    metadata={
                        "segment_count": len(jobs),
                        "assembly_manifest_path": context.project.relative_path(assembly_manifest),
                    },
                )
            )
        return updated


def _assembly_output_is_current(
    context: PipelineContext,
    assembly: AssemblyPlan,
    jobs: tuple[RenderJob, ...],
) -> bool:
    if not assembly.segment_paths:
        return False
    expected_segments = tuple(job.output_path for job in jobs)
    if assembly.segment_paths != expected_segments:
        return False
    output_path = context.project.resolve(assembly.output_path)
    if not output_path.exists():
        return False
    segment_paths = [context.project.resolve(path) for path in assembly.segment_paths]
    if not segment_paths or any(not path.exists() for path in segment_paths):
        return False
    output_mtime = output_path.stat().st_mtime
    return all(output_mtime >= path.stat().st_mtime for path in segment_paths)


def _eligible_jobs(context: PipelineContext, jobs: tuple[RenderJob, ...], *, require_rendered: bool) -> tuple[RenderJob, ...]:
    if require_rendered:
        return tuple(job for job in jobs if job.status == "rendered" or context.project.resolve(job.output_path).exists())
    return tuple(job for job in jobs if job.status in {"ready", "rendered"})


def _write_assembly_manifest(
    path: Path,
    *,
    jobs: tuple[RenderJob, ...],
    output_path: str,
    audio_path: str | None,
    require_rendered: bool,
    final_output_status: str,
    final_output_error: str | None,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "kind": "obify.v2.final_assembly",
        "version": 1,
        "final_output_path": output_path,
        "final_output_status": final_output_status,
        "audio_path": audio_path,
        "require_rendered": require_rendered,
        "segments": [
            {
                "job_id": job.job_id,
                "scene_id": job.scene_id,
                "renderer": job.renderer,
                "status": job.status,
                "path": job.output_path,
                "duration_sec": job.duration_sec,
                "requested_renderer": job.metadata.get("requested_renderer"),
                "fallback_renderer": job.metadata.get("fallback_renderer"),
            }
            for job in jobs
        ],
    }
    if final_output_error:
        payload["final_output_error"] = final_output_error
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _assemble_final_output(
    context: PipelineContext,
    *,
    jobs: tuple[RenderJob, ...],
    output_path: Path,
    ffmpeg_exe: str,
) -> tuple[str, str | None]:
    segment_paths = [context.project.resolve(job.output_path) for job in jobs]
    if not segment_paths:
        return "planned", "no rendered segment paths available"
    missing = [context.project.relative_path(path) for path in segment_paths if not path.exists()]
    if missing:
        return "planned", f"missing segment file(s): {', '.join(missing)}"
    non_mp4 = [context.project.relative_path(path) for path in segment_paths if path.suffix.lower() != ".mp4"]
    if non_mp4:
        return "planned", f"non-mp4 segment file(s): {', '.join(non_mp4)}"

    if len(segment_paths) > 1 and not _segments_stream_copy_compatible(segment_paths, ffmpeg_exe=ffmpeg_exe):
        normalized = _assemble_normalized_video_output(
            segment_paths=segment_paths,
            output_path=output_path,
            ffmpeg_exe=ffmpeg_exe,
        )
        if normalized.returncode != 0 or not output_path.exists():
            detail = normalized.stderr.strip() or f"ffmpeg exited with {normalized.returncode}"
            return "planned", f"final assembly normalization failed: {detail}"
        return "assembled", None

    concat_path = output_path.with_suffix(".concat.txt")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    concat_path.write_text(
        "".join(f"file '{_escape_concat_path(path)}'\n" for path in segment_paths),
        encoding="utf-8",
    )
    result = subprocess.run(
        [
            ffmpeg_exe,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_path),
            "-map",
            "0:v:0",
            "-an",
            "-c",
            "copy",
            str(output_path),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        output_path.unlink(missing_ok=True)
        normalized = _assemble_normalized_video_output(
            segment_paths=segment_paths,
            output_path=output_path,
            ffmpeg_exe=ffmpeg_exe,
        )
        if normalized.returncode != 0:
            detail = normalized.stderr.strip() or result.stderr.strip() or f"ffmpeg exited with {normalized.returncode}"
            return "planned", f"final assembly failed: {detail}"
    if not output_path.exists():
        return "planned", f"final assembly did not create output: {context.project.relative_path(output_path)}"
    return "assembled", None


def _segments_stream_copy_compatible(segment_paths: list[Path], *, ffmpeg_exe: str) -> bool:
    signatures = [_stream_signature(path, ffmpeg_exe=ffmpeg_exe) for path in segment_paths]
    if any(signature is None for signature in signatures):
        return True
    return len({signature for signature in signatures}) == 1


def _stream_signature(path: Path, *, ffmpeg_exe: str) -> tuple[tuple[str, str, str, str], ...] | None:
    payload = _probe_media(path, ffmpeg_exe=ffmpeg_exe)
    if payload is None:
        return None
    streams = payload.get("streams")
    if not isinstance(streams, list):
        return None
    return tuple(
        (
            str(stream.get("codec_type") or ""),
            str(stream.get("codec_name") or ""),
            str(stream.get("width") or ""),
            str(stream.get("height") or "") + "@" + str(stream.get("r_frame_rate") or ""),
        )
        for stream in streams
        if isinstance(stream, dict) and stream.get("codec_type") == "video"
    )


def _probe_media(path: Path, *, ffmpeg_exe: str) -> dict | None:
    ffprobe_exe = _ffprobe_exe(ffmpeg_exe)
    result = subprocess.run(
        [
            ffprobe_exe,
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,codec_name,width,height,r_frame_rate:format=duration",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return None
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return None


def _ffprobe_exe(ffmpeg_exe: str) -> str:
    path = Path(ffmpeg_exe)
    if path.name.casefold() in {"ffmpeg", "ffmpeg.exe"} and str(path.parent) == ".":
        return "ffprobe"
    return str(path.with_name("ffprobe.exe" if path.suffix.casefold() == ".exe" else "ffprobe"))


def _assemble_normalized_video_output(
    *,
    segment_paths: list[Path],
    output_path: Path,
    ffmpeg_exe: str,
) -> subprocess.CompletedProcess[str]:
    """Fallback for mixed renderer segments that cannot be stream-copied together."""
    target_width, target_height = _first_video_dimensions(segment_paths, ffmpeg_exe=ffmpeg_exe) or (1920, 1080)
    target_fps = 25
    inputs: list[str] = []
    filters: list[str] = []
    concat_inputs: list[str] = []
    for index, path in enumerate(segment_paths):
        inputs.extend(["-i", str(path)])
        filters.append(
            f"[{index}:v]scale={target_width}:{target_height}:force_original_aspect_ratio=increase,"
            f"crop={target_width}:{target_height},setsar=1,"
            f"fps={target_fps},format=yuv420p[v{index}]"
        )
        concat_inputs.append(f"[v{index}]")
    filters.append(f"{''.join(concat_inputs)}concat=n={len(segment_paths)}:v=1:a=0[vout]")
    return subprocess.run(
        [
            ffmpeg_exe,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            *inputs,
            "-filter_complex",
            ";".join(filters),
            "-map",
            "[vout]",
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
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


def _probe_duration_sec(media: dict) -> float:
    format_data = media.get("format")
    if not isinstance(format_data, dict):
        return 0.1
    try:
        return max(0.1, float(format_data.get("duration") or 0.1))
    except (TypeError, ValueError):
        return 0.1


def _first_video_dimensions(segment_paths: list[Path], *, ffmpeg_exe: str) -> tuple[int, int] | None:
    for path in segment_paths:
        media = _probe_media(path, ffmpeg_exe=ffmpeg_exe)
        dimensions = _video_dimensions(media or {})
        if dimensions is not None:
            return dimensions
    return None


def _video_dimensions(media: dict) -> tuple[int, int] | None:
    streams = media.get("streams")
    if not isinstance(streams, list):
        return None
    for stream in streams:
        if not isinstance(stream, dict) or stream.get("codec_type") != "video":
            continue
        width = _positive_int(stream.get("width"))
        height = _positive_int(stream.get("height"))
        if width is not None and height is not None:
            return width, height
    return None


def _positive_int(value: object) -> int | None:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None

def _escape_concat_path(path: Path) -> str:
    return path.resolve().as_posix().replace("'", "'\\''")
