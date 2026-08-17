from __future__ import annotations

import json
import hashlib
import subprocess
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Protocol

from obify.domain import (
    ScriptPlan,
    VoiceoverAlignment,
    VoiceoverAlignmentSegment,
    VoiceoverChunk,
    VoiceoverPlan,
)
from obify.domain.timing import TimingPlan
from obify.generation.voiceover_alignment import alignment_from_provider_metadata
from obify.pipeline.stage_activity import emit_stage_activity
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState
from obify.storage import ArtifactRef


class VoiceoverProvider(Protocol):
    """Provider boundary for generating narration audio."""

    name: str

    def synthesize(self, script: ScriptPlan, output_path: Path) -> VoiceoverPlan:
        """Generate voiceover media and return its plan."""


@dataclass(frozen=True)
class FakeVoiceoverProvider:
    """Deterministic provider used until real TTS is configured."""

    name: str = "fake"
    voice_id: str = "placeholder"

    def output_suffix(self) -> str:
        return ".fake.txt"

    def synthesize(self, script: ScriptPlan, output_path: Path) -> VoiceoverPlan:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        transcript = _voiceover_text(script)
        output_path.write_text(transcript + "\n", encoding="utf-8")
        duration_sec = _estimate_script_duration(script)
        return VoiceoverPlan(
            asset_id="voiceover-main",
            path=output_path.as_posix(),
            duration_sec=duration_sec,
            provider=self.name,
            voice_id=self.voice_id,
            metadata={
                "placeholder": True,
                "segment_count": len(script.segments),
                "format": "text-placeholder",
            },
        )


@dataclass(frozen=True)
class VoiceoverStage:
    """Generate or register narration voiceover for the episode."""

    provider: VoiceoverProvider = FakeVoiceoverProvider()
    name: str = "voiceover"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if (
            state.timing is not None
            and state.timing.voiceover is not None
            and _voiceover_media_exists(context, state.timing.voiceover)
        ):
            emit_stage_activity(
                context,
                stage=self.name,
                action="reusing existing voiceover",
                subject=state.timing.voiceover.asset_id,
                detail=f"duration {state.timing.voiceover.duration_sec:.1f}s",
                prefix="Voiceover",
            )
            return state

        context.ensure_structure()
        script = state.require_script()
        suffix = _output_suffix(self.provider)
        output_path = context.cache.asset_artifact("voiceover", f"voiceover{suffix}")
        if _should_execute_chunks(state):
            chunk_count = len(state.voiceover_chunks.chunks) if state.voiceover_chunks is not None else 0
            emit_stage_activity(
                context,
                stage=self.name,
                action="preparing chunked narration",
                subject=f"{chunk_count} chunk(s)",
                detail=f"provider={getattr(self.provider, 'name', 'unknown')}",
                prefix="Voiceover",
            )
            voiceover, alignment = _chunked_voiceover(
                context=context,
                state=state,
                script=script,
                output_path=output_path,
                provider=self.provider,
                suffix=suffix,
            )
        else:
            cached_voiceover = _cached_voiceover(script, output_path, provider=self.provider)
            emit_stage_activity(
                context,
                stage=self.name,
                action="reusing cached narration" if cached_voiceover is not None else "generating narration",
                subject=context.project.relative_path(output_path),
                detail=f"provider={getattr(self.provider, 'name', 'unknown')}",
                prefix="Voiceover",
            )
            voiceover = _voiceover_with_required_alignment(
                script=script,
                output_path=output_path,
                provider=self.provider,
                cached_voiceover=cached_voiceover,
            )
            alignment = None
        relative_voiceover = _relative_voiceover(context, voiceover)
        if alignment is None:
            alignment = alignment_from_provider_metadata(script, relative_voiceover)
        if _requires_alignment(self.provider) and alignment is None:
            raise ValueError(
                "Voiceover alignment is required for this provider, but no usable ElevenLabs word timing was available."
            )
        emit_stage_activity(
            context,
            stage=self.name,
            action="prepared narration timing",
            subject=context.project.relative_path(Path(relative_voiceover.path)),
            detail=f"duration {relative_voiceover.duration_sec:.1f}s alignment={alignment.source if alignment is not None else 'none'}",
            prefix="Voiceover",
        )
        timing = TimingPlan(
            duration_sec=relative_voiceover.duration_sec,
            source="voiceover",
            voiceover=relative_voiceover,
            metadata={
                "stage": self.name,
                "provider": relative_voiceover.provider or "unknown",
                "alignment_source": alignment.source if alignment is not None else None,
                "alignment_required": _requires_alignment(self.provider),
                "voiceover_mode": "chunked" if relative_voiceover.metadata.get("chunked") else "single",
            },
        )
        artifact = ArtifactRef(
            artifact_id=relative_voiceover.asset_id,
            path=output_path,
            kind="voiceover",
            stage=self.name,
            metadata={
                "duration_sec": relative_voiceover.duration_sec,
                "provider": relative_voiceover.provider,
                "placeholder": relative_voiceover.metadata.get("placeholder", False),
                "alignment_source": alignment.source if alignment is not None else None,
            },
        )
        updated = state.with_timing(timing).with_registered_artifact(artifact)
        if alignment is not None:
            updated = updated.with_voiceover_alignment(alignment)
        return updated


