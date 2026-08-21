from __future__ import annotations

import subprocess
from dataclasses import replace
from pathlib import Path

from obify.domain import (
    ScriptPlan,
    VoiceoverAlignment,
    VoiceoverAlignmentSegment,
    VoiceoverChunk,
    VoiceoverPlan,
    VoiceoverProcessingPolicy,
)
from obify.generation.voiceover_alignment import alignment_from_provider_metadata
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.observability.activity import emit_stage_activity

from .alignment import offset_alignment_segments, write_alignment_sidecar_from_alignment
from .cache import (
    cached_chunk_voiceover,
    chunk_fingerprint,
    migrate_legacy_raw_source,
    raw_output_path,
    write_chunk_cache_sidecar,
    write_master_chunk_manifest,
)
from .processing import processed_voiceover, probe_duration_with_exe
from .providers import VoiceoverProvider, has_alignment, requires_alignment
from .text import is_text_voiceover


def should_execute_chunks(state: PipelineState) -> bool:
    chunks = state.voiceover_chunks
    return chunks is not None and chunks.mode == "chunked" and bool(chunks.chunks)


def chunked_voiceover(
    *,
    context: PipelineContext,
    state: PipelineState,
    script: ScriptPlan,
    output_path: Path,
    provider: VoiceoverProvider,
    suffix: str,
    policy: VoiceoverProcessingPolicy,
) -> tuple[VoiceoverPlan, VoiceoverAlignment | None]:
    chunk_plan = state.voiceover_chunks
    if chunk_plan is None:
        raise ValueError("chunked voiceover execution requires a VoiceoverChunkPlan.")
    chunk_outputs: list[dict] = []
    shifted_segments: list[VoiceoverAlignmentSegment] = []
    offset_sec = 0.0
    script_segments = {segment.segment_id: segment for segment in script.segments}
    chunks = tuple(chunk_plan.chunks)
    for index, chunk in enumerate(chunks):
        chunk_script = script_for_chunk(script, chunk, script_segments=script_segments)
        chunk_output = context.cache.asset_artifact("voiceover", f"chunks/{chunk.chunk_id}{suffix}")
        raw_chunk_output = context.cache.asset_artifact(
            "voiceover", f"chunks/raw/{chunk.chunk_id}{suffix}"
        )
        migrate_legacy_raw_source(chunk_output, raw_chunk_output)
        fingerprint = chunk_fingerprint(chunk, chunk_script, provider=provider, suffix=suffix)
        cached_chunk = cached_chunk_voiceover(
            chunk_script,
            raw_chunk_output,
            provider=provider,
            fingerprint=fingerprint,
        )
        target_detail = (
            f"target {chunk.target_duration_sec:.1f}s"
            if chunk.target_duration_sec is not None
            else None
        )
        emit_stage_activity(
            context,
            stage="voiceover",
            action="reusing voice chunk" if cached_chunk is not None else "generating voice chunk",
            subject=chunk.chunk_id,
            progress=f"{index + 1}/{len(chunks)}",
            detail=target_detail,
            prefix="Voiceover",
        )
        raw_chunk_voiceover = voiceover_with_required_alignment(
            script=chunk_script,
            output_path=raw_chunk_output,
            provider=provider,
            cached_voiceover=cached_chunk,
        )
        raw_chunk_alignment = alignment_from_provider_metadata(chunk_script, raw_chunk_voiceover)
        chunk_voiceover, chunk_alignment = processed_voiceover(
            context=context,
            raw_voiceover=raw_chunk_voiceover,
            raw_alignment=raw_chunk_alignment,
            output_path=chunk_output,
            policy=policy,
            ffmpeg_exe=str(getattr(provider, "ffmpeg_exe", "ffmpeg")),
            ffprobe_exe=str(getattr(provider, "ffprobe_exe", "ffprobe")),
        )
        write_chunk_cache_sidecar(
            raw_chunk_output,
            chunk=chunk,
            script=chunk_script,
            voiceover=raw_chunk_voiceover,
            fingerprint=fingerprint,
            provider=provider,
        )
        write_chunk_cache_sidecar(
            chunk_output,
            chunk=chunk,
            script=chunk_script,
            voiceover=chunk_voiceover,
            fingerprint=fingerprint,
            provider=provider,
        )
        if requires_alignment(provider) and chunk_alignment is None:
            raise ValueError(f"Voiceover chunk {chunk.chunk_id} is missing required alignment.")
        if chunk_alignment is not None:
            shifted_segments.extend(
                offset_alignment_segments(
                    chunk_alignment, offset_sec=offset_sec, chunk_id=chunk.chunk_id
                )
            )
        chunk_outputs.append(
            {
                "chunk_id": chunk.chunk_id,
                "asset_id": f"voiceover-{chunk.chunk_id}",
                "path": context.project.relative_path(Path(chunk_voiceover.path)),
                "raw_path": context.project.relative_path(raw_chunk_output),
                "duration_sec": chunk_voiceover.duration_sec,
                "raw_duration_sec": raw_chunk_voiceover.duration_sec,
                "offset_sec": round(offset_sec, 3),
                "pause_after_sec": chunk.pause_after_sec if index < len(chunks) - 1 else 0.0,
                "script_segment_ids": chunk.script_segment_ids,
                "scene_ids": chunk.scene_ids,
                "cached": raw_chunk_voiceover.metadata.get("cached") is True,
                "fingerprint": fingerprint,
                "alignment_source": (
                    chunk_alignment.source if chunk_alignment is not None else None
                ),
                "speed_multiplier": policy.speed_multiplier,
            }
        )
        offset_sec += chunk_voiceover.duration_sec
        if index < len(chunks) - 1:
            offset_sec += max(0.0, float(chunk.pause_after_sec))

    raw_master_path = raw_output_path(output_path)
    raw_chunk_paths = [context.project.resolve(str(item["raw_path"])) for item in chunk_outputs]
    processed_chunk_paths = [context.project.resolve(str(item["path"])) for item in chunk_outputs]
    if is_text_voiceover(output_path):
        stitch_text_chunks(raw_master_path, raw_chunk_paths, chunks)
        stitch_text_chunks(output_path, processed_chunk_paths, chunks)
        raw_duration_sec = round(
            sum(float(item["raw_duration_sec"]) for item in chunk_outputs)
            + sum(max(0.0, float(chunk.pause_after_sec)) for chunk in chunks[:-1]),
            3,
        )
        duration_sec = round(offset_sec, 3)
    else:
        raw_duration_sec = stitch_audio_chunks(
            raw_master_path,
            raw_chunk_paths,
            chunks=chunks,
            ffmpeg_exe=str(getattr(provider, "ffmpeg_exe", "ffmpeg")),
            ffprobe_exe=str(getattr(provider, "ffprobe_exe", "ffprobe")),
        )
        duration_sec = stitch_audio_chunks(
            output_path,
            processed_chunk_paths,
            chunks=chunks,
            ffmpeg_exe=str(getattr(provider, "ffmpeg_exe", "ffmpeg")),
            ffprobe_exe=str(getattr(provider, "ffprobe_exe", "ffprobe")),
        )

    provider_name = getattr(provider, "name", "unknown")
    voice_id = str(getattr(provider, "voice_id", "chunked"))
    metadata = {
        "placeholder": all(
            is_text_voiceover(context.project.resolve(str(item["path"])))
            for item in chunk_outputs
        ),
        "chunked": True,
        "speed_multiplier": policy.speed_multiplier,
        "raw_duration_sec": raw_duration_sec,
        "processed_duration_sec": duration_sec,
        "raw_source_path": context.project.relative_path(raw_master_path),
        "chunk_count": len(chunk_outputs),
        "chunks": tuple(chunk_outputs),
        "chunk_cache": {
            "reused": sum(1 for item in chunk_outputs if item["cached"]),
            "generated": sum(1 for item in chunk_outputs if not item["cached"]),
        },
        "duration_source": "chunk_sum" if is_text_voiceover(output_path) else "ffprobe",
        "alignment_source": "chunked_voiceover_alignment" if shifted_segments else None,
        "voiceover_chunk_plan": {
            "mode": chunk_plan.mode,
            "performance_style": chunk_plan.performance_style,
            "provider_hint": chunk_plan.provider_hint,
        },
    }
    voiceover = VoiceoverPlan(
        asset_id="voiceover-main",
        path=output_path.as_posix(),
        duration_sec=duration_sec,
        provider=provider_name,
        voice_id=voice_id,
        metadata=metadata,
    )
    alignment = None
    if shifted_segments:
        alignment = VoiceoverAlignment(
            voiceover_asset_id=voiceover.asset_id,
            duration_sec=duration_sec,
            segments=tuple(shifted_segments),
            source="chunked_voiceover_alignment",
            metadata={
                "speed_multiplier": policy.speed_multiplier,
                "chunk_count": len(chunk_outputs),
                "chunk_paths": tuple(item["path"] for item in chunk_outputs),
                "stitched": True,
            },
        )
        write_alignment_sidecar_from_alignment(output_path, alignment)
    write_master_chunk_manifest(output_path, chunk_outputs=chunk_outputs, voiceover=voiceover)
    return voiceover, alignment


