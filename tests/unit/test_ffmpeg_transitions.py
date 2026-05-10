import pytest

from obify.renderers.ffmpeg.transitions import xfade_chunk


def test_xfade_fade():
    chunk = xfade_chunk(prev_label="[vacc]", next_input_label="[v1]",
                        out_label="[vstep1]", transition="fade",
                        accumulator_dur=3.0, transition_dur=0.5)
    assert chunk == "[vacc][v1]xfade=transition=fade:duration=0.5:offset=2.5[vstep1]"


def test_xfade_dissolve():
    chunk = xfade_chunk(prev_label="[vacc]", next_input_label="[v2]",
                        out_label="[vstep2]", transition="dissolve",
                        accumulator_dur=4.5, transition_dur=0.5)
    assert chunk == "[vacc][v2]xfade=transition=dissolve:duration=0.5:offset=4[vstep2]"


def test_xfade_maps_manifest_transition_names():
    chunk = xfade_chunk(prev_label="[vacc]", next_input_label="[v2]",
                        out_label="[vstep2]", transition="wipe_right",
                        accumulator_dur=4.5, transition_dur=0.5)
    assert chunk == "[vacc][v2]xfade=transition=wiperight:duration=0.5:offset=4[vstep2]"


def test_unknown_transition_raises():
    with pytest.raises(ValueError):
        xfade_chunk(prev_label="[v0]", next_input_label="[v1]",
                    out_label="[v2]", transition="iris",
                    accumulator_dur=1.0, transition_dur=0.5)
