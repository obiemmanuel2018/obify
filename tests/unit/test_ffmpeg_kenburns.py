import pytest

from obify.renderers.ffmpeg.kenburns import kenburns_filter


@pytest.mark.parametrize("variant", ["slow_zoom_in", "slow_zoom_out", "pan_left", "pan_right"])
def test_kenburns_returns_zoompan_with_required_fields(variant):
    f = kenburns_filter(variant, frames=120, width=1920, height=1080, fps=30)
    assert f.startswith("zoompan=")
    # Single-frame input + d=<frames> = canonical zoompan-on-stills pattern
    assert "d=120:" in f
    assert "s=1920x1080" in f
    assert "fps=30" in f


def test_zoom_in_uses_cosine_ease_in_out():
    f = kenburns_filter("slow_zoom_in", frames=120, width=1920, height=1080, fps=30)
    # Cosine ease-in-out around `on/<frames>`
    assert "cos(PI*on/120)" in f
    # Half-amplitude of (1.2 - 1.0)/2 = 0.1
    assert "0.1000" in f


def test_zoom_out_inverts_cosine_curve():
    f = kenburns_filter("slow_zoom_out", frames=120, width=1920, height=1080, fps=30)
    assert "cos(PI*on/120)" in f
    # Starts at 1.2, descends
    assert "1.2-" in f


def test_pan_left_and_right_mirror_each_other():
    f_left = kenburns_filter("pan_left", frames=120, width=1920, height=1080, fps=30)
    f_right = kenburns_filter("pan_right", frames=120, width=1920, height=1080, fps=30)
    assert "x=" in f_left and "x=" in f_right
    assert "cos(PI*on/120)" in f_left
    assert "cos(PI*on/120)" in f_right
    # Sign of the cosine offset is flipped between the two
    assert "+(iw/zoom/" in f_left and "-(iw/zoom/" in f_right


def test_unknown_variant_raises():
    with pytest.raises(ValueError):
        kenburns_filter("spin", frames=10, width=100, height=100, fps=30)
