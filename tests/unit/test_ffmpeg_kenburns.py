import pytest

from obify.renderers.ffmpeg.kenburns import kenburns_filter


@pytest.mark.parametrize("variant", ["slow_zoom_in", "slow_zoom_out", "pan_left", "pan_right"])
def test_kenburns_returns_zoompan_with_required_fields(variant):
    f = kenburns_filter(variant, frames=120, width=1920, height=1080, fps=30)
    assert f.startswith("zoompan=")
    # `d=1` is the canonical zoompan-on-stills pattern (not d=<frames>); the
    # frame count drives the zoom expression instead.
    assert "d=1:" in f or "d=1:s" in f
    assert "s=1920x1080" in f
    assert "fps=30" in f


def test_zoom_in_increments_zoom_with_frame():
    f = kenburns_filter("slow_zoom_in", frames=120, width=1920, height=1080, fps=30)
    # zoom_in expression depends on the global output frame counter `on`,
    # scaled by total frame count
    assert "*on/120" in f


def test_pan_uses_x_or_y_motion():
    f_left = kenburns_filter("pan_left", frames=120, width=1920, height=1080, fps=30)
    f_right = kenburns_filter("pan_right", frames=120, width=1920, height=1080, fps=30)
    assert "x=" in f_left and "x=" in f_right
    # left and right move in opposite directions, so the expressions differ
    assert f_left != f_right


def test_unknown_variant_raises():
    with pytest.raises(ValueError):
        kenburns_filter("spin", frames=10, width=100, height=100, fps=30)
