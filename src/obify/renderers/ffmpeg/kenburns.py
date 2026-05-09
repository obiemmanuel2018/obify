from __future__ import annotations

DEFAULT_ZOOM_END = 1.2  # 20% zoom over duration
PAN_ZOOM = 1.1          # slight zoom during pans so there's room to move
PAN_RANGE_DIVISOR = 8   # half-amplitude as iw/zoom/N — smaller N = wider pan


def kenburns_filter(variant: str, *, frames: int, width: int, height: int, fps: int) -> str:
    """Return a `zoompan=...` filter expression for the given Ken Burns variant.

    Designed to be fed a SINGLE input frame (not a looped still). zoompan with
    `d=<frames>` produces all <frames> output frames from that one input frame
    in a single cycle, which is the canonical zoompan-on-stills pattern and
    gives the smoothest motion this filter is capable of.

    All curves use cosine ease-in-out. With `t = on/<frames>` running 0→1:
        ease(t) = 0.5 * (1 - cos(PI * t))     # 0 at start, 1 at end, S-shape

    For zoom (start→end):
        zoom = start + (end - start) * ease(t)

    For pan (centred at midpoint, drifting from -A/2 to +A/2 with the same ease):
        offset = (A/2) * (2*ease(t) - 1) = -(A/2) * cos(PI * t)
        x = centre + offset
    """
    common = f"d={frames}:s={width}x{height}:fps={fps}"

    if variant == "slow_zoom_in":
        # 1.0 → DEFAULT_ZOOM_END
        half = (DEFAULT_ZOOM_END - 1.0) / 2  # 0.1
        z = f"1+{half:.4f}*(1-cos(PI*on/{frames}))"
        return (f"zoompan=z='{z}':"
                f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                f"{common}")

    if variant == "slow_zoom_out":
        # DEFAULT_ZOOM_END → 1.0
        half = (DEFAULT_ZOOM_END - 1.0) / 2
        z = f"{DEFAULT_ZOOM_END}-{half:.4f}*(1-cos(PI*on/{frames}))"
        return (f"zoompan=z='{z}':"
                f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                f"{common}")

    if variant == "pan_left":
        # x drifts from right of centre to left of centre with ease-in-out.
        # Half-amplitude is iw/zoom/PAN_RANGE_DIVISOR.
        return (f"zoompan=z='{PAN_ZOOM}':"
                f"x='iw/2-(iw/zoom/2)+(iw/zoom/{PAN_RANGE_DIVISOR})*cos(PI*on/{frames})':"
                f"y='ih/2-(ih/zoom/2)':"
                f"{common}")

    if variant == "pan_right":
        # Mirror of pan_left: x drifts from left of centre to right of centre.
        return (f"zoompan=z='{PAN_ZOOM}':"
                f"x='iw/2-(iw/zoom/2)-(iw/zoom/{PAN_RANGE_DIVISOR})*cos(PI*on/{frames})':"
                f"y='ih/2-(ih/zoom/2)':"
                f"{common}")

    raise ValueError(f"unknown ken_burns variant: {variant!r}")
