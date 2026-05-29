from __future__ import annotations

VALID_XFADE_TRANSITIONS = {
    "fade",
    "dissolve",
    "wipe_left",
    "wipe_right",
    "slide_left",
    "slide_right",
}

_XFADE_MAP = {
    "fade": "fade",
    "dissolve": "dissolve",
    "wipe_left": "wipeleft",
    "wipe_right": "wiperight",
    "slide_left": "slideleft",
    "slide_right": "slideright",
}


def ffmpeg_xfade_transition(transition: str) -> str:
    if transition not in VALID_XFADE_TRANSITIONS:
        raise ValueError(f"unsupported xfade transition: {transition!r}")
    return _XFADE_MAP[transition]


def xfade_chunk(*, prev_label: str, next_input_label: str, out_label: str,
                transition: str, accumulator_dur: float,
                transition_dur: float) -> str:
    """Return a single xfade filter chunk that crossfades two video streams.

    `accumulator_dur` is the duration of `prev_label` so far. xfade `offset` is
    when the transition starts, measured from the start of the first input —
    that's `accumulator_dur - transition_dur`.
    """
    offset = accumulator_dur - transition_dur
    ffmpeg_transition = ffmpeg_xfade_transition(transition)
    return (
        f"{prev_label}{next_input_label}"
        f"xfade=transition={ffmpeg_transition}:duration={transition_dur:g}:offset={offset:g}"
        f"{out_label}"
    )