def _voiceover_media_exists(context: PipelineContext, voiceover: VoiceoverPlan) -> bool:
    if not context.project.resolve(voiceover.path).exists():
        return False
    chunks = voiceover.metadata.get("chunks") if isinstance(voiceover.metadata, dict) else None
    if isinstance(chunks, (list, tuple)):
        for chunk in chunks:
            path = chunk.get("path") if isinstance(chunk, dict) else None
            if isinstance(path, str) and path.strip() and not context.project.resolve(path).exists():
                return False
    return True


def _should_execute_chunks(state: PipelineState) -> bool:
    chunks = state.voiceover_chunks
    return chunks is not None and chunks.mode == "chunked" and bool(chunks.chunks)


def _chunked_voiceover(
    *,
    context: PipelineContext,
    state: PipelineState,
    script: ScriptPlan,
    output_path: Path,
    provider: VoiceoverProvider,
    suffix: str,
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
        chunk_script = _script_for_chunk(script, chunk, script_segments=script_segments)
        chunk_output = context.cache.asset_artifact("voiceover", f"chunks/{chunk.chunk_id}{suffix}")
        fingerprint = _chunk_fingerprint(chunk, chunk_script, provider=provider, suffix=suffix)
        cached_chunk = _cached_chunk_voiceover(
            chunk_script,
            chunk_output,
            provider=provider,
            fingerprint=fingerprint,
        )
        target_detail = f"target {chunk.target_duration_sec:.1f}s" if chunk.target_duration_sec is not None else None
        emit_stage_activity(
            context,
            stage="voiceover",
            action="reusing voice chunk" if cached_chunk is not None else "generating voice chunk",
            subject=chunk.chunk_id,
            progress=f"{index + 1}/{len(chunks)}",
            detail=target_detail,
            prefix="Voiceover",
        )
        chunk_voiceover = _voiceover_with_required_alignment(
            script=chunk_script,
            output_path=chunk_output,
            provider=provider,
            cached_voiceover=cached_chunk,
        )
        _write_chunk_cache_sidecar(
            chunk_output,
            chunk=chunk,
            script=chunk_script,
            voiceover=chunk_voiceover,
            fingerprint=fingerprint,
            provider=provider,
        )
        relative_chunk_voiceover = _relative_voiceover(context, chunk_voiceover)
        chunk_alignment = alignment_from_provider_metadata(chunk_script, relative_chunk_voiceover)
        if _requires_alignment(provider) and chunk_alignment is None:
            raise ValueError(f"Voiceover chunk {chunk.chunk_id} is missing required alignment.")
        if chunk_alignment is not None:
            shifted_segments.extend(_offset_alignment_segments(chunk_alignment, offset_sec=offset_sec, chunk_id=chunk.chunk_id))
        chunk_outputs.append(
            {
                "chunk_id": chunk.chunk_id,
                "asset_id": f"voiceover-{chunk.chunk_id}",
                "path": context.project.relative_path(Path(chunk_voiceover.path)),
                "duration_sec": chunk_voiceover.duration_sec,
                "offset_sec": round(offset_sec, 3),
                "pause_after_sec": chunk.pause_after_sec if index < len(chunks) - 1 else 0.0,
                "script_segment_ids": chunk.script_segment_ids,
                "scene_ids": chunk.scene_ids,
                "cached": chunk_voiceover.metadata.get("cached") is True,
                "fingerprint": fingerprint,
                "alignment_source": chunk_alignment.source if chunk_alignment is not None else None,
            }
        )
        offset_sec += chunk_voiceover.duration_sec
        if index < len(chunks) - 1:
            offset_sec += max(0.0, float(chunk.pause_after_sec))

    if _is_text_voiceover(output_path):
        _stitch_text_chunks(output_path, [context.project.resolve(str(item["path"])) for item in chunk_outputs], chunks)
        duration_sec = round(offset_sec, 3)
    else:
        duration_sec = _stitch_audio_chunks(
            output_path,
            [context.project.resolve(str(item["path"])) for item in chunk_outputs],
            chunks=chunks,
            ffmpeg_exe=str(getattr(provider, "ffmpeg_exe", "ffmpeg")),
            ffprobe_exe=str(getattr(provider, "ffprobe_exe", "ffprobe")),
        )

    provider_name = getattr(provider, "name", "unknown")
    voice_id = str(getattr(provider, "voice_id", "chunked"))
    metadata = {
        "placeholder": all(_is_text_voiceover(context.project.resolve(str(item["path"]))) for item in chunk_outputs),
        "chunked": True,
        "chunk_count": len(chunk_outputs),
        "chunks": tuple(chunk_outputs),
        "chunk_cache": {
            "reused": sum(1 for item in chunk_outputs if item["cached"]),
            "generated": sum(1 for item in chunk_outputs if not item["cached"]),
        },
        "duration_source": "chunk_sum" if _is_text_voiceover(output_path) else "ffprobe",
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
                "chunk_count": len(chunk_outputs),
                "chunk_paths": tuple(item["path"] for item in chunk_outputs),
                "stitched": True,
            },
        )
        _write_alignment_sidecar_from_alignment(output_path, alignment)
    _write_master_chunk_manifest(output_path, chunk_outputs=chunk_outputs, voiceover=voiceover)
    return voiceover, alignment


