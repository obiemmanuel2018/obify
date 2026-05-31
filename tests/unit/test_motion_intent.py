from obify.core.manifest import CameraSpec
from obify.generation.motion_intent import (
    depthflow_motion_intent,
    motion_intent_from_camera,
    motion_intent_from_ken_burns,
)


def test_motion_intent_maps_existing_ken_burns_variants():
    intent = motion_intent_from_ken_burns("dramatic_pan_right")

    assert intent is not None
    assert intent.to_params() == {
        "source": "ken_burns",
        "move": "pan",
        "direction": "right",
        "intensity": "dramatic",
        "anchor": "center",
        "settle_last_sec": 0.0,
        "zoom_scale": 1.2,
        "parallax_strength": 0.75,
    }


def test_motion_intent_maps_camera_before_preset():
    camera = CameraSpec(
        move="pull_back",
        intensity="normal",
        anchor="horizon",
        settle_last_sec=0.5,
    )

    intent = depthflow_motion_intent(camera=camera, preset="pan_right")

    assert intent.source == "camera"
    assert intent.move == "pull"
    assert intent.direction == "out"
    assert intent.intensity == "normal"
    assert intent.anchor == "horizon"
    assert intent.settle_last_sec == 0.5


def test_motion_intent_uses_subtle_push_default():
    intent = depthflow_motion_intent()

    assert intent.source == "default"
    assert intent.move == "push"
    assert intent.direction == "in"
    assert intent.intensity == "subtle"


def test_motion_intent_maps_camera_pan_anchor():
    intent = motion_intent_from_camera(
        CameraSpec(move="pan", intensity="subtle", anchor="object_right")
    )

    assert intent is not None
    assert intent.move == "pan"
    assert intent.direction == "right"
