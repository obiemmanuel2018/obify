from __future__ import annotations

import json
import subprocess
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path

from obify.domain import AssemblyPlan
from obify.generation.subtitles import SubtitleCue, build_subtitle_cues, write_subtitle_files
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.observability.activity import emit_file_written, emit_stage_activity
from obify.pipeline.contracts.state import PipelineState
from obify.storage import ArtifactRef


@dataclass(frozen=True)
class SubtitleStage:
    """Write subtitle sidecars and burn captions into the final assembly when possible."""

    ffmpeg_exe: str = "ffmpeg"
    burn_in: bool = True
    name: str = "subtitles"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.assembly is None:
            raise ValueError("PipelineState does not contain an AssemblyPlan.")

        context.ensure_structure()
        srt_path = context.project.dist_dir / "final.srt"
        ass_path = context.project.dist_dir / "final.ass"
        report_path = context.cache.review_artifact("subtitles")
        cues = build_subtitle_cues(
            voiceover_alignment=state.voiceover_alignment,
            timing=state.timing,
            script=state.script,
        )
        if not cues:
            emit_stage_activity(
                context,
                stage=self.name,
                action="skipping subtitles",
                subject="no subtitle cues",
                prefix="Subtitles",
            )
            _write_report(
                report_path,
                status="skipped",
                assembly=state.assembly,
                srt_path=srt_path,
                ass_path=ass_path,
                cues=cues,
                skip_reason="no_subtitle_cues",
                context=context,
            )
            emit_file_written(context, stage=self.name, kind="log", path=report_path)
            assembly = _assembly_with_subtitle_status(
                state.assembly,
                status="skipped",
                report_path=context.project.relative_path(report_path),
                cue_count=0,
            )
            return state.with_assembly(assembly).with_artifact(
                "subtitles",
                {
                    "status": "skipped",
                    "path": context.project.relative_path(report_path),
                    "reason": "no_subtitle_cues",
                },
            )

        emit_stage_activity(
            context,
            stage=self.name,
            action="writing subtitle sidecars",
            subject=f"{len(cues)} cue(s)",
            detail="final.srt and final.ass",
            prefix="Subtitles",
        )
        files = write_subtitle_files(
            cues,
            srt_path=srt_path,
            ass_path=ass_path,
            caption_settings=_caption_settings(context.settings),
        )
        source_path = context.project.resolve(state.assembly.output_path)
        captioned_path: Path | None = None
        burn_status = "skipped"
        burn_error: str | None = None
        burn_skip_reason: str | None = None
        if not self.burn_in:
            burn_skip_reason = "burn_in_disabled"
        elif not source_path.exists():
            burn_skip_reason = "missing_video_source"
        else:
            captioned_path = _captioned_output_path(source_path)
            emit_stage_activity(
                context,
                stage=self.name,
                action="burning subtitles",
                subject=context.project.relative_path(source_path),
                detail=context.project.relative_path(captioned_path),
                prefix="Subtitles",
            )
            result = _burn_in_subtitles(
                self.ffmpeg_exe,
                source_path=source_path,
                subtitle_path=files.ass_path,
                output_path=captioned_path,
            )
            if result.returncode != 0 or not captioned_path.exists():
                burn_status = "failed"
                burn_error = result.stderr.strip() or f"ffmpeg did not create output: {captioned_path}"
                captioned_path = None
            else:
                burn_status = "burned_in"

        status = "burned_in" if burn_status == "burned_in" else "written"
        emit_stage_activity(
            context,
            stage=self.name,
            action="prepared subtitles",
            subject=f"{files.cue_count} cue(s)",
            detail=f"burn_status={burn_status}",
            status=status,
            prefix="Subtitles",
        )
        _write_report(
            report_path,
            status=status,
            assembly=state.assembly,
            srt_path=srt_path,
            ass_path=ass_path,
            cues=cues,
            context=context,
            source_video_path=source_path,
            captioned_video_path=captioned_path,
            burn_status=burn_status,
            burn_error=burn_error,
            burn_skip_reason=burn_skip_reason,
        )
        emit_file_written(context, stage=self.name, kind="log", path=report_path)
        assembly = _assembly_with_subtitle_status(
            state.assembly,
            status=status,
            report_path=context.project.relative_path(report_path),
            cue_count=files.cue_count,
            srt_path=context.project.relative_path(files.srt_path),
            ass_path=context.project.relative_path(files.ass_path),
            captioned_path=context.project.relative_path(captioned_path) if captioned_path is not None else None,
            source=_primary_source(cues),
            burn_status=burn_status,
            burn_error=burn_error,
            burn_skip_reason=burn_skip_reason,
        )
        updated = (
            state.with_assembly(assembly)
            .with_artifact(
                "subtitles",
                {
                    "status": status,
                    "path": context.project.relative_path(report_path),
                    "srt_path": context.project.relative_path(files.srt_path),
                    "ass_path": context.project.relative_path(files.ass_path),
                    "cue_count": files.cue_count,
                    "source": _primary_source(cues),
                    "burn_status": burn_status,
                    **(
                        {"captioned_video_path": context.project.relative_path(captioned_path)}
                        if captioned_path is not None
                        else {}
                    ),
                },
            )
            .with_registered_artifact(
                ArtifactRef("subtitles-srt", files.srt_path, "subtitle", self.name, {"format": "srt"})
            )
            .with_registered_artifact(
                ArtifactRef("subtitles-ass", files.ass_path, "subtitle", self.name, {"format": "ass"})
            )
        )
        if captioned_path is not None:
            updated = updated.with_registered_artifact(
                ArtifactRef(
                    "assembly-final-captioned",
                    captioned_path,
                    "video",
                    self.name,
                    {
                        "source_path": context.project.relative_path(source_path),
                        "subtitle_path": context.project.relative_path(files.ass_path),
                    },
                )
            )
        return updated