def _script_for_chunk(
    script: ScriptPlan,
    chunk: VoiceoverChunk,
    *,
    script_segments: dict[str, object],
) -> ScriptPlan:
    segments = tuple(script_segments[segment_id] for segment_id in chunk.script_segment_ids if segment_id in script_segments)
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


def _relative_voiceover(context: PipelineContext, voiceover: VoiceoverPlan) -> VoiceoverPlan:
    return VoiceoverPlan(
        asset_id=voiceover.asset_id,
        path=context.project.relative_path(Path(voiceover.path)),
        duration_sec=voiceover.duration_sec,
        provider=voiceover.provider,
        voice_id=voiceover.voice_id,
        metadata=voiceover.metadata,
    )


def _offset_alignment_segments(
    alignment: VoiceoverAlignment,
    *,
    offset_sec: float,
    chunk_id: str,
) -> tuple[VoiceoverAlignmentSegment, ...]:
    segments: list[VoiceoverAlignmentSegment] = []
    for segment in alignment.segments:
        metadata = dict(segment.metadata)
        metadata["voiceover_chunk_id"] = chunk_id
        metadata["chunk_offset_sec"] = round(offset_sec, 3)
        word_timings = metadata.get("word_timings")
        if isinstance(word_timings, (list, tuple)):
            metadata["word_timings"] = tuple(
                {
                    **word,
                    "start_sec": round(float(word.get("start_sec", 0.0)) + offset_sec, 3),
                    "end_sec": round(float(word.get("end_sec", 0.0)) + offset_sec, 3),
                }
                for word in word_timings
                if isinstance(word, dict)
            )
        segments.append(
            replace(
                segment,
                segment_id=f"{chunk_id}-{segment.segment_id}",
                start_sec=round(segment.start_sec + offset_sec, 3),
                end_sec=round(segment.end_sec + offset_sec, 3),
                metadata=metadata,
            )
        )
    return tuple(segments)


