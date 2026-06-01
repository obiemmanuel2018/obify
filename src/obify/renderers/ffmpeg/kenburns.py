from __future__ import annotations

from typing import Callable

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Zoom intensity tiers
ZOOM_SUBTLE = 1.08
ZOOM_DEFAULT = 1.20
ZOOM_DRAMATIC = 1.35

# Pan intensity tiers
PAN_ZOOM_DEFAULT = 1.10   # slight zoom during pans so there's room to move
PAN_ZOOM_DRAMATIC = 1.20  # more headroom for big pans

PAN_DIVISOR_SUBTLE = 16   # smaller pan amplitude
PAN_DIVISOR_DEFAULT = 8
PAN_DIVISOR_DRAMATIC = 4  # bigger pan amplitude

# Hold/settle: motion completes within the first HOLD_RATIO of frames,
# then the value freezes for the remainder.
HOLD_RATIO = 0.70

# Backwards-compatible aliases — kept so any external import keeps working.
DEFAULT_ZOOM_END = ZOOM_DEFAULT
PAN_ZOOM = PAN_ZOOM_DEFAULT
PAN_RANGE_DIVISOR = PAN_DIVISOR_DEFAULT


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

_VARIANTS: dict[str, Callable[[int, int, int, int], str]] = {}


def _register(name: str):
    def decorator(fn: Callable[[int, int, int, int], str]) -> Callable[[int, int, int, int], str]:
        _VARIANTS[name] = fn
        return fn
    return decorator


def _common(frames: int, width: int, height: int, fps: int) -> str:
    return f"d={frames}:s={width}x{height}:fps={fps}"


def _motion_span(frames: int) -> int:
    """Last output frame index used by zoompan's `on` counter."""
    return max(1, frames - 1)


def _settle_frame(frames: int) -> int:
    return max(1, int(HOLD_RATIO * _motion_span(frames)))


def kenburns_filter(variant: str, *, frames: int, width: int, height: int, fps: int) -> str:
    """Return a `zoompan=...` filter expression for the given Ken Burns variant.

    Designed to be fed a SINGLE input frame (not a looped still). zoompan with
    `d=<frames>` produces all <frames> output frames from that one input frame
    in a single cycle, which is the canonical zoompan-on-stills pattern and
    gives the smoothest motion this filter is capable of.

    Most curves use cosine ease-in-out. With `t = on/<frames>` running 0→1:
        ease(t) = 0.5 * (1 - cos(PI * t))     # 0 at start, 1 at end, S-shape

    For zoom (start→end):
        zoom = start + (end - start) * ease(t)

    For pan (centred at midpoint, drifting from -A/2 to +A/2 with the same ease):
        offset = (A/2) * (2*ease(t) - 1) = -(A/2) * cos(PI * t)
        x = centre + offset

    Hold/settle variants run the same motion but only over the first
    HOLD_RATIO * N frames; after that, the value is held at the end state.
    """
    if frames <= 0:
        raise ValueError(f"frames must be positive, got {frames!r}")
    if width <= 0 or height <= 0:
        raise ValueError(f"width/height must be positive, got {width!r}x{height!r}")
    if fps <= 0:
        raise ValueError(f"fps must be positive, got {fps!r}")
    if variant not in _VARIANTS:
        raise ValueError(f"unknown ken_burns variant: {variant!r}")
    return _VARIANTS[variant](frames, width, height, fps)


# ---------------------------------------------------------------------------
# Zoom variants — slow (default), subtle, dramatic
# ---------------------------------------------------------------------------

def _zoom_in(frames: int, width: int, height: int, fps: int, end_zoom: float) -> str:
    span = _motion_span(frames)
    half = (end_zoom - 1.0) / 2
    z = f"1+{half:.4f}*(1-cos(PI*on/{span}))"
    return (
        f"zoompan=z='{z}':"
        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"{_common(frames, width, height, fps)}"
    )


def _zoom_out(frames: int, width: int, height: int, fps: int, start_zoom: float) -> str:
    span = _motion_span(frames)
    half = (start_zoom - 1.0) / 2
    z = f"{start_zoom}-{half:.4f}*(1-cos(PI*on/{span}))"
    return (
        f"zoompan=z='{z}':"
        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"{_common(frames, width, height, fps)}"
    )