def _assembly_with_subtitle_status(
    assembly: AssemblyPlan,
    *,
    status: str,
    report_path: str,
    cue_count: int,
    srt_path: str | None = None,
    ass_path: str | None = None,
    captioned_path: str | None = None,
    source: str | None = None,
    burn_status: str | None = None,
    burn_error: str | None = None,
    burn_skip_reason: str | None = None,
) -> AssemblyPlan:
    metadata = {
        **assembly.metadata,
        "subtitle_status": status,
        "subtitle_cue_count": cue_count,
        "subtitle_report_path": report_path,
    }
    if ass_path:
        metadata["subtitle_ass_path"] = ass_path
    if captioned_path:
        metadata["subtitle_captioned_path"] = captioned_path
    if source:
        metadata["subtitle_source"] = source
    if burn_status:
        metadata["subtitle_burn_status"] = burn_status
    if burn_error:
        metadata["subtitle_burn_error"] = burn_error
    if burn_skip_reason:
        metadata["subtitle_burn_skip_reason"] = burn_skip_reason
    return replace(
        assembly,
        output_path=captioned_path or assembly.output_path,
        subtitle_path=srt_path or assembly.subtitle_path,
        metadata=metadata,
    )


def _write_report(
    path: Path,
    *,
    status: str,
    assembly: AssemblyPlan,
    srt_path: Path,
    ass_path: Path,
    cues: tuple[SubtitleCue, ...],
    context: PipelineContext,
    skip_reason: str | None = None,
    source_video_path: Path | None = None,
    captioned_video_path: Path | None = None,
    burn_status: str | None = None,
    burn_error: str | None = None,
    burn_skip_reason: str | None = None,
) -> None:
    payload = {
        "kind": "obify.v2.subtitles",
        "status": status,
        "source": _primary_source(cues),
        "source_counts": dict(Counter(cue.source for cue in cues)),
        "cue_count": len(cues),
        "assembly_output_path": assembly.output_path,
        "srt_path": context.project.relative_path(srt_path),
        "ass_path": context.project.relative_path(ass_path),
        "cues": [_cue_payload(cue) for cue in cues],
    }
    if source_video_path is not None:
        payload["source_video_path"] = context.project.relative_path(source_video_path)
    if captioned_video_path is not None:
        payload["captioned_video_path"] = context.project.relative_path(captioned_video_path)
    if burn_status:
        payload["burn_status"] = burn_status
    if burn_error:
        payload["burn_error"] = burn_error
    if burn_skip_reason:
        payload["burn_skip_reason"] = burn_skip_reason
    if skip_reason:
        payload["skip_reason"] = skip_reason
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _cue_payload(cue: SubtitleCue) -> dict[str, object]:
    return {
        "cue_id": cue.cue_id,
        "start_sec": cue.start_sec,
        "end_sec": cue.end_sec,
        "duration_sec": cue.duration_sec,
        "text": cue.text,
        "source": cue.source,
        "scene_id": cue.scene_id,
        "script_segment_id": cue.script_segment_id,
    }


def _primary_source(cues: tuple[SubtitleCue, ...]) -> str | None:
    if not cues:
        return None
    return Counter(cue.source for cue in cues).most_common(1)[0][0]


def _caption_settings(settings: dict) -> dict:
    captions = settings.get("captions")
    return captions if isinstance(captions, dict) else {}


def _captioned_output_path(source_path: Path) -> Path:
    if source_path.stem.endswith(".captioned"):
        return source_path
    return source_path.with_name(f"{source_path.stem}.captioned{source_path.suffix}")


def _burn_in_subtitles(
    ffmpeg_exe: str,
    *,
    source_path: Path,
    subtitle_path: Path,
    output_path: Path,
) -> subprocess.CompletedProcess[str]:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    return subprocess.run(
        _burn_in_command(
            ffmpeg_exe,
            source_path=source_path,
            subtitle_path=subtitle_path,
            output_path=output_path,
        ),
        capture_output=True,
        text=True,
    )


def _burn_in_command(
    ffmpeg_exe: str,
    *,
    source_path: Path,
    subtitle_path: Path,
    output_path: Path,
) -> list[str]:
    return [
        ffmpeg_exe,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(source_path),
        "-vf",
        f"subtitles='{_ffmpeg_filter_path(subtitle_path)}'",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "copy",
        "-movflags",
        "+faststart",
        str(output_path),
    ]


def _ffmpeg_filter_path(path: Path) -> str:
    value = path.resolve().as_posix()
    return value.replace("\\", "/").replace(":", r"\:").replace("'", r"\'")
