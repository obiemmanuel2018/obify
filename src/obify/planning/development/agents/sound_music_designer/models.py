from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SoundMusicDesign:
    sfx: tuple[dict, ...]
    music_arcs: tuple[dict, ...]

