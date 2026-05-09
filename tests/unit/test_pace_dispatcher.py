import pytest

from obify.core.pace import (
    get_pace_strategy,
    register_pace_strategy,
    UnknownPaceError,
)


def test_get_unknown_pace_raises():
    """Requesting an unknown pace name raises UnknownPaceError."""
    with pytest.raises(UnknownPaceError) as ei:
        get_pace_strategy("unknown")
    assert "unknown" in str(ei.value).lower()


def test_get_registered_pace_returns_it():
    """A registered pace can be retrieved by name."""
    # Create a simple dummy strategy (just a callable)
    dummy_strategy = lambda scene: None

    register_pace_strategy("test_pace", dummy_strategy)
    result = get_pace_strategy("test_pace")

    assert result is dummy_strategy


def test_register_overwrites_existing():
    """Registering a pace with an existing name overwrites it."""
    strategy1 = lambda scene: "v1"
    strategy2 = lambda scene: "v2"

    register_pace_strategy("overwrites_test", strategy1)
    assert get_pace_strategy("overwrites_test") is strategy1

    register_pace_strategy("overwrites_test", strategy2)
    assert get_pace_strategy("overwrites_test") is strategy2