def script_for_chunk(
    script: ScriptPlan,
    chunk: VoiceoverChunk,
    *,
    script_segments: dict[str, object],
) -> ScriptPlan:
    segments = tuple(
        script_segments[segment_id]
        for segment_id in chunk.script_segment_ids
        if segment_id in script_segments
    )
    if not segments:
        raise ValueError(f"Voiceover chunk {chunk.chunk_id} does not reference any script segments.")
    return replace(
        script,
        segments=segments,
        metadata={
            **script.metadata,
            "voiceover_chunk_id": chunk.chunk_id,
            "voiceover_chunk_scene_ids": chunk.scene_ids,
            "voiceover_chunk_target_duration_sec": chunk.target_duration_sec,
            "voiceover_chunk_tts_text": chunk.tts_text,
        },
    )


def stitch_text_chunks(
    output_path: Path, chunk_paths: list[Path], chunks: tuple[VoiceoverChunk, ...]
) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    parts: list[str] = []
    for index, path in enumerate(chunk_paths):
        parts.append(path.read_text(encoding="utf-8").strip())
        if index < len(chunks) - 1 and chunks[index].pause_after_sec > 0:
            parts.append(f"[pause {chunks[index].pause_after_sec:.2f}s]")
    output_path.write_text("\n\n".join(part for part in parts if part) + "\n", encoding="utf-8")