@_register("slow_zoom_in")
def _slow_zoom_in(frames: int, width: int, height: int, fps: int) -> str:
    return _zoom_in(frames, width, height, fps, ZOOM_DEFAULT)


@_register("slow_zoom_out")
def _slow_zoom_out(frames: int, width: int, height: int, fps: int) -> str:
    return _zoom_out(frames, width, height, fps, ZOOM_DEFAULT)


@_register("subtle_zoom_in")
def _subtle_zoom_in(frames: int, width: int, height: int, fps: int) -> str:
    return _zoom_in(frames, width, height, fps, ZOOM_SUBTLE)


@_register("dramatic_zoom_in")
def _dramatic_zoom_in(frames: int, width: int, height: int, fps: int) -> str:
    return _zoom_in(frames, width, height, fps, ZOOM_DRAMATIC)


@_register("subtle_zoom_out")
def _subtle_zoom_out(frames: int, width: int, height: int, fps: int) -> str:
    return _zoom_out(frames, width, height, fps, ZOOM_SUBTLE)


@_register("dramatic_zoom_out")
def _dramatic_zoom_out(frames: int, width: int, height: int, fps: int) -> str:
    return _zoom_out(frames, width, height, fps, ZOOM_DRAMATIC)


# ---------------------------------------------------------------------------
# Pan variants — horizontal: left/right at three intensities
# ---------------------------------------------------------------------------

def _pan_horizontal(
    frames: int,
    width: int,
    height: int,
    fps: int,
    *,
    zoom: float,
    divisor: int,
    sign: str,  # "+" for pan_left (drifts right→left visually), "-" for pan_right
) -> str:
    span = _motion_span(frames)
    return (
        f"zoompan=z='{zoom}':"
        f"x='iw/2-(iw/zoom/2){sign}(iw/zoom/{divisor})*cos(PI*on/{span})':"
        f"y='ih/2-(ih/zoom/2)':"
        f"{_common(frames, width, height, fps)}"
    )


@_register("pan_left")
def _pan_left(frames: int, width: int, height: int, fps: int) -> str:
    return _pan_horizontal(
        frames, width, height, fps,
        zoom=PAN_ZOOM_DEFAULT, divisor=PAN_DIVISOR_DEFAULT, sign="+",
    )


@_register("pan_right")
def _pan_right(frames: int, width: int, height: int, fps: int) -> str:
    return _pan_horizontal(
        frames, width, height, fps,
        zoom=PAN_ZOOM_DEFAULT, divisor=PAN_DIVISOR_DEFAULT, sign="-",
    )


@_register("subtle_pan_left")
def _subtle_pan_left(frames: int, width: int, height: int, fps: int) -> str:
    return _pan_horizontal(
        frames, width, height, fps,
        zoom=PAN_ZOOM_DEFAULT, divisor=PAN_DIVISOR_SUBTLE, sign="+",
    )


@_register("subtle_pan_right")
def _subtle_pan_right(frames: int, width: int, height: int, fps: int) -> str:
    return _pan_horizontal(
        frames, width, height, fps,
        zoom=PAN_ZOOM_DEFAULT, divisor=PAN_DIVISOR_SUBTLE, sign="-",
    )


@_register("dramatic_pan_left")
def _dramatic_pan_left(frames: int, width: int, height: int, fps: int) -> str:
    return _pan_horizontal(
        frames, width, height, fps,
        zoom=PAN_ZOOM_DRAMATIC, divisor=PAN_DIVISOR_DRAMATIC, sign="+",
    )


@_register("dramatic_pan_right")
def _dramatic_pan_right(frames: int, width: int, height: int, fps: int) -> str:
    return _pan_horizontal(
        frames, width, height, fps,
        zoom=PAN_ZOOM_DRAMATIC, divisor=PAN_DIVISOR_DRAMATIC, sign="-",
    )


# ---------------------------------------------------------------------------
# Vertical pans
# ---------------------------------------------------------------------------

def _pan_vertical(
    frames: int,
    width: int,
    height: int,
    fps: int,
    *,
    zoom: float,
    divisor: int,
    sign: str,
) -> str:
    span = _motion_span(frames)
    return (
        f"zoompan=z='{zoom}':"
        f"x='iw/2-(iw/zoom/2)':"
        f"y='ih/2-(ih/zoom/2){sign}(ih/zoom/{divisor})*cos(PI*on/{span})':"
        f"{_common(frames, width, height, fps)}"
    )


