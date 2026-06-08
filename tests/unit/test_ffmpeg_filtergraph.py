import pytest
from pathlib import Path

from obify.core.models import (
    AmbienceSettings, AudioSettings, CameraSettings, EditSettings, GradeSettings, IntroOutro,
    MotionVisual, MusicSettings, OutputSettings, Scene, SceneList, SoundEffectSettings,
    StillVisual, TextOverlay, VideoVisual, VisualClip, VoiceoverCleanupSettings,
)
from obify.renderers.ffmpeg.filtergraph import (
    build_chunked_stitch_command,
    build_command,
    build_scene_video_command,
    should_render_chunked,
)


def _scene(idx: int, duration: float) -> Scene:
    return Scene(
        id=f"scene-{idx:02d}",
        start_sec=float(idx) * duration,
        duration_sec=duration,
        voiceover_path=Path(f"/abs/vo-{idx}.mp3"),
        visuals=[VisualClip(visual=StillVisual(path=Path(f"/abs/img-{idx}.png"), ken_burns=None), duration_sec=None)],
        transition_in=None if idx == 0 else "cut",
    )


def _scene_at(idx: int, start: float, duration: float) -> Scene:
    scene = _scene(idx, duration)
    return Scene(
        id=scene.id,
        start_sec=start,
        duration_sec=scene.duration_sec,
        voiceover_path=scene.voiceover_path,
        visuals=scene.visuals,
        transition_in=scene.transition_in,
        text_overlays=scene.text_overlays,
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
    # Inter-scene chain produces [vout]/[aout]; final master pass labels them
    # [vout_master]/[aout_master] (final polish + fades) before mapping.
    assert "[vout]" in fc and "[aout]" in fc
    assert "-map" in cmd
    map_args = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-map"]
    assert "[vout_master]" in map_args
    assert "[aout_master]" in map_args


def test_voiceover_cleanup_filters_each_voiceover_before_concat():
    sl = SceneList(
        title="T", slug="t",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=[_scene(0, 3.0), _scene(1, 2.0)],
        audio=AudioSettings(
            music=[],
            voiceover_gain_db=0.0,
            voiceover_cleanup=VoiceoverCleanupSettings(
                enabled=True,
                highpass_hz=90,
                noise_floor_db=-22,
            ),
        ),
        intro=None, outro=None,
    )
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "[2:a]highpass=f=90,afftdn=nf=-22[vo_clean_0]" in fc
    assert "[3:a]highpass=f=90,afftdn=nf=-22[vo_clean_1]" in fc
    assert "[vo_clean_0][vo_clean_1]concat=n=2:v=0:a=1[aout]" in fc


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


def test_still_cover_fit_crops_to_fill_frame():
    sl = _scene_list([_scene(0, 3.5)])
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "force_original_aspect_ratio=increase" in fc
    assert "crop=1920:1080" in fc


def test_still_contain_fit_pads_inside_frame():
    scene = Scene(
        id="s0", start_sec=0.0, duration_sec=3.0,
        voiceover_path=Path("/abs/vo.mp3"),
        visuals=[VisualClip(
            visual=StillVisual(path=Path("/abs/img.png"), ken_burns=None, fit="contain"),
            duration_sec=None,
        )],
        transition_in=None,
    )
    sl = _scene_list([scene])
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "force_original_aspect_ratio=decrease" in fc
    assert "pad=1920:1080" in fc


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


def _video_scene(idx, duration, fit="trim"):
    return Scene(
        id=f"v-{idx}", start_sec=0.0, duration_sec=duration,
        voiceover_path=Path(f"/abs/vo-{idx}.mp3"),
        visuals=[VisualClip(visual=VideoVisual(path=Path(f"/abs/video-{idx}.mp4"), fit=fit), duration_sec=None)],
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
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert cmd[i - 1] == "-i"
    assert cmd[i - 2] == "4"
    assert cmd[i - 3] == "-t"
    # No -stream_loop for trim
    assert "-stream_loop" not in cmd[: i - 1]
    assert "tpad=stop_mode=clone:stop_duration=4,trim=duration=4" in fc


def test_video_trim_input_uses_t_and_exports_finite_source():
    sl = _scene_list([_video_scene(0, 4.0, fit="trim")])
    cmd = build_command(sl, Path("/out/v.mp4"))
    i = cmd.index("/abs/video-0.mp4")
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert cmd[i - 1] == "-i"
    assert cmd[i - 2] == "4"
    assert cmd[i - 3] == "-t"
    assert "-stream_loop" not in cmd[: i - 1]
    assert "tpad=stop_mode=clone:stop_duration=4,trim=duration=4" in fc


def test_video_loop_input_uses_stream_loop():
    sl = _scene_list([_video_scene(0, 4.0, fit="loop")])
    cmd = build_command(sl, Path("/out/v.mp4"))
    i = cmd.index("/abs/video-0.mp4")
    assert cmd[i - 1] == "-i"
    assert cmd[i - 2] == "4"
    assert cmd[i - 3] == "-t"
    assert cmd[i - 4] == "-1"
    assert cmd[i - 5] == "-stream_loop"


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
    # 2.0s @ 30fps = 60 frames; denominator is last output frame index
    # so the movement reaches the intended endpoint.
    assert "cos(PI*on/59)" in fc
    assert "d=60:" in fc


def test_camera_locked_maps_to_hold_motion():
    scene = Scene(
        id="s0", start_sec=0.0, duration_sec=2.0,
        voiceover_path=Path("/abs/vo.mp3"),
        visuals=[VisualClip(
            visual=StillVisual(path=Path("/abs/img.png"), ken_burns=None),
            duration_sec=None,
            camera=CameraSettings(move="locked"),
        )],
        transition_in=None,
    )
    sl = _scene_list([scene])
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]

    assert "zoompan=z='1':x='0':y='0'" in fc
    assert "-loop" not in cmd[:cmd.index("/abs/img.png")]


def test_clip_grade_adds_per_clip_color_filters():
    scene = Scene(
        id="s0", start_sec=0.0, duration_sec=2.0,
        voiceover_path=Path("/abs/vo.mp3"),
        visuals=[VisualClip(
            visual=StillVisual(path=Path("/abs/img.png"), ken_burns=None),
            duration_sec=None,
            grade=GradeSettings(
                temperature="warm",
                contrast="soft",
                saturation="restrained",
                vignette="subtle",
                grain="fine",
            ),
        )],
        transition_in=None,
    )
    sl = _scene_list([scene])
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]

    assert "eq=contrast=0.96:saturation=0.88:brightness=0.01" in fc
    assert "colorbalance=rs=0.04:gs=0.01:bs=-0.03" in fc
    assert "vignette=PI/7" in fc
    assert "noise=alls=4:allf=t" in fc