def stitch_audio_chunks(
    output_path: Path,
    chunk_paths: list[Path],
    *,
    chunks: tuple[VoiceoverChunk, ...],
    ffmpeg_exe: str,
    ffprobe_exe: str,
) -> float:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = output_path.with_name(
        f".{output_path.stem}.stitch.tmp{output_path.suffix}"
    )
    temporary_path.unlink(missing_ok=True)
    args = [ffmpeg_exe, "-hide_banner", "-loglevel", "error", "-y"]
    filters: list[str] = []
    labels: list[str] = []
    input_index = 0
    for index, path in enumerate(chunk_paths):
        args.extend(["-i", str(path)])
        filters.append(f"[{input_index}:a]aresample=48000[a{input_index}]")
        labels.append(f"[a{input_index}]")
        input_index += 1
        pause = max(0.0, float(chunks[index].pause_after_sec)) if index < len(chunks) - 1 else 0.0
        if pause > 0:
            args.extend(
                [
                    "-f",
                    "lavfi",
                    "-t",
                    f"{pause:.6f}",
                    "-i",
                    "anullsrc=channel_layout=stereo:sample_rate=48000",
                ]
            )
            filters.append(f"[{input_index}:a]aresample=48000[a{input_index}]")
            labels.append(f"[a{input_index}]")
            input_index += 1
    filters.append(f"{''.join(labels)}concat=n={len(labels)}:v=0:a=1[out]")
    command = [
        *args,
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[out]",
        "-c:a",
        "libmp3lame" if output_path.suffix.lower() == ".mp3" else "aac",
        "-b:a",
        "192k",
        str(temporary_path),
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0 or not temporary_path.exists():
            raise ValueError(result.stderr.strip() or "ffmpeg voiceover chunk stitching failed")
        duration = probe_duration_with_exe(temporary_path, ffprobe_exe)
        if duration is None:
            raise ValueError(f"could not measure stitched voiceover duration with {ffprobe_exe}")
        temporary_path.replace(output_path)
        return duration
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise


def voiceover_with_required_alignment(
    *,
    script: ScriptPlan,
    output_path: Path,
    provider: VoiceoverProvider,
    cached_voiceover: VoiceoverPlan | None,
) -> VoiceoverPlan:
    from .alignment import write_provider_alignment_sidecar

    if cached_voiceover is None:
        voiceover = provider.synthesize(script, output_path)
        write_provider_alignment_sidecar(output_path, voiceover.metadata)
        return voiceover
    if not requires_alignment(provider) or has_alignment(cached_voiceover):
        return cached_voiceover
    recover = getattr(provider, "align_existing", None)
    if not callable(recover):
        raise ValueError(
            "Cached voiceover is missing required alignment and the configured provider cannot recover it."
        )
    voiceover = recover(script, output_path)
    write_provider_alignment_sidecar(output_path, voiceover.metadata)
    return voiceover