def _is_text_voiceover(path: Path) -> bool:
    return path.name.endswith(".fake.txt") or path.suffix.lower() == ".txt"


def _stitch_text_chunks(output_path: Path, chunk_paths: list[Path], chunks: tuple[VoiceoverChunk, ...]) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    parts: list[str] = []
    for index, path in enumerate(chunk_paths):
        parts.append(path.read_text(encoding="utf-8").strip())
        if index < len(chunks) - 1 and chunks[index].pause_after_sec > 0:
            parts.append(f"[pause {chunks[index].pause_after_sec:.2f}s]")
    output_path.write_text("\n\n".join(part for part in parts if part) + "\n", encoding="utf-8")


def _stitch_audio_chunks(
    output_path: Path,
    chunk_paths: list[Path],
    *,
    chunks: tuple[VoiceoverChunk, ...],
    ffmpeg_exe: str,
    ffprobe_exe: str,
) -> float:
    output_path.parent.mkdir(parents=True, exist_ok=True)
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
            args.extend(["-f", "lavfi", "-t", f"{pause:.6f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"])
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
        str(output_path),
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0 or not output_path.exists():
        raise ValueError(result.stderr.strip() or "ffmpeg voiceover chunk stitching failed")
    duration = _probe_cached_duration_with_exe(output_path, ffprobe_exe)
    if duration is None:
        raise ValueError(f"could not measure stitched voiceover duration with {ffprobe_exe}")
    return duration


def _write_alignment_sidecar_from_alignment(output_path: Path, alignment: VoiceoverAlignment) -> None:
    words: list[dict] = []
    for segment in alignment.segments:
        for word in segment.metadata.get("word_timings", ()):
            if isinstance(word, dict) and {"text", "start_sec", "end_sec"}.issubset(word):
                words.append(
                    {
                        "text": str(word["text"]),
                        "start": float(word["start_sec"]),
                        "end": float(word["end_sec"]),
                    }
                )
    if not words:
        return
    sidecar = output_path.with_suffix(output_path.suffix + ".alignment.json")
    sidecar.write_text(
        json.dumps({"forced_alignment": {"words": words}}, indent=2, sort_keys=True, ensure_ascii=False),
        encoding="utf-8",
    )


