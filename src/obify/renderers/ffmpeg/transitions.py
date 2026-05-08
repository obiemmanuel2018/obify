from __future__ import annotations

VALID_XFADE_TRANSITIONS = {"fade", "dissolve"}


def xfade_chunk(*, prev_label: str, next_input_label: str, out_label: str,
                transition: str, accumulator_dur: float,
                transition_dur: float) -> str:
    """Return a single xfade filter chunk that crossfades two video streams.

    `accumulator_dur` is the duration of `prev_label` so far. xfade `offset` is
    when the transition starts, measured from the start of the first input —
    that's `accumulator_dur - transition_dur`.
    """
    if transition not in VALID_XFADE_TRANSITIONS:
        raise ValueError(f"unsupported xfade transition: {transition!r}")
    offset = accumulator_dur - transition_dur
    return (
        f"{prev_label}{next_input_label}"
        f"xfade=transition={transition}:duration={transition_dur:g}:offset={offset:g}"
        f"{out_label}"
    )
