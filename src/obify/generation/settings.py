from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GenerationProviderDefaults:
    provider: str | None = None
    model: str | None = None
    preset: str | None = None
    duration_sec: float | None = None
    resolution: str | None = None
    size: str | None = None
    voice: str | None = None
