import pytest

from obify.core.models import KEN_BURNS_VARIANTS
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
    # Cosine ease-in-out reaches the final value on the last output frame.
    assert "cos(PI*on/119)" in f
    # Half-amplitude of (1.2 - 1.0)/2 = 0.1
    assert "0.1000" in f


def test_zoom_out_inverts_cosine_curve():
    f = kenburns_filter("slow_zoom_out", frames=120, width=1920, height=1080, fps=30)
    assert "cos(PI*on/119)" in f
    # Starts at 1.2, descends
    assert "1.2-" in f


def test_pan_left_and_right_mirror_each_other():
    f_left = kenburns_filter("pan_left", frames=120, width=1920, height=1080, fps=30)
    f_right = kenburns_filter("pan_right", frames=120, width=1920, height=1080, fps=30)
    assert "x=" in f_left and "x=" in f_right
    assert "cos(PI*on/119)" in f_left
    assert "cos(PI*on/119)" in f_right
    # Sign of the cosine offset is flipped between the two
    assert "+(iw/zoom/" in f_left and "-(iw/zoom/" in f_right


def test_unknown_variant_raises():
    with pytest.raises(ValueError):
        kenburns_filter("spin", frames=10, width=100, height=100, fps=30)


def test_invalid_geometry_raises():
    with pytest.raises(ValueError):
        kenburns_filter("slow_zoom_in", frames=0, width=100, height=100, fps=30)
    with pytest.raises(ValueError):
        kenburns_filter("slow_zoom_in", frames=10, width=0, height=100, fps=30)
    with pytest.raises(ValueError):
        kenburns_filter("slow_zoom_in", frames=10, width=100, height=100, fps=0)


# ---------------------------------------------------------------------------
# Expanded preset library (19 variants)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("variant", KEN_BURNS_VARIANTS)
def test_all_variants_return_valid_zoompan(variant):
    """Every registered variant produces a zoompan filter with the required fields."""
    f = kenburns_filter(variant, frames=120, width=1920, height=1080, fps=30)
    assert f.startswith("zoompan=")
    assert "d=120:" in f
    assert "s=1920x1080" in f
    assert "fps=30" in f


def test_subtle_zoom_in_uses_smaller_amplitude():
    f = kenburns_filter("subtle_zoom_in", frames=120, width=1920, height=1080, fps=30)
    # half-amplitude = (1.08 - 1.0)/2 = 0.04
    assert "0.0400" in f


def test_dramatic_zoom_in_uses_larger_amplitude():
    f = kenburns_filter("dramatic_zoom_in", frames=120, width=1920, height=1080, fps=30)
    # half-amplitude = (1.35 - 1.0)/2 = 0.175
    assert "0.1750" in f


def test_zoom_in_hold_uses_if_clamp():
    f = kenburns_filter("zoom_in_hold", frames=100, width=1920, height=1080, fps=30)
    # The 'if(gt(on, ...))' clamp branches between hold value and motion formula
    assert "if(gt(on" in f


@pytest.mark.parametrize("variant", ["zoom_in_hold", "zoom_out_hold", "pan_left_settle", "pan_right_settle"])
def test_hold_and_settle_variants_are_valid_for_one_frame(variant):
    f = kenburns_filter(variant, frames=1, width=1920, height=1080, fps=30)
    assert "/0" not in f
    assert "d=1:" in f


def test_pan_up_pans_y_axis():
    f = kenburns_filter("pan_up", frames=120, width=1920, height=1080, fps=30)
    # y is the moving axis with cosine; x is centered constant
    assert "y='ih/2-(ih/zoom/2)+" in f or "y='ih/2-(ih/zoom/2) +" in f
    # x is centered
    assert "x='iw/2-(iw/zoom/2)'" in f


def test_pan_down_inverts_pan_up():
    f_up = kenburns_filter("pan_up", frames=120, width=1920, height=1080, fps=30)
    f_down = kenburns_filter("pan_down", frames=120, width=1920, height=1080, fps=30)
    assert ("+(ih/zoom/" in f_up) != ("+(ih/zoom/" in f_down)  # one has +, one has -


def test_hold_has_no_motion():
    f = kenburns_filter("hold", frames=60, width=1920, height=1080, fps=30)
    # No cosine in hold's filter
    assert "cos" not in f
    # Zoom is 1.0
    assert "z='1'" in f or "z='1.0'" in f or "z=1:" in f


def test_dramatic_pan_left_uses_larger_pan_range():
    f_normal = kenburns_filter("pan_left", frames=120, width=1920, height=1080, fps=30)
    f_dramatic = kenburns_filter("dramatic_pan_left", frames=120, width=1920, height=1080, fps=30)
    # divisor is in the filter — normal=8, dramatic=4
    assert "iw/zoom/8" in f_normal
    assert "iw/zoom/4" in f_dramatic
