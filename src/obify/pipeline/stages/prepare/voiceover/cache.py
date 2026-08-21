from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

from obify.domain import ScriptPlan, VoiceoverChunk, VoiceoverPlan

from .providers import VoiceoverProvider
from .text import estimate_script_duration, voiceover_text


def raw_output_path(output_path: Path) -> Path:
    return output_path.parent / "raw" / output_path.name


def migrate_legacy_raw_source(output_path: Path, raw_output_path: Path) -> None:
    if raw_output_path.exists() or not output_path.exists():
        return
    raw_output_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(output_path, raw_output_path)
    for suffix in (".alignment.json", ".obify.json"):
        source_sidecar = output_path.with_suffix(output_path.suffix + suffix)
        if source_sidecar.exists():
            shutil.copy2(
                source_sidecar,
                raw_output_path.with_suffix(raw_output_path.suffix + suffix),
            )


def cached_chunk_voiceover(
    script: ScriptPlan,
    output_path: Path,
    *,
    provider: VoiceoverProvider,
    fingerprint: str,
) -> VoiceoverPlan | None:
    sidecar = chunk_cache_sidecar(output_path)
    if not sidecar.exists():
        return None
    try:
        metadata = json.loads(sidecar.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    if not isinstance(metadata, dict):
        return None
    # Narration chunks are paid, resumable outputs. Once a complete chunk and
    # its sidecars exist, keep it across retries; fingerprints are provenance.
    if metadata.get("kind") != "obify.v2.voiceover_chunk_cache":
        return None
    cached = cached_voiceover(script, output_path, provider=provider)
    if cached is None:
        return None
    return replace(
        cached,
        metadata={
            **cached.metadata,
            "chunk_cache": "hit",
            "chunk_id": metadata.get("chunk_id"),
            "chunk_fingerprint": metadata.get("fingerprint") or fingerprint,
            "requested_chunk_fingerprint": fingerprint,
            "fingerprint_match": metadata.get("fingerprint") == fingerprint,
        },
    )


def write_chunk_cache_sidecar(
    output_path: Path,
    *,
    chunk: VoiceoverChunk,
    script: ScriptPlan,
    voiceover: VoiceoverPlan,
    fingerprint: str,
    provider: VoiceoverProvider,
) -> None:
    sidecar = chunk_cache_sidecar(output_path)
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_text(
        json.dumps(
            {
                "kind": "obify.v2.voiceover_chunk_cache",
                "chunk_id": chunk.chunk_id,
                "fingerprint": fingerprint,
                "provider": provider_cache_identity(provider),
                "script_segment_ids": chunk.script_segment_ids,
                "scene_ids": chunk.scene_ids,
                "text_sha256": sha256_text(voiceover_text(script)),
                "duration_sec": voiceover.duration_sec,
                "output_path": output_path.as_posix(),
                "alignment": {
                    "has_forced_alignment": isinstance(
                        voiceover.metadata.get("forced_alignment"), dict
                    ),
                    "has_character_alignment": isinstance(
                        voiceover.metadata.get("alignment"), dict
                    ),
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


def write_master_chunk_manifest(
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


def chunk_cache_sidecar(output_path: Path) -> Path:
    return output_path.with_suffix(output_path.suffix + ".obify.json")


def chunk_fingerprint(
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
        "script_voiceover_text": voiceover_text(script),
        "provider": provider_cache_identity(provider),
        "suffix": suffix,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    ).hexdigest()


def provider_cache_identity(provider: VoiceoverProvider) -> dict[str, object]:
    return {
        "name": getattr(provider, "name", "unknown"),
        "voice_id": getattr(provider, "voice_id", None),
        "model": getattr(provider, "model", None),
    }


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def cached_voiceover(
    script: ScriptPlan, output_path: Path, *, provider: VoiceoverProvider
) -> VoiceoverPlan | None:
    if not output_path.exists() or output_path.stat().st_size <= 0:
        return None
    suffix = output_path.suffix.lower()
    is_placeholder = output_path.name.endswith(".fake.txt") or suffix == ".txt"
    duration_sec = (
        estimate_script_duration(script) if is_placeholder else probe_cached_duration(output_path)
    )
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
            **cached_alignment_metadata(output_path),
        },
    )


def probe_cached_duration(path: Path) -> float | None:
    return probe_cached_duration_with_exe(path, "ffprobe")


def probe_cached_duration_with_exe(path: Path, executable: str) -> float | None:
    command = [
        executable,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=nw=1:nk=1",
        str(path),
    ]
    try:
        result = subprocess.run(command, check=True, capture_output=True, text=True, timeout=30)
        return round(float(result.stdout.strip()), 3)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def cached_alignment_metadata(path: Path) -> dict:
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