def test_camera_anchor_varies_pan_direction():
    scene = Scene(
        id="s0", start_sec=0.0, duration_sec=4.0,
        voiceover_path=Path("/abs/vo.mp3"),
        visuals=[
            VisualClip(
                visual=StillVisual(path=Path("/abs/face.png"), ken_burns=None),
                duration_sec=2.0,
                camera=CameraSettings(move="pan", anchor="face_left_third"),
            ),
            VisualClip(
                visual=StillVisual(path=Path("/abs/object.png"), ken_burns=None),
                duration_sec=2.0,
                camera=CameraSettings(move="pan", anchor="object_right"),
            ),
        ],
        transition_in=None,
    )
    sl = _scene_list([scene])
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]

    assert "+(iw/zoom/16)*cos" in fc
    assert "-(iw/zoom/16)*cos" in fc


def test_within_scene_transition_uses_clip_edit_grammar():
    scene = Scene(
        id="s0", start_sec=0.0, duration_sec=6.0,
        voiceover_path=Path("/abs/vo.mp3"),
        visuals=[
            VisualClip(
                visual=StillVisual(path=Path("/abs/a.png"), ken_burns=None),
                duration_sec=2.0,
                shot_type="closeup",
            ),
            VisualClip(
                visual=StillVisual(path=Path("/abs/b.png"), ken_burns=None),
                duration_sec=2.0,
                shot_type="detail",
                edit=EditSettings(cut_style="picture_first"),
            ),
            VisualClip(
                visual=StillVisual(path=Path("/abs/c.png"), ken_burns=None),
                duration_sec=2.0,
                edit=EditSettings(cut_style="hard"),
            ),
        ],
        transition_in=None,
    )
    sl = _scene_list([scene])
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]

    assert "xfade=transition=wipeleft:duration=0.3:offset=1.85" in fc
    assert fc.count("concat=n=2:v=1:a=0") == 1


def test_large_ken_burns_episode_uses_chunked_rendering():
    scenes = [
        Scene(
            id=f"s{i}", start_sec=float(i), duration_sec=1.0,
            voiceover_path=Path(f"/abs/vo-{i}.mp3"),
            visuals=[
                VisualClip(
                    visual=StillVisual(
                        path=Path(f"/abs/img-{i}.png"),
                        ken_burns="subtle_zoom_in",
                    ),
                    duration_sec=None,
                )
            ],
            transition_in=None if i == 0 else "cut",
        )
        for i in range(40)
    ]
    sl = _scene_list(scenes)

    assert should_render_chunked(sl)


def test_x264_command_keeps_slow_preset():
    sl = _scene_list([_scene(0, 1.0)])
    cmd = build_command(sl, Path("/out/v.mp4"))

    assert cmd[cmd.index("-preset") + 1] == "slow"
    assert "-crf" not in cmd
    assert cmd[cmd.index("-b:v") + 1] == "3500k"
    assert cmd[cmd.index("-profile:v") + 1] == "high"
    assert cmd[cmd.index("-level") + 1] == "4.1"
    assert cmd[cmd.index("-x264-params") + 1] == "keyint=90:min-keyint=30:scenecut=40"


def test_render_quality_master_uses_slower_profile_and_higher_audio_bitrate():
    scene = _scene(0, 1.0)
    sl = SceneList(
        title="T", slug="t",
        output=OutputSettings(
            width=1920,
            height=1080,
            framerate=30,
            codec="h264",
            render_quality="master",
        ),
        scenes=[scene],
        audio=AudioSettings(music=[], voiceover_gain_db=0.0),
        intro=None, outro=None,
    )

    cmd = build_command(sl, Path("/out/v.mp4"))

    assert cmd[cmd.index("-preset") + 1] == "slower"
    assert "-crf" not in cmd
    assert cmd[cmd.index("-b:v") + 1] == "5000k"
    assert cmd[cmd.index("-b:a") + 1] == "256k"


def test_render_quality_draft_uses_fast_preview_profile():
    scene = _scene(0, 1.0)
    sl = SceneList(
        title="T", slug="t",
        output=OutputSettings(
            width=1920,
            height=1080,
            framerate=30,
            codec="h264",
            render_quality="draft",
        ),
        scenes=[scene],
        audio=AudioSettings(music=[], voiceover_gain_db=0.0),
        intro=None, outro=None,
    )

    cmd = build_command(sl, Path("/out/v.mp4"))

    assert cmd[cmd.index("-preset") + 1] == "veryfast"
    assert cmd[cmd.index("-crf") + 1] == "23"
    assert "-b:v" not in cmd
    assert "-minrate" not in cmd
    assert cmd[cmd.index("-b:a") + 1] == "160k"


def test_scene_video_chunk_keeps_standard_ken_burns_canvas():
    scene = Scene(
        id="s0", start_sec=0.0, duration_sec=2.0,
        voiceover_path=Path("/abs/vo.mp3"),
        visuals=[
            VisualClip(
                visual=StillVisual(path=Path("/abs/img.png"), ken_burns="subtle_zoom_in"),
                duration_sec=None,
            )
        ],
        transition_in=None,
    )

    cmd = build_scene_video_command(
        scene,
        OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        Path("/out/chunk.mp4"),
    )
    fc = cmd[cmd.index("-filter_complex") + 1]

    assert "scale=3360:1890:force_original_aspect_ratio=increase" in fc
    assert "-an" in cmd


