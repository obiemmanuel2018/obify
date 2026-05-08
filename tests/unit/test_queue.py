from pathlib import Path
import yaml
import pytest

from obify.orchestration.queue import run_videos, JobResult, JobOutcome
from obify.renderers.base import FakeRenderer


def _make_video(base: Path, slug: str, monkeypatch) -> Path:
    video_dir = base / slug
    (video_dir / "assets" / "voiceover").mkdir(parents=True)
    (video_dir / "assets" / "stills").mkdir(parents=True)
    (video_dir / "assets" / "voiceover" / "vo.mp3").write_bytes(b"x")
    (video_dir / "assets" / "stills" / "img.png").write_bytes(b"x")
    (video_dir / "manifest.yaml").write_text(yaml.safe_dump({
        "version": 1,
        "title": slug, "slug": slug,
        "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
        "scenes": [
            {"id": "s1",
             "voiceover": "assets/voiceover/vo.mp3",
             "visual": {"type": "still", "path": "assets/stills/img.png"}},
        ],
    }))
    return video_dir


@pytest.fixture
def stub_duration(monkeypatch):
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 2.0)


def test_run_videos_renders_each(tmp_path: Path, stub_duration):
    v1 = _make_video(tmp_path, "video-a", None)
    v2 = _make_video(tmp_path, "video-b", None)
    results = run_videos([v1, v2], renderer=FakeRenderer(), force=False)
    assert [r.outcome for r in results] == [JobOutcome.RENDERED, JobOutcome.RENDERED]
    assert (v1 / "output" / "video-a.mp4").exists()
    assert (v2 / "output" / "video-b.mp4").exists()


def test_run_videos_skips_when_already_done(tmp_path: Path, stub_duration):
    v1 = _make_video(tmp_path, "video-a", None)
    run_videos([v1], renderer=FakeRenderer(), force=False)  # first render
    results = run_videos([v1], renderer=FakeRenderer(), force=False)  # second
    assert results[0].outcome == JobOutcome.SKIPPED


def test_run_videos_force_rerenders(tmp_path: Path, stub_duration):
    v1 = _make_video(tmp_path, "video-a", None)
    run_videos([v1], renderer=FakeRenderer(), force=False)
    results = run_videos([v1], renderer=FakeRenderer(), force=True)
    assert results[0].outcome == JobOutcome.RENDERED


def test_run_videos_continues_on_error(tmp_path: Path, stub_duration):
    v1 = _make_video(tmp_path, "video-a", None)
    v2 = _make_video(tmp_path, "video-b", None)
    # break v1's manifest so it fails validation
    (v1 / "manifest.yaml").write_text("not: valid: yaml: at: all:")
    results = run_videos([v1, v2], renderer=FakeRenderer(),
                          force=False, fail_fast=False)
    assert results[0].outcome == JobOutcome.FAILED
    assert results[1].outcome == JobOutcome.RENDERED


def test_run_videos_fail_fast_stops_after_first_error(tmp_path: Path, stub_duration):
    v1 = _make_video(tmp_path, "video-a", None)
    v2 = _make_video(tmp_path, "video-b", None)
    (v1 / "manifest.yaml").write_text("garbage")
    results = run_videos([v1, v2], renderer=FakeRenderer(),
                          force=False, fail_fast=True)
    assert len(results) == 1
    assert results[0].outcome == JobOutcome.FAILED
