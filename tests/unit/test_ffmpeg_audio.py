from obify.renderers.ffmpeg.audio import music_chunk


def test_music_chunk_with_fades():
    chunk = music_chunk(input_label="[2:a]", out_label="[music]",
                        volume_db=-12, fade_in_sec=1.0, fade_out_sec=2.0,
                        total_duration_sec=10.0)
    assert "[2:a]" in chunk and "[music]" in chunk
    assert "volume=-12dB" in chunk
    assert "afade=t=in:st=0:d=1" in chunk
    assert "afade=t=out:st=8:d=2" in chunk  # st = total - fade_out


def test_music_chunk_no_fades():
    chunk = music_chunk(input_label="[2:a]", out_label="[music]",
                        volume_db=-6, fade_in_sec=0.0, fade_out_sec=0.0,
                        total_duration_sec=5.0)
    assert "afade" not in chunk
    assert "volume=-6dB" in chunk
