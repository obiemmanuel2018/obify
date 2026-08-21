"""Minimal character reference contracts."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


CharacterScope = Literal["channel", "episode"]
CharacterSource = Literal["configured", "inferred"]


@dataclass(frozen=True)
class CharacterProfile:
    """One named character and the single image used to represent them."""

    character_id: str
    name: str
    visual_description: str
    scope: CharacterScope
    reference_image: str
    source: CharacterSource
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class CharacterCatalog:
    """Profiles used by one episode's visual asset requests."""

    profiles: tuple[CharacterProfile, ...] = ()

    def get(self, character_id: str) -> CharacterProfile | None:
        return next(
            (profile for profile in self.profiles if profile.character_id == character_id),
            None,
        )
