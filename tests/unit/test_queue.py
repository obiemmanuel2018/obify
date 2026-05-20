from contextlib import contextmanager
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


def test_run_videos_can_require_approved_plan(tmp_path: Path, stub_duration):
    v1 = _make_video(tmp_path, "video-a", None)

    results = run_videos(
        [v1],
        renderer=FakeRenderer(),
        require_approved_plan=True,
    )

    assert results[0].outcome == JobOutcome.FAILED
    assert "manifest is not ready for generation/rendering" in str(results[0].error)
    assert not (v1 / "output" / "video-a.mp4").exists()


# ---------------------------------------------------------------------------
# Progress / on_video_done hook tests
# ---------------------------------------------------------------------------

@contextmanager
def _stub_progress(name):
    """A test stub that acts as a no-op context manager yielding a RenderProgress."""
    captured = {"name": name, "fractions": []}

    class _RP:
        def update(self, f):
            captured["fractions"].append(f)

    _stub_progress.last = captured  # type: ignore[attr-defined]
    yield _RP()


def test_run_videos_calls_progress_factory_for_each_render(tmp_path: Path, stub_duration):
    v1 = _make_video(tmp_path, "video-a", None)
    v2 = _make_video(tmp_path, "video-b", None)

    progress_calls: list[str] = []

    def progress(name):
        progress_calls.append(name)
        return _stub_progress(name)

    statuses: list[str] = []

    results = run_videos(
        [v1, v2],
        renderer=FakeRenderer(),
        progress=progress,
        on_video_done=statuses.append,
    )

    assert len(progress_calls) == 2
    assert set(progress_calls) == {"video-a", "video-b"}
    assert statuses == ["rendered", "rendered"]
    assert all(r.outcome == JobOutcome.RENDERED for r in results)


def test_run_videos_skipped_videos_call_on_video_done_with_skipped(tmp_path: Path, stub_duration):
    v1 = _make_video(tmp_path, "video-a", None)
    # First render to mark as DONE.
    run_videos([v1], renderer=FakeRenderer())

    statuses: list[str] = []
    progress_calls: list[str] = []

    def progress(name):
        progress_calls.append(name)
        return _stub_progress(name)

    results = run_videos(
        [v1],
        renderer=FakeRenderer(),
        progress=progress,
        on_video_done=statuses.append,
    )

    assert results[0].outcome == JobOutcome.SKIPPED
    assert statuses == ["skipped"]
    # Skipped videos do NOT enter the progress context manager.
    assert progress_calls == []


def test_run_videos_failed_videos_call_on_video_done_with_failed(tmp_path: Path, stub_duration):
    v1 = _make_video(tmp_path, "video-a", None)
    (v1 / "manifest.yaml").write_text("garbage")

    statuses: list[str] = []
    progress_calls: list[str] = []

    def progress(name):
        progress_calls.append(name)
        return _stub_progress(name)

    results = run_videos(
        [v1],
        renderer=FakeRenderer(),
        progress=progress,
        on_video_done=statuses.append,
    )

    assert results[0].outcome == JobOutcome.FAILED
    assert statuses == ["failed"]
    # Failed videos (parse error before render) do NOT enter the progress context.
    assert progress_calls == []


def test_run_videos_default_no_progress_unchanged(tmp_path: Path, stub_duration):
    """Without progress / on_video_done, the result list is identical to before."""
    v1 = _make_video(tmp_path, "video-a", None)
    results = run_videos([v1], renderer=FakeRenderer())
    assert results[0].outcome == JobOutcome.RENDERED
