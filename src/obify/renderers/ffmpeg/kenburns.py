from __future__ import annotations

DEFAULT_ZOOM_END = 1.2  # 20% zoom over duration


def kenburns_filter(variant: str, *, frames: int, width: int, height: int) -> str:
    """Return a `zoompan=...` filter expression for the given Ken Burns variant.

    The `on` variable is the current output frame number; `d` is total frames.
    Zoom of 1.0 = no zoom. Pan distance is in source pixels per scene.
    """
    if variant == "slow_zoom_in":
        # Linear zoom from 1.0 -> DEFAULT_ZOOM_END across the scene.
        z = f"1+{(DEFAULT_ZOOM_END - 1.0):.4f}*on/{frames}"
        return (f"zoompan=z='{z}':"
                f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                f"d={frames}:s={width}x{height}")
    if variant == "slow_zoom_out":
        z = f"{DEFAULT_ZOOM_END}-{(DEFAULT_ZOOM_END - 1.0):.4f}*on/{frames}"
        return (f"zoompan=z='{z}':"
                f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                f"d={frames}:s={width}x{height}")
    if variant == "pan_left":
        # Slight zoom (1.1) so there's room to pan; x decreases over time.
        return (f"zoompan=z='1.1':"
                f"x='iw/2-(iw/zoom/2)+(iw/zoom/4)*(1-on/{frames})':"
                f"y='ih/2-(ih/zoom/2)':"
                f"d={frames}:s={width}x{height}")
    if variant == "pan_right":
        return (f"zoompan=z='1.1':"
                f"x='iw/2-(iw/zoom/2)-(iw/zoom/4)*(1-on/{frames})':"
                f"y='ih/2-(ih/zoom/2)':"
                f"d={frames}:s={width}x{height}")
    raise ValueError(f"unknown ken_burns variant: {variant!r}")
