from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal


class PresentationGrammarError(ValueError):
    pass


PresentationDensity = Literal["low", "low_to_medium", "medium", "high"]
SourcePolicy = Literal["compact", "visible", "hidden", "full"]
ChartPolicy = Literal["prefer_renderer_charts", "require_renderer_charts", "allow_generated", "none"]
MotionStyle = Literal["restrained", "standard", "energetic", "cinematic"]
DarknessLimit = Literal["low", "medium", "high", "unrestricted"]

PRESENTATION_DENSITIES = {"low", "low_to_medium", "medium", "high"}
SOURCE_POLICIES = {"compact", "visible", "hidden", "full"}
CHART_POLICIES = {"prefer_renderer_charts", "require_renderer_charts", "allow_generated", "none"}
MOTION_STYLES = {"restrained", "standard", "energetic", "cinematic"}
DARKNESS_LIMITS = {"low", "medium", "high", "unrestricted"}


@dataclass(frozen=True)
class ChannelPresentationGrammar:
    """Channel-level presentation behavior before planner/layout compilation."""

    format_profile: str | None = None
    density: PresentationDensity = "medium"
    max_active_overlays: int = 1
    source_policy: SourcePolicy = "compact"
    chart_policy: ChartPolicy = "prefer_renderer_charts"
    motion_style: MotionStyle = "restrained"
    darkness_limit: DarknessLimit = "medium"
    avoid: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.format_profile is not None:
            _require_text(self.format_profile, "channel presentation format_profile")
        _require_member(self.density, PRESENTATION_DENSITIES, "channel presentation density")
        _require_positive_int(
            self.max_active_overlays,
            "channel presentation max_active_overlays",
        )
        _require_member(
            self.source_policy,
            SOURCE_POLICIES,
            "channel presentation source_policy",
        )
        _require_member(self.chart_policy, CHART_POLICIES, "channel presentation chart_policy")
        _require_member(self.motion_style, MOTION_STYLES, "channel presentation motion_style")
        _require_member(
            self.darkness_limit,
            DARKNESS_LIMITS,
            "channel presentation darkness_limit",
        )
        _require_unique_text_tuple(self.avoid, "channel presentation avoid")

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if self.format_profile is None:
            data.pop("format_profile")
        if not self.avoid:
            data.pop("avoid")
        else:
            data["avoid"] = list(self.avoid)
        return data


def presentation_grammar_from_dict(data: dict[str, Any]) -> ChannelPresentationGrammar:
    if not isinstance(data, dict):
        raise PresentationGrammarError("channel presentation grammar must be a mapping")
    allowed = {
        "format_profile",
        "density",
        "max_active_overlays",
        "source_policy",
        "chart_policy",
        "motion_style",
        "darkness_limit",
        "avoid",
    }
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise PresentationGrammarError(
            "channel presentation grammar contains unsupported key(s): "
            + ", ".join(unknown)
        )
    return ChannelPresentationGrammar(
        format_profile=_optional_text(data.get("format_profile"), "format_profile"),
        density=_text(
            data.get("density"),
            default="medium",
            label="density",
        ),  # type: ignore[arg-type]
        max_active_overlays=_int(
            data.get("max_active_overlays"),
            default=1,
            label="max_active_overlays",
        ),
        source_policy=_text(
            data.get("source_policy"),
            default="compact",
            label="source_policy",
        ),  # type: ignore[arg-type]
        chart_policy=_text(
            data.get("chart_policy"),
            default="prefer_renderer_charts",
            label="chart_policy",
        ),  # type: ignore[arg-type]
        motion_style=_text(
            data.get("motion_style"),
            default="restrained",
            label="motion_style",
        ),  # type: ignore[arg-type]
        darkness_limit=_text(
            data.get("darkness_limit"),
            default="medium",
            label="darkness_limit",
        ),  # type: ignore[arg-type]
        avoid=_string_tuple(data.get("avoid", []), "avoid"),
    )


def _optional_text(value: Any, label: str) -> str | None:
    if value is None:
        return None
    return _text(value, default=None, label=label)


def _text(value: Any, *, default: str | None, label: str) -> str:
    if value is None and default is not None:
        return default
    if not isinstance(value, str) or not value.strip():
        raise PresentationGrammarError(f"{label} must be a non-empty string")
    return value.strip()


def _int(value: Any, *, default: int, label: str) -> int:
    if value is None:
        return default
    if not isinstance(value, int) or isinstance(value, bool):
        raise PresentationGrammarError(f"{label} must be an integer")
    return value


def _string_tuple(value: Any, label: str) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise PresentationGrammarError(f"{label} must be a list of strings")
    values: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise PresentationGrammarError(f"{label} must be a list of strings")
        values.append(item.strip())
    return tuple(values)


def _require_text(value: str, label: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise PresentationGrammarError(f"{label} must be a non-empty string")


def _require_positive_int(value: int, label: str) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise PresentationGrammarError(f"{label} must be a positive integer")


def _require_member(value: str, allowed: set[str], label: str) -> None:
    if value not in allowed:
        raise PresentationGrammarError(f"unsupported {label}: {value!r}")


def _require_unique_text_tuple(values: tuple[str, ...], label: str) -> None:
    seen: set[str] = set()
    for value in values:
        _require_text(value, label)
        if value in seen:
            raise PresentationGrammarError(f"{label} contains duplicate {value!r}")
        seen.add(value)
