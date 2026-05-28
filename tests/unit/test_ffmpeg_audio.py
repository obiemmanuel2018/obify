from obify.core.models import AudioMixSettings
from obify.renderers.ffmpeg.audio import music_chunk, voiceover_cleanup_filter


def _mix(**overrides):
    values = {
        "role": "score",
        "base_gain_db": -8.0,
        "duck_under_voiceover": False,
        "ducked_gain_db": None,
        "fade_in_sec": 0.0,
        "fade_out_sec": 0.0,
        "priority": "background",
    }
    values.update(overrides)
    return AudioMixSettings(**values)


def test_voiceover_cleanup_filter():
    assert (
        voiceover_cleanup_filter(highpass_hz=80, noise_floor_db=-25)
        == "highpass=f=80,afftdn=nf=-25"
    )


def test_music_chunk_trims_and_sets_volume():
    chunk = music_chunk(input_label="[2:a]", out_label="[music]",
                        mix=_mix(base_gain_db=-12), total_duration_sec=10.0)
    assert "[2:a]" in chunk and "[music]" in chunk
    assert "atrim=0:10" in chunk
    assert "asetpts=N/SR/TB" in chunk
    assert "volume=-12dB" in chunk
    assert "afade" not in chunk


def test_music_chunk_with_start_sec_includes_adelay():
    chunk = music_chunk(input_label="[2:a]", out_label="[m]",
                        mix=_mix(), total_duration_sec=10.0, start_sec=18.0)
    assert "adelay=18000|18000" in chunk
    # Order: trim, volume, adelay
    assert chunk.index("atrim") < chunk.index("volume")
    assert chunk.index("volume") < chunk.index("adelay")


def test_music_chunk_no_start_sec_omits_adelay():
    chunk = music_chunk(input_label="[2:a]", out_label="[m]",
                        mix=_mix(), total_duration_sec=10.0, start_sec=0.0)
    assert "adelay" not in chunk


def test_music_chunk_ducks_only_voiceover_windows():
    chunk = music_chunk(
        input_label="[2:a]",
        out_label="[m]",
        mix=_mix(
            base_gain_db=-8,
            duck_under_voiceover=True,
            ducked_gain_db=-22,
            fade_in_sec=1,
            fade_out_sec=2,
        ),
        total_duration_sec=10.0,
        voiceover_windows=[(2.0, 5.0)],
    )
    assert "afade=t=in:st=0:d=1" in chunk
    assert "afade=t=out:st=8:d=2" in chunk
    assert "volume=-14dB:enable='between(t,2,5)'" in chunk