def test_scene_video_chunk_uses_low_memory_encoder_settings():
    scene = _scene(0, 2.0)

    cmd = build_scene_video_command(
        scene,
        OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        Path("/out/chunk.mp4"),
    )

    assert cmd[cmd.index("-c:v") + 1] == "mpeg4"
    assert cmd[cmd.index("-q:v") + 1] == "2"
    assert "-preset" not in cmd
    assert "-crf" not in cmd
    assert "-x264-params" not in cmd


def test_scene_video_chunk_skips_faststart_for_non_mp4_container():
    scene = _scene(0, 2.0)

    cmd = build_scene_video_command(
        scene,
        OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        Path("/out/chunk.mkv"),
    )

    assert "-movflags" not in cmd


def test_scene_video_chunk_uses_larger_canvas_for_premium_ken_burns():
    scene = Scene(
        id="s0", start_sec=0.0, duration_sec=2.0,
        voiceover_path=Path("/abs/vo.mp3"),
        visuals=[
            VisualClip(
                visual=StillVisual(path=Path("/abs/img.png"), ken_burns="subtle_zoom_in"),
                duration_sec=None,
            )
        ],
        transition_in=None,
    )

    cmd = build_scene_video_command(
        scene,
        OutputSettings(
            width=1920,
            height=1080,
            framerate=30,
            codec="h264",
            ken_burns_quality="premium",
        ),
        Path("/out/chunk.mp4"),
    )
    fc = cmd[cmd.index("-filter_complex") + 1]

    assert "scale=4800:2700:force_original_aspect_ratio=increase" in fc


def test_premium_ken_burns_quality_chunks_earlier():
    scenes = [_scene(i, 1.0) for i in range(6)]
    sl = SceneList(
        title="T", slug="t",
        output=OutputSettings(
            width=1920,
            height=1080,
            framerate=30,
            codec="h264",
            ken_burns_quality="premium",
        ),
        scenes=scenes,
        audio=AudioSettings(music=[], voiceover_gain_db=0.0),
        intro=None, outro=None,
    )

    assert should_render_chunked(sl)


def test_chunked_stitch_command_uses_scene_videos_and_original_audio():
    sl = _scene_list([_scene(0, 2.0), _scene_at(1, 2.0, 3.0)])
    cmd = build_chunked_stitch_command(
        sl,
        [Path("/tmp/scene0.mp4"), Path("/tmp/scene1.mp4")],
        Path("/out/v.mp4"),
    )
    fc = cmd[cmd.index("-filter_complex") + 1]

    assert "/tmp/scene0.mp4" in cmd
    assert "/tmp/scene1.mp4" in cmd
    assert "/abs/vo-0.mp3" in cmd
    assert "/abs/vo-1.mp3" in cmd
    assert "concat=n=2:v=1:a=0" in fc
    assert "concat=n=2:v=0:a=1" in fc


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
    assert "duration=0.3" in fc
    assert fc.count("concat=n=2:v=1:a=0") == 1  # the single cut between s2 and s1+xfade-output


def test_inter_scene_transition_uses_manifest_duration():
    scenes = [
        _scene(0, 2.0),
        Scene(id="s1", start_sec=2.0, duration_sec=2.0,
              voiceover_path=Path("/abs/vo-1.mp3"),
              visuals=[VisualClip(visual=StillVisual(path=Path("/abs/img-1.png")), duration_sec=None)],
              transition_in="fade"),
    ]
    sl = SceneList(
        title="T", slug="t",
        output=OutputSettings(
            width=1920, height=1080, framerate=30, codec="h264",
            transition_dur_sec=0.5,
        ),
        scenes=scenes,
        audio=AudioSettings(music=[], voiceover_gain_db=0.0),
        intro=None, outro=None,
    )
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "transition=fade:duration=0.5:offset=2" in fc


def test_richer_transition_names_map_to_ffmpeg_xfade():
    scenes = [
        _scene(0, 2.0),
        Scene(id="s1", start_sec=2.0, duration_sec=2.0,
              voiceover_path=Path("/abs/vo-1.mp3"),
              visuals=[VisualClip(visual=StillVisual(path=Path("/abs/img-1.png")), duration_sec=None)],
              transition_in="wipe_left"),
        Scene(id="s2", start_sec=4.0, duration_sec=2.0,
              voiceover_path=Path("/abs/vo-2.mp3"),
              visuals=[VisualClip(visual=StillVisual(path=Path("/abs/img-2.png")), duration_sec=None)],
              transition_in="slide_right"),
    ]
    sl = _scene_list(scenes)
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "transition=wipeleft" in fc
    assert "transition=slideright" in fc


def test_cinematic_style_adds_color_and_vignette_master_filter():
    sl = SceneList(
        title="T", slug="t",
        output=OutputSettings(
            width=1920, height=1080, framerate=30, codec="h264",
            style="cinematic",
        ),
        scenes=[_scene(0, 2.0)],
        audio=AudioSettings(music=[], voiceover_gain_db=0.0),
        intro=None, outro=None,
    )
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "eq=contrast=1.08:saturation=1.07:brightness=-0.012" in fc
    assert "vignette=PI/5" in fc
    assert "fade=t=in:st=0:d=0.25" in fc
    assert "fade=t=out:st=1.5:d=0.5" in fc


def test_master_audio_filter_adds_loudness_and_dynamics_polish():
    sl = _scene_list([_scene(0, 5.0)])
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]

    assert "afade=t=in:st=0:d=1" in fc
    assert "afade=t=out:st=3:d=2" in fc
    assert "highpass=f=35" in fc
    assert "acompressor=threshold=0.125:ratio=2:attack=20:release=250:makeup=1" in fc
    assert "loudnorm=I=-16:TP=-1.5:LRA=11:linear=false" in fc
    assert "alimiter=limit=0.89:level=disabled" in fc


