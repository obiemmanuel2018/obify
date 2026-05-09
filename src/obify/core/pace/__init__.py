"""Pace strategy dispatcher: registry and lookup for pacing strategies."""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from obify.core.models import Scene
    from obify.core.settings import Settings
    from obify.core.transcription import Transcription


@dataclass(frozen=True)
class PaceResult:
    """Result of a pace strategy.

    Attributes:
        durations: Per-clip duration in seconds, in playback order.
        ken_burns: Optional per-clip ken_burns suggestion. None at the
            outer level means the strategy didn't suggest any; a list
            with per-element None means "no suggestion for this clip"
            (e.g. a motion clip).
    """
    durations: list[float]
    ken_burns: list[str | None] | None = None


if TYPE_CHECKING:
    PaceStrategy = Callable[
        ["Scene", "Transcription", float, "Settings"],
        PaceResult,
    ]
else:
    PaceStrategy = Callable

# Global registry of pace strategies by name
_PACE_STRATEGIES: dict[str, PaceStrategy] = {}


class UnknownPaceError(Exception):
    """Raised when requesting a pace strategy that is not registered."""

    pass


def register_pace_strategy(name: str, strategy: PaceStrategy) -> None:
    """Register a pace strategy by name.

    If a strategy with the given name already exists, it is overwritten.

    Args:
        name: The name of the pace strategy (e.g., "sentences", "agent").
        strategy: A callable that takes a Scene and returns a PaceResult.
    """
    _PACE_STRATEGIES[name] = strategy


_BUILT_IN_LOADED = False


def _ensure_built_in_strategies_loaded() -> None:
    """Lazy-import built-in strategies on first lookup. Avoids circular imports."""
    global _BUILT_IN_LOADED
    if _BUILT_IN_LOADED:
        return
    _BUILT_IN_LOADED = True
    from obify.core.pace import sentences  # noqa: F401
    from obify.core.pace import agent      # noqa: F401


def get_pace_strategy(name: str) -> PaceStrategy:
    """Retrieve a registered pace strategy by name.

    Args:
        name: The name of the pace strategy to retrieve.

    Returns:
        The PaceStrategy callable.

    Raises:
        UnknownPaceError: If the strategy is not registered.
    """
    _ensure_built_in_strategies_loaded()
    if name not in _PACE_STRATEGIES:
        raise UnknownPaceError(f"Unknown pace strategy: {name}")
    return _PACE_STRATEGIES[name]
