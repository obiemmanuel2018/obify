"""Pace strategy dispatcher: registry and lookup for pacing strategies."""

from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from obify.core.models import Scene

# Type alias for a pace strategy: takes a Scene and returns None
PaceStrategy = Callable[["Scene"], None]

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
        strategy: A callable that takes a Scene and returns None.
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
    # Task 5 will add: from obify.core.pace import agent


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