@_register("pan_up")
def _pan_up(frames: int, width: int, height: int, fps: int) -> str:
    # y drifts from below centre to above centre (cos goes +→-)
    return _pan_vertical(
        frames, width, height, fps,
        zoom=PAN_ZOOM_DEFAULT, divisor=PAN_DIVISOR_DEFAULT, sign="+",
    )


@_register("pan_down")
def _pan_down(frames: int, width: int, height: int, fps: int) -> str:
    return _pan_vertical(
        frames, width, height, fps,
        zoom=PAN_ZOOM_DEFAULT, divisor=PAN_DIVISOR_DEFAULT, sign="-",
    )


@_register("subtle_pan_up")
def _subtle_pan_up(frames: int, width: int, height: int, fps: int) -> str:
    return _pan_vertical(
        frames, width, height, fps,
        zoom=PAN_ZOOM_DEFAULT, divisor=PAN_DIVISOR_SUBTLE, sign="+",
    )


@_register("dramatic_pan_up")
def _dramatic_pan_up(frames: int, width: int, height: int, fps: int) -> str:
    return _pan_vertical(
        frames, width, height, fps,
        zoom=PAN_ZOOM_DRAMATIC, divisor=PAN_DIVISOR_DRAMATIC, sign="+",
    )


@_register("subtle_pan_down")
def _subtle_pan_down(frames: int, width: int, height: int, fps: int) -> str:
    return _pan_vertical(
        frames, width, height, fps,
        zoom=PAN_ZOOM_DEFAULT, divisor=PAN_DIVISOR_SUBTLE, sign="-",
    )


@_register("dramatic_pan_down")
def _dramatic_pan_down(frames: int, width: int, height: int, fps: int) -> str:
    return _pan_vertical(
        frames, width, height, fps,
        zoom=PAN_ZOOM_DRAMATIC, divisor=PAN_DIVISOR_DRAMATIC, sign="-",
    )


def _pan_diagonal(
    frames: int,
    width: int,
    height: int,
    fps: int,
    *,
    x_sign: str,
    y_sign: str,
) -> str:
    span = _motion_span(frames)
    return (
        f"zoompan=z='{PAN_ZOOM_DRAMATIC}':"
        f"x='iw/2-(iw/zoom/2){x_sign}(iw/zoom/{PAN_DIVISOR_DEFAULT})*cos(PI*on/{span})':"
        f"y='ih/2-(ih/zoom/2){y_sign}(ih/zoom/{PAN_DIVISOR_DEFAULT})*cos(PI*on/{span})':"
        f"{_common(frames, width, height, fps)}"
    )


@_register("pan_up_left")
def _pan_up_left(frames: int, width: int, height: int, fps: int) -> str:
    return _pan_diagonal(frames, width, height, fps, x_sign="+", y_sign="+")


@_register("pan_up_right")
def _pan_up_right(frames: int, width: int, height: int, fps: int) -> str:
    return _pan_diagonal(frames, width, height, fps, x_sign="-", y_sign="+")


@_register("pan_down_left")
def _pan_down_left(frames: int, width: int, height: int, fps: int) -> str:
    return _pan_diagonal(frames, width, height, fps, x_sign="+", y_sign="-")


@_register("pan_down_right")
def _pan_down_right(frames: int, width: int, height: int, fps: int) -> str:
    return _pan_diagonal(frames, width, height, fps, x_sign="-", y_sign="-")


def _push_pan(
    frames: int,
    width: int,
    height: int,
    fps: int,
    *,
    x_sign: str = "",
    y_sign: str = "",
) -> str:
    span = _motion_span(frames)
    half = (ZOOM_SUBTLE - 1.0) / 2
    z = f"1+{half:.4f}*(1-cos(PI*on/{span}))"
    x_offset = (
        f"{x_sign}(iw/zoom/{PAN_DIVISOR_SUBTLE})*cos(PI*on/{span})"
        if x_sign else ""
    )
    y_offset = (
        f"{y_sign}(ih/zoom/{PAN_DIVISOR_SUBTLE})*cos(PI*on/{span})"
        if y_sign else ""
    )
    return (
        f"zoompan=z='{z}':"
        f"x='iw/2-(iw/zoom/2){x_offset}':"
        f"y='ih/2-(ih/zoom/2){y_offset}':"
        f"{_common(frames, width, height, fps)}"
    )