def test_chunked_stitch_uses_same_master_polish():
    sl = _scene_list([_scene(0, 2.0), _scene_at(1, 2.0, 3.0)])
    cmd = build_chunked_stitch_command(
        sl,
        [Path("/tmp/scene0.mp4"), Path("/tmp/scene1.mp4")],
        Path("/out/v.mp4"),
    )
    fc = cmd[cmd.index("-filter_complex") + 1]

    assert "eq=contrast=1.02:saturation=1.02,unsharp=lx=5:ly=5:la=0.34" in fc
    assert "fade=t=out:st=4.5:d=0.5" in fc
    assert "loudnorm=I=-16:TP=-1.5:LRA=11:linear=false" in fc


def test_scene_text_overlays_emit_drawtext_before_scene_chain():
    scene = Scene(
        id="s0", start_sec=0.0, duration_sec=5.0,
        voiceover_path=Path("/abs/vo.mp3"),
        visuals=[VisualClip(visual=StillVisual(path=Path("/abs/img.png")), duration_sec=None)],
        transition_in=None,
        text_overlays=[
            TextOverlay(
                text="Opening Hook",
                start_sec=0.0,
                duration_sec=2.5,
                kind="title",
                position="center",
            )
        ],
    )
    sl = _scene_list([scene])
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "text='Opening Hook'" in fc
    assert "enable='between(t,0,2.5)'" in fc
    title_chunk = fc[fc.index("text='Opening Hook'") - 80:fc.index("[v_scene_0_text_0]")]
    assert "drawbox" not in title_chunk
    assert "[v_scene_0_text_0]null[vout]" in fc


def test_drawtext_escapes_special_characters():
    scene = Scene(
        id="s0", start_sec=0.0, duration_sec=5.0,
        voiceover_path=Path("/abs/vo.mp3"),
        visuals=[VisualClip(visual=StillVisual(path=Path("/abs/img.png")), duration_sec=None)],
        transition_in=None,
        text_overlays=[TextOverlay(text="Don't miss: 100%", duration_sec=1.0)],
    )
    sl = _scene_list([scene])
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    # Apostrophe uses the close-escape-reopen pattern `'\''` so the value
    # stays inside its outer single quotes even on libavfilter 11.x parsers.
    assert "Don'\\''t miss\\: 100\\%" in fc


def test_caption_overlays_use_bottom_white_text_without_background_box():
    scene = Scene(
        id="s0", start_sec=0.0, duration_sec=5.0,
        voiceover_path=Path("/abs/vo.mp3"),
        visuals=[VisualClip(visual=StillVisual(path=Path("/abs/img.png")), duration_sec=None)],
        transition_in=None,
        text_overlays=[
            TextOverlay(
                text="Bottom caption",
                duration_sec=1.0,
                kind="caption",
                position="lower",
            )
        ],
    )
    sl = _scene_list([scene])
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    caption_chunk = fc[fc.index("text='Bottom caption'") - 80:fc.index("[v_scene_0_text_0]")]
    assert "drawbox" not in caption_chunk
    assert "box=" not in caption_chunk
    assert "borderw=" not in caption_chunk
    assert "bordercolor=" not in caption_chunk
    assert "shadowcolor=" not in caption_chunk
    assert "fontcolor=white" in caption_chunk
    assert "y=h-text_h-h*0.18" in caption_chunk


def test_caption_overlay_position_is_controlled_by_manifest_position():
    scene = Scene(
        id="s0", start_sec=0.0, duration_sec=5.0,
        voiceover_path=Path("/abs/vo.mp3"),
        visuals=[VisualClip(visual=StillVisual(path=Path("/abs/img.png")), duration_sec=None)],
        transition_in=None,
        text_overlays=[
            TextOverlay(
                text="Centered caption",
                duration_sec=1.0,
                kind="caption",
                position="center",
            )
        ],
    )
    sl = _scene_list([scene])
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    caption_chunk = fc[fc.index("text='Centered caption'") - 80:fc.index("[v_scene_0_text_0]")]
    assert "y=(h-text_h)/2" in caption_chunk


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
                                 duration_sec=5.0)],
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
    assert "volume=-12dB,afade" not in fc
    assert "alimiter=limit=0.89:level=disabled" in fc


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
    # 3 scene labels [v_scene_0] [v_scene_1] [v_scene_2]
    assert "[v_scene_0]" in fc and "[v_scene_1]" in fc and "[v_scene_2]" in fc
    # total duration = 2 + 4 + 3 = 9
    t_idx = [i for i, a in enumerate(cmd) if a == "-t"]
    # last -t is the output duration
    assert cmd[t_idx[-1] + 1] == "9"


def test_multi_visual_scene_produces_separate_inputs():
    """A scene with 3 visuals contributes 3 video inputs to the argv."""
    scenes = [
        Scene(
            id="multi",
            start_sec=0.0,
            duration_sec=10.0,
            voiceover_path=Path("/abs/vo.mp3"),
            visuals=[
                VisualClip(visual=StillVisual(path=Path("/abs/a.png")), duration_sec=4.0),
                VisualClip(visual=StillVisual(path=Path("/abs/b.png")), duration_sec=3.0),
                VisualClip(visual=StillVisual(path=Path("/abs/c.png")), duration_sec=3.0),
            ],
            transition_in=None,
        ),
    ]
    sl = _scene_list(scenes)
    cmd = build_command(sl, Path("/out/v.mp4"))
    # Three -loop inputs (one per visual)
    assert cmd.count("-loop") == 3
    # All three image paths present
    assert "/abs/a.png" in cmd
    assert "/abs/b.png" in cmd
    assert "/abs/c.png" in cmd


def test_multi_visual_scene_within_scene_xfade():
    """The filter graph contains a within-scene xfade chain for the 3 visuals."""
    scenes = [
        Scene(
            id="multi", start_sec=0.0, duration_sec=10.0,
            voiceover_path=Path("/abs/vo.mp3"),
            visuals=[
                VisualClip(visual=StillVisual(path=Path("/abs/a.png")), duration_sec=4.0),
                VisualClip(visual=StillVisual(path=Path("/abs/b.png")), duration_sec=3.0),
                VisualClip(visual=StillVisual(path=Path("/abs/c.png")), duration_sec=3.0),
            ],
            transition_in=None,
        ),
    ]
    sl = _scene_list(scenes)
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    # Within-scene xfade chain: 3 clips → 2 xfades (D=0.3 default)
    # Boundary 1 at t=4.0 → offset=3.85; Boundary 2 at t=7.0 → offset=6.85
    assert fc.count("xfade=transition=dissolve") == 2
    assert "duration=0.3:offset=3.85" in fc
    assert "duration=0.3:offset=6.85" in fc
    assert "[v_scene_0]" in fc