def _cached_chunk_voiceover(
    script: ScriptPlan,
    output_path: Path,
    *,
    provider: VoiceoverProvider,
    fingerprint: str,
) -> VoiceoverPlan | None:
    sidecar = _chunk_cache_sidecar(output_path)
    if not sidecar.exists():
        return None
    try:
        metadata = json.loads(sidecar.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    if not isinstance(metadata, dict) or metadata.get("fingerprint") != fingerprint:
        return None
    cached = _cached_voiceover(script, output_path, provider=provider)
    if cached is None:
        return None
    return replace(
        cached,
        metadata={
            **cached.metadata,
            "chunk_cache": "hit",
            "chunk_id": metadata.get("chunk_id"),
            "chunk_fingerprint": fingerprint,
        },
    )


def _write_chunk_cache_sidecar(
    output_path: Path,
    *,
    chunk: VoiceoverChunk,
    script: ScriptPlan,
    voiceover: VoiceoverPlan,
    fingerprint: str,
    provider: VoiceoverProvider,
) -> None:
    sidecar = _chunk_cache_sidecar(output_path)
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_text(
        json.dumps(
            {
                "kind": "obify.v2.voiceover_chunk_cache",
                "chunk_id": chunk.chunk_id,
                "fingerprint": fingerprint,
                "provider": _provider_cache_identity(provider),
                "script_segment_ids": chunk.script_segment_ids,
                "scene_ids": chunk.scene_ids,
                "text_sha256": _sha256_text(_voiceover_text(script)),
                "duration_sec": voiceover.duration_sec,
                "output_path": output_path.as_posix(),
                "alignment": {
                    "has_forced_alignment": isinstance(voiceover.metadata.get("forced_alignment"), dict),
                    "has_character_alignment": isinstance(voiceover.metadata.get("alignment"), dict),
                    "source": voiceover.metadata.get("alignment_source"),
                },
            },
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )


def _write_master_chunk_manifest(
    output_path: Path,
    *,
    chunk_outputs: list[dict],
    voiceover: VoiceoverPlan,
) -> None:
    manifest = output_path.with_suffix(output_path.suffix + ".chunks.json")
    manifest.write_text(
        json.dumps(
            {
                "kind": "obify.v2.voiceover_master_chunks",
                "asset_id": voiceover.asset_id,
                "path": output_path.as_posix(),
                "duration_sec": voiceover.duration_sec,
                "chunk_count": len(chunk_outputs),
                "chunk_cache": voiceover.metadata.get("chunk_cache"),
                "chunks": chunk_outputs,
            },
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )


def _write_provider_alignment_sidecar(output_path: Path, metadata: dict) -> None:
    alignment = metadata.get("alignment") if isinstance(metadata, dict) else None
    forced_alignment = metadata.get("forced_alignment") if isinstance(metadata, dict) else None
    payload: dict[str, object] = {}
    if isinstance(alignment, dict):
        payload["alignment"] = alignment
    if isinstance(forced_alignment, dict):
        payload["forced_alignment"] = forced_alignment
    if not payload:
        return
    sidecar = output_path.with_suffix(output_path.suffix + ".alignment.json")
    sidecar.write_text(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False), encoding="utf-8")


def _chunk_cache_sidecar(output_path: Path) -> Path:
    return output_path.with_suffix(output_path.suffix + ".obify.json")


def _chunk_fingerprint(
    chunk: VoiceoverChunk,
    script: ScriptPlan,
    *,
    provider: VoiceoverProvider,
    suffix: str,
) -> str:
    payload = {
        "schema": 1,
        "chunk_id": chunk.chunk_id,
        "script_segment_ids": chunk.script_segment_ids,
        "scene_ids": chunk.scene_ids,
        "tts_text": chunk.tts_text,
        "spoken_text": chunk.spoken_text,
        "script_voiceover_text": _voiceover_text(script),
        "provider": _provider_cache_identity(provider),
        "suffix": suffix,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()


def _provider_cache_identity(provider: VoiceoverProvider) -> dict[str, object]:
    return {
        "name": getattr(provider, "name", "unknown"),
        "voice_id": getattr(provider, "voice_id", None),
        "model": getattr(provider, "model", None),
    }


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _voiceover_with_required_alignment(
    *,
    script: ScriptPlan,
    output_path: Path,
    provider: VoiceoverProvider,
    cached_voiceover: VoiceoverPlan | None,
) -> VoiceoverPlan:
    if cached_voiceover is None:
        voiceover = provider.synthesize(script, output_path)
        _write_provider_alignment_sidecar(output_path, voiceover.metadata)
        return voiceover
    if not _requires_alignment(provider) or _has_alignment(cached_voiceover):
        return cached_voiceover
    recover = getattr(provider, "align_existing", None)
    if not callable(recover):
        raise ValueError(
            "Cached voiceover is missing required alignment and the configured provider cannot recover it."
        )
    voiceover = recover(script, output_path)
    _write_provider_alignment_sidecar(output_path, voiceover.metadata)
    return voiceover


def _requires_alignment(provider: VoiceoverProvider) -> bool:
    return callable(getattr(provider, "align_existing", None))


def _has_alignment(voiceover: VoiceoverPlan) -> bool:
    return isinstance(voiceover.metadata.get("forced_alignment"), dict) or isinstance(
        voiceover.metadata.get("alignment"), dict
    )


def _estimate_script_duration(script: ScriptPlan) -> float:
    segment_durations = [
        segment.estimated_duration_sec
        if segment.estimated_duration_sec is not None
        else max(3.0, len(_segment_voiceover_text(segment).split()) / 2.6)
        for segment in script.segments
    ]
    if not segment_durations:
        return 0.0
    pause_total = max(0, len(segment_durations) - 1) * 0.35
    return round(sum(segment_durations) + pause_total, 2)


def _output_suffix(provider: VoiceoverProvider) -> str:
    method = getattr(provider, "output_suffix", None)
    suffix = method() if callable(method) else ".audio"
    if not isinstance(suffix, str) or not suffix.startswith("."):
        raise ValueError("Voiceover providers must return a dot-prefixed output suffix.")
    return suffix


def _cached_voiceover(script: ScriptPlan, output_path: Path, *, provider: VoiceoverProvider) -> VoiceoverPlan | None:
    if not output_path.exists() or output_path.stat().st_size <= 0:
        return None
    suffix = output_path.suffix.lower()
    is_placeholder = output_path.name.endswith(".fake.txt") or suffix == ".txt"
    duration_sec = _estimate_script_duration(script) if is_placeholder else _probe_cached_duration(output_path)
    if duration_sec is None:
        return None
    return VoiceoverPlan(
        asset_id="voiceover-main",
        path=output_path.as_posix(),
        duration_sec=duration_sec,
        provider=getattr(provider, "name", "unknown"),
        voice_id=str(getattr(provider, "voice_id", "cached")),
        metadata={
            "placeholder": is_placeholder,
            "cached": True,
            "cache_policy": "reuse_existing_output",
            "duration_source": "estimated" if is_placeholder else "ffprobe",
            **_cached_alignment_metadata(output_path),
        },
    )


def _probe_cached_duration(path: Path) -> float | None:
    return _probe_cached_duration_with_exe(path, "ffprobe")


def _probe_cached_duration_with_exe(path: Path, executable: str) -> float | None:
    command = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)]
    command[0] = executable
    try:
        result = subprocess.run(command, check=True, capture_output=True, text=True, timeout=30)
        return round(float(result.stdout.strip()), 3)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _cached_alignment_metadata(path: Path) -> dict:
    sidecar = path.with_suffix(path.suffix + ".alignment.json")
    if not sidecar.exists():
        return {}
    try:
        data = json.loads(sidecar.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    if not isinstance(data, dict):
        return {}
    metadata = {}
    if isinstance(data.get("forced_alignment"), dict):
        metadata["forced_alignment"] = data["forced_alignment"]
        metadata["alignment_source"] = "elevenlabs_forced_alignment"
    if isinstance(data.get("alignment"), dict):
        metadata["alignment"] = data["alignment"]
        metadata.setdefault("alignment_source", "elevenlabs_character_alignment")
    return metadata


def _voiceover_text(script: ScriptPlan) -> str:
    chunk_tts = script.metadata.get("voiceover_chunk_tts_text") if isinstance(script.metadata, dict) else None
    if isinstance(chunk_tts, str) and chunk_tts.strip():
        return chunk_tts.strip()
    return "\n\n".join(_segment_voiceover_text(segment) for segment in script.segments)


def _segment_voiceover_text(segment) -> str:
    value = segment.metadata.get("tts_text") if isinstance(segment.metadata, dict) else None
    if isinstance(value, str) and value.strip():
        return value.strip()
    return segment.text
