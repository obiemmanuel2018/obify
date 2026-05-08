from pathlib import Path

from obify.core.models import (
    AudioSettings, OutputSettings, Scene, SceneList, StillVisual,
)
from obify.renderers.ffmpeg.filtergraph import build_command


def _scene(idx: int, duration: float) -> Scene:
    return Scene(
        id=f"scene-{idx:02d}",
        start_sec=float(idx) * duration,
        duration_sec=duration,
        voiceover_path=Path(f"/abs/vo-{idx}.mp3"),
        visual=StillVisual(path=Path(f"/abs/img-{idx}.png"), ken_burns=None),
        transition_in=None if idx == 0 else "cut",
    )


def _scene_list(scenes):
    return SceneList(
        title="T", slug="t",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=scenes,
        audio=AudioSettings(music=None, voiceover_gain_db=0.0),
        intro=None, outro=None,
    )


def test_two_scene_cuts_only_command_shape():
    sl = _scene_list([_scene(0, 3.0), _scene(1, 2.0)])
    cmd = build_command(sl, Path("/out/v.mp4"))
    # binary first, output last
    assert cmd[0] == "ffmpeg"
    assert cmd[-1] == "/out/v.mp4"
    # one -loop input per still + one -i per voiceover
    assert cmd.count("-loop") == 2
    assert cmd.count("-i") == 4  # 2 stills + 2 VOs
    # filter_complex contains a video concat and an audio concat
    fc_idx = cmd.index("-filter_complex")
    fc = cmd[fc_idx + 1]
    assert "concat=n=2:v=1:a=0" in fc
    assert "concat=n=2:v=0:a=1" in fc
    # final maps
    assert "[vout]" in fc and "[aout]" in fc
    assert "-map" in cmd
    map_args = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-map"]
    assert "[vout]" in map_args
    assert "[aout]" in map_args


def test_still_inputs_have_loop_and_explicit_duration():
    sl = _scene_list([_scene(0, 3.5)])
    cmd = build_command(sl, Path("/out/v.mp4"))
    # Expect: -loop 1 -t 3.5 -i /abs/img-0.png
    i = cmd.index("/abs/img-0.png")
    assert cmd[i - 1] == "-i"
    assert cmd[i - 2] == "3.5"
    assert cmd[i - 3] == "-t"
    assert cmd[i - 4] == "1"
    assert cmd[i - 5] == "-loop"


def test_output_codec_and_framerate():
    sl = _scene_list([_scene(0, 1.0)])
    cmd = build_command(sl, Path("/out/v.mp4"))
    assert "libx264" in cmd
    assert "yuv420p" in cmd
    # framerate
    r_idx = cmd.index("-r")
    assert cmd[r_idx + 1] == "30"
    # explicit overall duration to guarantee output length
    t_idx = [i for i, a in enumerate(cmd) if a == "-t" and i > fc_endpoint(cmd)]
    # at least one -t after filter_complex applies to the OUTPUT
    assert t_idx, "expected output -t flag"


def fc_endpoint(cmd):
    idx = cmd.index("-filter_complex")
    return idx + 1
