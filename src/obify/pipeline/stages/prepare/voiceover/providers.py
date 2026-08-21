from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from obify.domain import ScriptPlan, VoiceoverPlan

from .text import estimate_script_duration, voiceover_text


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
        transcript = voiceover_text(script)
        output_path.write_text(transcript + "\n", encoding="utf-8")
        duration_sec = estimate_script_duration(script)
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


def output_suffix(provider: VoiceoverProvider) -> str:
    method = getattr(provider, "output_suffix", None)
    suffix = method() if callable(method) else ".audio"
    if not isinstance(suffix, str) or not suffix.startswith("."):
        raise ValueError("Voiceover providers must return a dot-prefixed output suffix.")
    return suffix


def requires_alignment(provider: VoiceoverProvider) -> bool:
    return callable(getattr(provider, "align_existing", None))


def has_alignment(voiceover: VoiceoverPlan) -> bool:
    return isinstance(voiceover.metadata.get("forced_alignment"), dict) or isinstance(
        voiceover.metadata.get("alignment"), dict
    )