def test_per_clip_durations_in_input_args():
    """Each visual input's -t flag reflects its effective (extended) clip duration."""
    scenes = [
        Scene(
            id="m", start_sec=0.0, duration_sec=10.0,
            voiceover_path=Path("/abs/vo.mp3"),
            visuals=[
                VisualClip(visual=StillVisual(path=Path("/abs/a.png")), duration_sec=4.0),
                VisualClip(visual=StillVisual(path=Path("/abs/b.png")), duration_sec=6.0),
            ],
            transition_in=None,
        ),
    ]
    sl = _scene_list(scenes)
    cmd = build_command(sl, Path("/out/v.mp4"))
    # Find each path; check the -t value immediately preceding -i.
    # With D=0.3 default: effective = [4.0+0.15, 6.0+0.15] = [4.15, 6.15]
    for path, expected_dur in [("/abs/a.png", "4.15"), ("/abs/b.png", "6.15")]:
        i = cmd.index(path)
        assert cmd[i - 1] == "-i"
        assert cmd[i - 2] == expected_dur
        assert cmd[i - 3] == "-t"


def test_mixed_single_and_multi_visual_scenes():
    """Scenes with different visual counts coexist; vo_offset accounts for total visuals."""
    scenes = [
        # Scene 0: 1 visual
        Scene(
            id="s0", start_sec=0.0, duration_sec=2.0,
            voiceover_path=Path("/abs/vo0.mp3"),
            visuals=[VisualClip(visual=StillVisual(path=Path("/abs/0.png")), duration_sec=2.0)],
            transition_in=None,
        ),
        # Scene 1: 2 visuals
        Scene(
            id="s1", start_sec=2.0, duration_sec=4.0,
            voiceover_path=Path("/abs/vo1.mp3"),
            visuals=[
                VisualClip(visual=StillVisual(path=Path("/abs/1a.png")), duration_sec=2.0),
                VisualClip(visual=StillVisual(path=Path("/abs/1b.png")), duration_sec=2.0),
            ],
            transition_in="cut",
        ),
    ]
    sl = _scene_list(scenes)
    cmd = build_command(sl, Path("/out/v.mp4"))
    # Total video inputs = 3 (1 + 2). VO inputs come after.
    fc = cmd[cmd.index("-filter_complex") + 1]
    # vo offsets should be [3:a] and [4:a] (positions 3 and 4 in input list)
    assert "[3:a]" in fc and "[4:a]" in fc
    # Within-scene xfade chain for scene 1 (2 visuals, D=0.3):
    # boundary at t=2.0 → offset=1.85; produces [v_scene_1]
    assert fc.count("xfade=transition=dissolve") == 1
    assert "duration=0.3:offset=1.85" in fc
    assert "[v_scene_1]" in fc
    # Inter-scene chain output is [vout]
    assert "[vout]" in fc


def test_ken_burns_uses_clip_duration_not_scene_duration():
    """A 4s clip with ken_burns scales zoom over 125 frames (effective 4.15s @ 30fps, not the parent scene's 300)."""
    scenes = [
        Scene(
            id="s", start_sec=0.0, duration_sec=10.0,
            voiceover_path=Path("/abs/vo.mp3"),
            visuals=[
                VisualClip(
                    visual=StillVisual(path=Path("/abs/a.png"), ken_burns="slow_zoom_in"),
                    duration_sec=4.0,
                ),
                VisualClip(visual=StillVisual(path=Path("/abs/b.png")), duration_sec=6.0),
            ],
            transition_in=None,
        ),
    ]
    sl = _scene_list(scenes)
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    # The cosine ease curve scales by per-clip EFFECTIVE frame count.
    # Logical=4.0s, D=0.3 → effective=4.15s @ 30fps = round(124.5000...01) = 125 frames.
    # (Not 120 from logical, not 300 from scene duration.)
    assert "zoompan=" in fc
    assert "cos(PI*on/124)" in fc
    assert "cos(PI*on/300)" not in fc
    assert "d=125:" in fc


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


def test_two_music_cues_produce_two_inputs_and_amix():
    scenes = [_scene(0, 60.0)]
    sl = SceneList(
        title="T", slug="t",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=scenes,
        audio=AudioSettings(
            voiceover_gain_db=0.0,
            music=[
                MusicSettings(path=Path("/abs/cue1.mp3"), volume_db=-8,
                              start_sec=10, duration_sec=15),
                MusicSettings(path=Path("/abs/cue2.mp3"), volume_db=-10,
                              start_sec=40, duration_sec=15),
            ],
        ),
        intro=None, outro=None,
    )
    cmd = build_command(sl, Path("/out/v.mp4"))
    assert "/abs/cue1.mp3" in cmd
    assert "/abs/cue2.mp3" in cmd
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert fc.count("amix=inputs=") >= 2  # one for music_mix, one for VO+music
    assert "amix=inputs=2:duration=longest:dropout_transition=0:normalize=0" in fc
    assert "amix=inputs=2:duration=first:dropout_transition=0:normalize=0" in fc
    assert "adelay=10000|10000" in fc
    assert "adelay=40000|40000" in fc


def test_three_music_cues_amix_inputs_three():
    scenes = [_scene(0, 100.0)]
    sl = SceneList(
        title="T", slug="t",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=scenes,
        audio=AudioSettings(
            voiceover_gain_db=0.0,
            music=[
                MusicSettings(path=Path(f"/abs/c{i}.mp3"), volume_db=-8,
                              start_sec=10 * i, duration_sec=15)
                for i in range(3)
            ],
        ),
        intro=None, outro=None,
    )
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "amix=inputs=3:duration=longest:dropout_transition=0:normalize=0" in fc


