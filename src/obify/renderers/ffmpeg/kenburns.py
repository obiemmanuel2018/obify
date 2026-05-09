from __future__ import annotations

DEFAULT_ZOOM_END = 1.2  # 20% zoom over duration


def kenburns_filter(variant: str, *, frames: int, width: int, height: int, fps: int) -> str:
    """Return a `zoompan=...` filter expression for the given Ken Burns variant.

    The standard zoompan-on-stills pattern is:
      - `d=1`            one output frame per input frame
      - `fps=<R>`        pin output framerate to the timeline (default is 25)
      - z expression     uses `on` (global output frame counter), divided by
                         the total frame count, to drive the zoom curve

    The naive "d=<frames>" form is wrong: `d` means *output frames per input
    frame*, so when the input is a still looped to N frames, you get N×d
    output frames at zoompan's default 25 fps — many minutes of stuttering
    zoom for what should be a few seconds.
    """
    common = (
        f"d=1:s={width}x{height}:fps={fps}"
    )
    if variant == "slow_zoom_in":
        z = f"1+{(DEFAULT_ZOOM_END - 1.0):.4f}*on/{frames}"
        return (f"zoompan=z='{z}':"
                f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                f"{common}")
    if variant == "slow_zoom_out":
        z = f"{DEFAULT_ZOOM_END}-{(DEFAULT_ZOOM_END - 1.0):.4f}*on/{frames}"
        return (f"zoompan=z='{z}':"
                f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                f"{common}")
    if variant == "pan_left":
        # Slight zoom (1.1) so there's room to pan; x decreases over time.
        return (f"zoompan=z='1.1':"
                f"x='iw/2-(iw/zoom/2)+(iw/zoom/4)*(1-on/{frames})':"
                f"y='ih/2-(ih/zoom/2)':"
                f"{common}")
    if variant == "pan_right":
        return (f"zoompan=z='1.1':"
                f"x='iw/2-(iw/zoom/2)-(iw/zoom/4)*(1-on/{frames})':"
                f"y='ih/2-(ih/zoom/2)':"
                f"{common}")
    raise ValueError(f"unknown ken_burns variant: {variant!r}")
