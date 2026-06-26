from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from obify.domain import ScriptPlan, VoiceoverPlan
from obify.domain.timing import TimingPlan
from obify.generation.voiceover_alignment import alignment_from_provider_metadata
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
        transcript = "\n\n".join(segment.text for segment in script.segments)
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
        if state.timing is not None and state.timing.voiceover is not None:
            return state

        context.ensure_layout()
        script = state.require_script()
        suffix = _output_suffix(self.provider)
        output_path = context.cache.asset_artifact("voiceover", f"voiceover{suffix}")
        cached_voiceover = _cached_voiceover(script, output_path, provider=self.provider)
        voiceover = _voiceover_with_required_alignment(
            script=script,
            output_path=output_path,
            provider=self.provider,
            cached_voiceover=cached_voiceover,
        )
        relative_voiceover = VoiceoverPlan(
            asset_id=voiceover.asset_id,
            path=context.project.relative_path(Path(voiceover.path)),
            duration_sec=voiceover.duration_sec,
            provider=voiceover.provider,
            voice_id=voiceover.voice_id,
            metadata=voiceover.metadata,
        )
        alignment = alignment_from_provider_metadata(script, relative_voiceover)
        if _requires_alignment(self.provider) and alignment is None:
            raise ValueError(
                "Voiceover alignment is required for this provider, but no usable ElevenLabs word timing was available."
            )
        timing = TimingPlan(
            duration_sec=relative_voiceover.duration_sec,
            source="voiceover",
            voiceover=relative_voiceover,
            metadata={
                "stage": self.name,
                "provider": relative_voiceover.provider or "unknown",
                "alignment_source": alignment.source if alignment is not None else None,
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


def _voiceover_with_required_alignment(
    *,
    script: ScriptPlan,
    output_path: Path,
    provider: VoiceoverProvider,
    cached_voiceover: VoiceoverPlan | None,
) -> VoiceoverPlan:
    if cached_voiceover is None:
        return provider.synthesize(script, output_path)
    if not _requires_alignment(provider) or _has_alignment(cached_voiceover):
        return cached_voiceover
    recover = getattr(provider, "align_existing", None)
    if not callable(recover):
        raise ValueError(
            "Cached voiceover is missing required alignment and the configured provider cannot recover it."
        )
    return recover(script, output_path)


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
        else max(3.0, len(segment.text.split()) / 2.6)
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
    command = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)]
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