def test_no_music_no_amix():
    scenes = [_scene(0, 5.0)]
    sl = _scene_list(scenes)  # default has music=[] (empty list)
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "amix" not in fc


def test_single_music_cue_still_works_via_list_path():
    """Single-cue list should produce same shape as the old single-music path:
    one music input, one music_chunk, one amix=inputs=2 with VO."""
    scenes = [_scene(0, 5.0)]
    sl = SceneList(
        title="T", slug="t",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=scenes,
        audio=AudioSettings(
            voiceover_gain_db=0.0,
            music=[MusicSettings(path=Path("/abs/bed.mp3"), volume_db=-12,
                                 start_sec=0, duration_sec=5.0)],
        ),
        intro=None, outro=None,
    )
    cmd = build_command(sl, Path("/out/v.mp4"))
    assert "/abs/bed.mp3" in cmd
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "amix=inputs=2:duration=first:dropout_transition=0:normalize=0" in fc
    assert "amix=inputs=2:duration=longest" not in fc  # no music_mix needed for single cue


def test_build_command_renders_timeline_j_cut_music_timing():
    scenes = [
        _scene(0, 2.0),
        Scene(
            id="scene-01",
            start_sec=2.0,
            duration_sec=2.0,
            voiceover_path=Path("/abs/vo-1.mp3"),
            visuals=[
                VisualClip(
                    visual=StillVisual(path=Path("/abs/img-1.png"), ken_burns=None),
                    duration_sec=None,
                    edit=EditSettings(cut_style="audio_first"),
                )
            ],
            transition_in="cut",
        ),
    ]
    sl = SceneList(
        title="T",
        slug="t",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=scenes,
        audio=AudioSettings(
            voiceover_gain_db=0.0,
            music=[
                MusicSettings(
                    path=Path("/abs/bed.mp3"),
                    volume_db=-12,
                    start_sec=2.0,
                    duration_sec=2.0,
                    start_scene_id="scene-01",
                )
            ],
        ),
        intro=None,
        outro=None,
    )

    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]

    assert "adelay=1500|1500" in fc
    assert "adelay=2000|2000" not in fc


def test_music_cue_can_loop():
    scenes = [_scene(0, 100.0)]
    sl = SceneList(
        title="T", slug="t",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=scenes,
        audio=AudioSettings(
            voiceover_gain_db=0.0,
            music=[MusicSettings(
                path=Path("/abs/final.mp3"),
                volume_db=-8,
                start_sec=40,
                duration_sec=60,
                loop=True,
            )],
        ),
        intro=None, outro=None,
    )
    cmd = build_command(sl, Path("/out/v.mp4"))
    music_i = cmd.index("/abs/final.mp3")
    assert cmd[music_i - 3:music_i + 1] == ["-stream_loop", "-1", "-i", "/abs/final.mp3"]
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "atrim=0:60" in fc
    assert "adelay=40000|40000" in fc


def test_music_cue_loop_uses_infinite_stream_loop():
    scenes = [_scene(0, 20.0)]
    sl = SceneList(
        title="T", slug="t",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=scenes,
        audio=AudioSettings(
            voiceover_gain_db=0.0,
            music=[MusicSettings(
                path=Path("/abs/bed.mp3"),
                volume_db=-8,
                start_sec=5,
                duration_sec=10,
                loop=True,
            )],
        ),
        intro=None, outro=None,
    )
    cmd = build_command(sl, Path("/out/v.mp4"))
    music_i = cmd.index("/abs/bed.mp3")
    assert cmd[music_i - 3:music_i + 1] == ["-stream_loop", "-1", "-i", "/abs/bed.mp3"]


def test_sound_effect_cue_is_added_and_mixed():
    scenes = [_scene(0, 5.0)]
    sl = SceneList(
        title="T",
        slug="t",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=scenes,
        audio=AudioSettings(
            voiceover_gain_db=0.0,
            sound_effects=[
                SoundEffectSettings(
                    path=Path("/abs/hit.mp3"),
                    volume_db=-6,
                    start_sec=1.25,
                    duration_sec=0.75,
                )
            ],
        ),
        intro=None,
        outro=None,
    )

    cmd = build_command(sl, Path("/out/v.mp4"))

    assert "/abs/hit.mp3" in cmd
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "volume=-6dB" in fc
    assert "atrim=0:0.75" in fc
    assert "adelay=1250|1250" in fc
    assert "amix=inputs=2:duration=first:dropout_transition=0:normalize=0" in fc


def test_ambience_cue_can_loop_and_is_mixed():
    scenes = [_scene(0, 5.0)]
    sl = SceneList(
        title="T",
        slug="t",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=scenes,
        audio=AudioSettings(
            voiceover_gain_db=0.0,
            ambience=[
                AmbienceSettings(
                    path=Path("/abs/room-tone.mp3"),
                    volume_db=-18,
                    start_sec=0.5,
                    duration_sec=4.0,
                    loop=True,
                )
            ],
        ),
        intro=None,
        outro=None,
    )

    cmd = build_command(sl, Path("/out/v.mp4"))

    ambience_i = cmd.index("/abs/room-tone.mp3")
    assert cmd[ambience_i - 3:ambience_i + 1] == [
        "-stream_loop",
        "-1",
        "-i",
        "/abs/room-tone.mp3",
    ]
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "volume=-18dB" in fc
    assert "atrim=0:4" in fc
    assert "adelay=500|500" in fc


# ---------------------------------------------------------------------------
# Pure helper tests: _clamped_xfade_durations
# ---------------------------------------------------------------------------

def test_clamped_xfade_durations_uniform():
    from obify.renderers.ffmpeg.filtergraph import _clamped_xfade_durations
    # Three clips of 5s each with D=0.3 → all boundaries get full 0.3
    out = _clamped_xfade_durations([5.0, 5.0, 5.0], xfade_dur=0.3)
    assert out == [0.3, 0.3]