@_register("push_pan_left")
def _push_pan_left(frames: int, width: int, height: int, fps: int) -> str:
    return _push_pan(frames, width, height, fps, x_sign="+")


@_register("push_pan_right")
def _push_pan_right(frames: int, width: int, height: int, fps: int) -> str:
    return _push_pan(frames, width, height, fps, x_sign="-")


@_register("push_pan_up")
def _push_pan_up(frames: int, width: int, height: int, fps: int) -> str:
    return _push_pan(frames, width, height, fps, y_sign="+")


@_register("push_pan_down")
def _push_pan_down(frames: int, width: int, height: int, fps: int) -> str:
    return _push_pan(frames, width, height, fps, y_sign="-")


# ---------------------------------------------------------------------------
# Hold / settle variants — motion completes in HOLD_RATIO * N, then freezes
# ---------------------------------------------------------------------------

@_register("zoom_in_hold")
def _zoom_in_hold(frames: int, width: int, height: int, fps: int) -> str:
    motion_frames = _settle_frame(frames)
    half = (ZOOM_DEFAULT - 1.0) / 2  # 0.1
    # Before the cutoff, ease 1 → ZOOM_DEFAULT; after, hold at ZOOM_DEFAULT.
    z = (
        f"if(gt(on,{motion_frames}),"
        f"{ZOOM_DEFAULT},"
        f"1+{half:.4f}*(1-cos(PI*on/{motion_frames})))"
    )
    return (
        f"zoompan=z='{z}':"
        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"{_common(frames, width, height, fps)}"
    )


@_register("zoom_out_hold")
def _zoom_out_hold(frames: int, width: int, height: int, fps: int) -> str:
    motion_frames = _settle_frame(frames)
    half = (ZOOM_DEFAULT - 1.0) / 2  # 0.1
    # Before the cutoff, ease ZOOM_DEFAULT → 1; after, hold at 1.
    z = (
        f"if(gt(on,{motion_frames}),"
        f"1.0,"
        f"{ZOOM_DEFAULT}-{half:.4f}*(1-cos(PI*on/{motion_frames})))"
    )
    return (
        f"zoompan=z='{z}':"
        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"{_common(frames, width, height, fps)}"
    )


@_register("pan_left_settle")
def _pan_left_settle(frames: int, width: int, height: int, fps: int) -> str:
    motion_frames = _settle_frame(frames)
    # cos(PI*on/motion_frames) runs 1 → -1 over [0, motion_frames]; hold at -1.
    x_offset = (
        f"if(gt(on,{motion_frames}),-1,cos(PI*on/{motion_frames}))"
    )
    return (
        f"zoompan=z='{PAN_ZOOM_DEFAULT}':"
        f"x='iw/2-(iw/zoom/2)+(iw/zoom/{PAN_DIVISOR_DEFAULT})*{x_offset}':"
        f"y='ih/2-(ih/zoom/2)':"
        f"{_common(frames, width, height, fps)}"
    )


@_register("pan_right_settle")
def _pan_right_settle(frames: int, width: int, height: int, fps: int) -> str:
    motion_frames = _settle_frame(frames)
    x_offset = (
        f"if(gt(on,{motion_frames}),-1,cos(PI*on/{motion_frames}))"
    )
    return (
        f"zoompan=z='{PAN_ZOOM_DEFAULT}':"
        f"x='iw/2-(iw/zoom/2)-(iw/zoom/{PAN_DIVISOR_DEFAULT})*{x_offset}':"
        f"y='ih/2-(ih/zoom/2)':"
        f"{_common(frames, width, height, fps)}"
    )


# ---------------------------------------------------------------------------
# Static
# ---------------------------------------------------------------------------

@_register("hold")
def _hold(frames: int, width: int, height: int, fps: int) -> str:
    # No motion: zoom=1 means the source already fills the output frame, so the
    # top-left of the source at (0, 0) is the correct anchor.
    return (
        f"zoompan=z='1':x='0':y='0':"
        f"{_common(frames, width, height, fps)}"
    )
