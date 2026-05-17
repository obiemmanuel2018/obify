from obify.renderers.ffmpeg.audio import music_chunk, voiceover_cleanup_filter


def test_voiceover_cleanup_filter():
    assert (
        voiceover_cleanup_filter(highpass_hz=80, noise_floor_db=-25)
        == "highpass=f=80,afftdn=nf=-25"
    )


def test_music_chunk_trims_and_sets_volume():
    chunk = music_chunk(input_label="[2:a]", out_label="[music]",
                        volume_db=-12, total_duration_sec=10.0)
    assert "[2:a]" in chunk and "[music]" in chunk
    assert "atrim=0:10" in chunk
    assert "asetpts=N/SR/TB" in chunk
    assert "volume=-12dB" in chunk
    assert "afade" not in chunk


def test_music_chunk_with_start_sec_includes_adelay():
    chunk = music_chunk(input_label="[2:a]", out_label="[m]",
                        volume_db=-8, total_duration_sec=10.0, start_sec=18.0)
    assert "adelay=18000|18000" in chunk
    # Order: trim, volume, adelay
    assert chunk.index("atrim") < chunk.index("volume")
    assert chunk.index("volume") < chunk.index("adelay")


def test_music_chunk_no_start_sec_omits_adelay():
    chunk = music_chunk(input_label="[2:a]", out_label="[m]",
                        volume_db=-8, total_duration_sec=10.0, start_sec=0.0)
    assert "adelay" not in chunk