def test_clamped_xfade_durations_single_clip():
    from obify.renderers.ffmpeg.filtergraph import _clamped_xfade_durations
    assert _clamped_xfade_durations([5.0], xfade_dur=0.3) == []


def test_clamped_xfade_durations_short_neighbor():
    from obify.renderers.ffmpeg.filtergraph import _clamped_xfade_durations
    # 0.4s clip next to 5s → boundary clamped to min(0.3, 0.2, 2.5) = 0.2
    out = _clamped_xfade_durations([5.0, 0.4, 5.0], xfade_dur=0.3)
    assert out == [0.2, 0.2]


def test_clamped_xfade_durations_sub_threshold_falls_back_to_concat():
    from obify.renderers.ffmpeg.filtergraph import _clamped_xfade_durations
    # 0.05s clip → boundary effective 0.025 → below 0.05 threshold → 0.0 sentinel
    out = _clamped_xfade_durations([5.0, 0.05, 5.0], xfade_dur=0.3)
    assert out == [0.0, 0.0]


def test_clamped_xfade_durations_exact_threshold_keeps_xfade():
    """A boundary effective xfade equal to _XFADE_MIN_DUR_SEC is kept (the
    fallback condition is strict less-than). 0.1s clip next to a long clip
    gives d = min(0.3, 0.05, 2.5) = 0.05 — exactly at the threshold."""
    from obify.renderers.ffmpeg.filtergraph import _clamped_xfade_durations
    out = _clamped_xfade_durations([5.0, 0.1, 5.0], xfade_dur=0.3)
    assert out == [0.05, 0.05]


def test_clamped_xfade_durations_two_clips():
    from obify.renderers.ffmpeg.filtergraph import _clamped_xfade_durations
    assert _clamped_xfade_durations([3.0, 4.0], xfade_dur=0.3) == [0.3]


# ---------------------------------------------------------------------------
# Pure helper tests: _effective_input_durations
# ---------------------------------------------------------------------------

def test_effective_input_durations_single_clip():
    from obify.renderers.ffmpeg.filtergraph import _effective_input_durations
    # Single clip, no boundaries, no extension
    out = _effective_input_durations([5.0], boundary_durs=[])
    assert out == [5.0]


def test_effective_input_durations_two_clips_full_xfade():
    from obify.renderers.ffmpeg.filtergraph import _effective_input_durations
    # 5+5 with one 0.3 boundary → first gets +0.15 trailing, second +0.15 leading
    out = _effective_input_durations([5.0, 5.0], boundary_durs=[0.3])
    assert out == [5.15, 5.15]


def test_effective_input_durations_three_clips_middle_extends_both_sides():
    from obify.renderers.ffmpeg.filtergraph import _effective_input_durations
    out = _effective_input_durations([4.0, 5.0, 6.0], boundary_durs=[0.3, 0.3])
    assert out == pytest.approx([4.15, 5.30, 6.15])


def test_effective_input_durations_concat_boundary_no_extension():
    from obify.renderers.ffmpeg.filtergraph import _effective_input_durations
    # Boundary 1 is concat (0.0) → no extension across that join
    out = _effective_input_durations([5.0, 4.0, 6.0], boundary_durs=[0.3, 0.0])
    # clip 0: +0.15 trailing (xfade with clip 1)
    # clip 1: +0.15 leading (xfade with clip 0), +0.0 trailing (concat with clip 2)
    # clip 2: +0.0 leading (concat with clip 1), no trailing
    assert out == [5.15, 4.15, 6.0]


# ---------------------------------------------------------------------------
# Pure helper tests: _xfade_offsets
# ---------------------------------------------------------------------------

def test_xfade_offsets_two_clips():
    from obify.renderers.ffmpeg.filtergraph import _xfade_offsets
    # Boundary at logical t=5.0; xfade duration 0.3 → offset 5.0 - 0.15 = 4.85
    out = _xfade_offsets([5.0, 4.0], boundary_durs=[0.3])
    assert out == [4.85]


def test_xfade_offsets_three_clips():
    from obify.renderers.ffmpeg.filtergraph import _xfade_offsets
    # Boundaries at logical t=5.0 and t=9.0
    # Offsets: 5.0 - 0.15 = 4.85,  9.0 - 0.15 = 8.85
    out = _xfade_offsets([5.0, 4.0, 6.0], boundary_durs=[0.3, 0.3])
    assert out == pytest.approx([4.85, 8.85])


def test_xfade_offsets_mixed_clamped_boundaries():
    from obify.renderers.ffmpeg.filtergraph import _xfade_offsets
    # First boundary: D=0.3 (offset = 5.0 - 0.15 = 4.85)
    # Second boundary: D=0.2 (offset = 9.0 - 0.10 = 8.90)
    out = _xfade_offsets([5.0, 4.0, 6.0], boundary_durs=[0.3, 0.2])
    assert out == pytest.approx([4.85, 8.90])


def test_xfade_offsets_single_clip_returns_empty():
    from obify.renderers.ffmpeg.filtergraph import _xfade_offsets
    assert _xfade_offsets([5.0], boundary_durs=[]) == []


# ---------------------------------------------------------------------------
# Integration tests: within-scene xfade chain wiring
# ---------------------------------------------------------------------------

def _scene_with_visuals(idx, scene_dur, visuals, transition_in=None):
    return Scene(
        id=f"scene-{idx:02d}",
        start_sec=float(idx) * scene_dur,
        duration_sec=scene_dur,
        voiceover_path=Path(f"/abs/vo-{idx}.mp3"),
        visuals=visuals,
        transition_in=transition_in,
    )


def test_within_scene_two_clips_emits_one_xfade():
    """Two-still scene produces exactly one xfade chunk centered on the boundary."""
    from obify.renderers.ffmpeg.filtergraph import build_command
    visuals = [
        VisualClip(visual=StillVisual(path=Path("/abs/a.png"), ken_burns=None), duration_sec=3.0),
        VisualClip(visual=StillVisual(path=Path("/abs/b.png"), ken_burns=None), duration_sec=2.0),
    ]
    sl = _scene_list([_scene_with_visuals(0, 5.0, visuals)])
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    # Exactly one xfade in the within-scene chain
    assert fc.count("xfade=transition=dissolve") == 1
    # Default D=0.3, boundary at logical t=3.0 → offset=3.0-0.15=2.85
    assert "duration=0.3:offset=2.85" in fc
    # Effective input durations: 3.0+0.15 and 2.0+0.15 → -t flags
    a_idx = cmd.index("/abs/a.png")
    b_idx = cmd.index("/abs/b.png")
    assert cmd[a_idx - 2] == "3.15"
    assert cmd[b_idx - 2] == "2.15"


