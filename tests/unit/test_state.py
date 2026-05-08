from pathlib import Path
from obify.orchestration.state import VideoState, RenderStatus, load_state, save_state


def test_load_state_missing_returns_fresh(tmp_path: Path):
    s = load_state(tmp_path / ".state.json")
    assert s.status == RenderStatus.NEVER_RUN
    assert s.input_hash is None


def test_save_and_load_round_trip(tmp_path: Path):
    p = tmp_path / ".state.json"
    s = VideoState(
        version=1,
        status=RenderStatus.DONE,
        input_hash="sha256:abc",
        asset_hashes={"a.mp3": "sha256:111", "b.png": "sha256:222"},
        duration_cache={"sha256:111": 4.5},
        output_path="output/x.mp4",
        output_size_bytes=1000,
        output_duration_sec=4.5,
        render_time_sec=12.3,
        last_run="2026-05-08T14:00:00Z",
        last_error=None,
    )
    save_state(p, s)
    loaded = load_state(p)
    assert loaded == s


def test_should_skip_when_hash_matches_and_done(tmp_path: Path):
    p = tmp_path / ".state.json"
    save_state(p, VideoState.fresh().with_render_done(
        input_hash="sha256:abc",
        asset_hashes={},
        duration_cache={},
        output_path="output/x.mp4",
        output_size_bytes=1, output_duration_sec=1.0,
        render_time_sec=1.0, last_run="2026-05-08T00:00:00Z",
    ))
    s = load_state(p)
    assert s.should_skip(input_hash="sha256:abc") is True
    assert s.should_skip(input_hash="sha256:zzz") is False


def test_resume_marks_orphan_rendering_as_failed(tmp_path: Path):
    p = tmp_path / ".state.json"
    s = VideoState.fresh()
    s = s.with_status(RenderStatus.RENDERING)
    save_state(p, s)
    loaded = load_state(p)
    recovered = loaded.recover_from_crash()
    assert recovered.status == RenderStatus.FAILED
    assert recovered.last_error and "crash" in recovered.last_error.lower()
