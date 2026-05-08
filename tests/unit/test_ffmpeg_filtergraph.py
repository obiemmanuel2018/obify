import pytest
from pathlib import Path

from obify.core.models import (
    AudioSettings, IntroOutro, MotionVisual, MusicSettings, OutputSettings, Scene, SceneList, StillVisual, VisualClip,
)
from obify.renderers.ffmpeg.filtergraph import build_command


def _scene(idx: int, duration: float) -> Scene:
    return Scene(
        id=f"scene-{idx:02d}",
        start_sec=float(idx) * duration,
        duration_sec=duration,
        voiceover_path=Path(f"/abs/vo-{idx}.mp3"),
        visuals=[VisualClip(visual=StillVisual(path=Path(f"/abs/img-{idx}.png"), ken_burns=None), duration_sec=None)],
        transition_in=None if idx == 0 else "cut",
    )


def _scene_list(scenes):
    return SceneList(
        title="T", slug="t",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=scenes,
        audio=AudioSettings(music=[], voiceover_gain_db=0.0),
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


def _motion_scene(idx, duration, fit="loop"):
    return Scene(
        id=f"m-{idx}", start_sec=0.0, duration_sec=duration,
        voiceover_path=Path(f"/abs/vo-{idx}.mp3"),
        visuals=[VisualClip(visual=MotionVisual(path=Path(f"/abs/clip-{idx}.mp4"), fit=fit), duration_sec=None)],
        transition_in=None if idx == 0 else "cut",
    )


def test_motion_loop_input_uses_stream_loop():
    sl = _scene_list([_motion_scene(0, 4.0, fit="loop")])
    cmd = build_command(sl, Path("/out/v.mp4"))
    i = cmd.index("/abs/clip-0.mp4")
    assert cmd[i - 1] == "-i"
    # Expect: -stream_loop -1 -t 4 -i /abs/clip-0.mp4
    assert cmd[i - 2] == "4"
    assert cmd[i - 3] == "-t"
    assert cmd[i - 4] == "-1"
    assert cmd[i - 5] == "-stream_loop"


def test_motion_trim_input_just_uses_t():
    sl = _scene_list([_motion_scene(0, 4.0, fit="trim")])
    cmd = build_command(sl, Path("/out/v.mp4"))
    i = cmd.index("/abs/clip-0.mp4")
    assert cmd[i - 1] == "-i"
    assert cmd[i - 2] == "4"
    assert cmd[i - 3] == "-t"
    # No -stream_loop for trim
    assert "-stream_loop" not in cmd[: i - 1]


def test_motion_stretch_raises():
    sl = _scene_list([_motion_scene(0, 4.0, fit="stretch")])
    with pytest.raises(NotImplementedError):
        build_command(sl, Path("/out/v.mp4"))


def test_still_with_ken_burns_inserts_zoompan():
    scene = Scene(
        id="s0", start_sec=0.0, duration_sec=2.0,
        voiceover_path=Path("/abs/vo.mp3"),
        visuals=[VisualClip(visual=StillVisual(path=Path("/abs/img.png"), ken_burns="slow_zoom_in"), duration_sec=None)],
        transition_in=None,
    )
    sl = _scene_list([scene])
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "zoompan=" in fc
    # 2.0s @ 30fps = 60 frames
    assert "d=60" in fc


def test_video_chain_all_cuts_uses_concat_only():
    scenes = [_scene(0, 2.0), _scene(1, 1.0), _scene(2, 1.5)]
    sl = _scene_list(scenes)
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert fc.count("concat=n=2:v=1:a=0") == 2  # one per join
    assert "xfade" not in fc


def test_video_chain_mixed_transitions():
    # s0 cut, s1 fade-in, s2 cut, s3 dissolve-in
    scenes = [
        _scene(0, 2.0),
        Scene(id="s1", start_sec=2.0, duration_sec=1.0,
              voiceover_path=Path("/abs/vo-1.mp3"),
              visuals=[VisualClip(visual=StillVisual(path=Path("/abs/img-1.png"), ken_burns=None), duration_sec=None)],
              transition_in="fade"),
        _scene(2, 1.5),
        Scene(id="s3", start_sec=4.5, duration_sec=2.0,
              voiceover_path=Path("/abs/vo-3.mp3"),
              visuals=[VisualClip(visual=StillVisual(path=Path("/abs/img-3.png"), ken_burns=None), duration_sec=None)],
              transition_in="dissolve"),
    ]
    sl = _scene_list(scenes)
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "transition=fade" in fc
    assert "transition=dissolve" in fc
    assert fc.count("concat=n=2:v=1:a=0") == 1  # the single cut between s2 and s1+xfade-output


def test_voiceover_gain_applied_when_nonzero():
    scenes = [_scene(0, 1.0)]
    sl = SceneList(
        title="T", slug="t",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=scenes,
        audio=AudioSettings(music=[], voiceover_gain_db=3.0),
        intro=None, outro=None,
    )
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "volume=3dB" in fc


def test_voiceover_gain_skipped_when_zero():
    sl = _scene_list([_scene(0, 1.0)])
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "volume=0dB" not in fc
    assert "volume=" not in fc  # nothing else uses volume yet


def test_music_input_added_and_amixed():
    scenes = [_scene(0, 5.0)]
    sl = SceneList(
        title="T", slug="t",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=scenes,
        audio=AudioSettings(
            music=[MusicSettings(path=Path("/abs/bed.mp3"), volume_db=-12,
                                 fade_in_sec=1.0, fade_out_sec=2.0)],
            voiceover_gain_db=0.0,
        ),
        intro=None, outro=None,
    )
    cmd = build_command(sl, Path("/out/v.mp4"))
    # music input present
    assert "/abs/bed.mp3" in cmd
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "amix=inputs=2" in fc
    assert "volume=-12dB" in fc
    assert "afade=t=in:st=0:d=1" in fc
    assert "afade=t=out:st=3:d=2" in fc  # 5 - 2 = 3


def test_intro_and_outro_added_as_pseudo_scenes(monkeypatch):
    monkeypatch.setattr(
        "obify.renderers.ffmpeg.filtergraph._silent_audio",
        lambda: Path("/abs/silent.mp3"),
    )
    scenes = [_scene(0, 4.0)]
    sl = SceneList(
        title="T", slug="t",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=scenes,
        audio=AudioSettings(music=[], voiceover_gain_db=0.0),
        intro=IntroOutro(visual_path=Path("/abs/intro.png"),
                         duration_sec=2.0, voiceover_path=None),
        outro=IntroOutro(visual_path=Path("/abs/outro.png"),
                         duration_sec=3.0, voiceover_path=None),
    )
    cmd = build_command(sl, Path("/out/v.mp4"))
    # 3 video inputs total: intro + scene + outro
    assert "/abs/intro.png" in cmd
    assert "/abs/outro.png" in cmd
    fc = cmd[cmd.index("-filter_complex") + 1]
    # 3 video labels [v0] [v1] [v2]
    assert "[v0]" in fc and "[v1]" in fc and "[v2]" in fc
    # total duration = 2 + 4 + 3 = 9
    t_idx = [i for i, a in enumerate(cmd) if a == "-t"]
    # last -t is the output duration
    assert cmd[t_idx[-1] + 1] == "9"


def test_unsupported_codec_raises_clear_error():
    sl = SceneList(
        title="T", slug="t",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h265"),
        scenes=[_scene(0, 1.0)],
        audio=AudioSettings(music=[], voiceover_gain_db=0.0),
        intro=None, outro=None,
    )
    with pytest.raises(NotImplementedError, match="h265"):
        build_command(sl, Path("/out/v.mp4"))