def test_within_scene_three_clips_chained_xfades():
    from obify.renderers.ffmpeg.filtergraph import build_command
    visuals = [
        VisualClip(visual=StillVisual(path=Path("/abs/a.png"), ken_burns=None), duration_sec=4.0),
        VisualClip(visual=StillVisual(path=Path("/abs/b.png"), ken_burns=None), duration_sec=5.0),
        VisualClip(visual=StillVisual(path=Path("/abs/c.png"), ken_burns=None), duration_sec=6.0),
    ]
    sl = _scene_list([_scene_with_visuals(0, 15.0, visuals)])
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    # Two xfades for three clips
    assert fc.count("xfade=transition=dissolve") == 2
    # Offsets: boundary 1 at t=4 (offset 3.85), boundary 2 at t=9 (offset 8.85)
    assert "duration=0.3:offset=3.85" in fc
    assert "duration=0.3:offset=8.85" in fc
    # Middle clip's effective input duration = 5.0 + 0.3 (NOTE: may need pytest.approx
    # comparison if the value comes out as 5.300000000000001 — check `_fmt` formatting)
    b_idx = cmd.index("/abs/b.png")
    assert cmd[b_idx - 2] == "5.3"


def test_within_scene_single_clip_unchanged():
    """Single-clip scenes must NOT emit any within-scene xfade chunks."""
    from obify.renderers.ffmpeg.filtergraph import build_command
    sl = _scene_list([_scene(0, 3.0)])  # _scene helper makes single-visual scenes
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    # No xfade in within-scene area (the inter-scene chain doesn't add one for N=1 scenes)
    assert "xfade" not in fc
    # Input -t equals logical scene duration (no extension)
    img_idx = cmd.index("/abs/img-0.png")
    assert cmd[img_idx - 2] == "3"


def test_within_scene_xfade_preserves_total_duration():
    """For any N and D, the within-scene chain output equals sum(d_i) seconds."""
    from obify.renderers.ffmpeg.filtergraph import build_command
    visuals = [
        VisualClip(visual=StillVisual(path=Path(f"/abs/n{i}.png"), ken_burns=None),
                   duration_sec=float(i + 2))
        for i in range(4)  # durations 2, 3, 4, 5; total = 14
    ]
    sl = _scene_list([_scene_with_visuals(0, 14.0, visuals)])
    cmd = build_command(sl, Path("/out/v.mp4"))
    # Effective durations: D=0.3 → [2.15, 3.30, 4.30, 5.15]; sum = 14.90
    expected = ["2.15", "3.3", "4.3", "5.15"]
    for i, exp in enumerate(expected):
        img_idx = cmd.index(f"/abs/n{i}.png")
        assert cmd[img_idx - 2] == exp, f"clip {i} effective duration mismatch"


def test_kenburns_uses_effective_duration_under_xfade():
    """A ken_burns clip in a multi-visual scene gets zoompan d= matching its
    EFFECTIVE input duration (logical + boundary extension), so the motion
    curve doesn't freeze inside the crossfade region.
    """
    from obify.renderers.ffmpeg.filtergraph import build_command
    visuals = [
        VisualClip(
            visual=StillVisual(path=Path("/abs/k.png"), ken_burns="slow_zoom_in"),
            duration_sec=4.0,
        ),
        VisualClip(
            visual=StillVisual(path=Path("/abs/k2.png"), ken_burns=None),
            duration_sec=4.0,
        ),
    ]
    sl = _scene_list([_scene_with_visuals(0, 8.0, visuals)])
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    # Effective duration of clip 0 = 4.0 + 0.15 = 4.15s; at fps=30 → 125 frames
    expected_frames = int(round(4.15 * 30))  # 125
    assert "zoompan=" in fc
    assert f"d={expected_frames}:" in fc


def test_motion_trim_uses_effective_duration_under_xfade():
    """Finite motion holds its final frame through the xfade overlap."""
    from obify.renderers.ffmpeg.filtergraph import build_command
    visuals = [
        VisualClip(
            visual=MotionVisual(path=Path("/abs/m1.mp4"), fit="trim"),
            duration_sec=4.0,
        ),
        VisualClip(
            visual=MotionVisual(path=Path("/abs/m2.mp4"), fit="trim"),
            duration_sec=4.0,
        ),
    ]
    sl = _scene_list([_scene_with_visuals(0, 8.0, visuals)])
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]

    assert fc.count("tpad=stop_mode=clone:stop_duration=4.15,trim=duration=4.15") == 2


def test_within_scene_sub_threshold_boundary_uses_concat():
    """A 0.05s clip between two longer clips → that boundary falls back to concat."""
    from obify.renderers.ffmpeg.filtergraph import build_command
    visuals = [
        VisualClip(visual=StillVisual(path=Path("/abs/x.png"), ken_burns=None), duration_sec=5.0),
        VisualClip(visual=StillVisual(path=Path("/abs/y.png"), ken_burns=None), duration_sec=0.05),
        VisualClip(visual=StillVisual(path=Path("/abs/z.png"), ken_burns=None), duration_sec=5.0),
    ]
    sl = _scene_list([_scene_with_visuals(0, 10.05, visuals)])
    cmd = build_command(sl, Path("/out/v.mp4"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    # Both boundaries adjacent to the tiny clip → both fall back to concat
    assert "xfade=transition=dissolve" not in fc
    # Two within-scene concats expected (one per boundary).
    # Single-scene SceneList → no audio concat (n_scenes==1 takes the anull path).
    assert fc.count("concat=n=2:v=1:a=0") == 2
