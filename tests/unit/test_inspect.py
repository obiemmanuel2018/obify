from pathlib import Path

from obify.core.inspect import inspect_video


def test_inspect_reports_missing_assets_without_transcription(tmp_path: Path):
    video = tmp_path / "video"
    video.mkdir()
    (video / "manifest.yaml").write_text(
        "version: 1\n"
        "title: T\n"
        "slug: t\n"
        "output:\n"
        "  resolution: 1920x1080\n"
        "  framerate: 30\n"
        "  format: mp4\n"
        "  codec: h264\n"
        "scenes:\n"
        "  - id: s1\n"
        "    voiceover: missing.mp3\n"
        "    visual:\n"
        "      type: still\n"
        "      path: missing.png\n",
        encoding="utf-8",
    )
    report = inspect_video(video)
    assert not report.ok
    assert any("missing voiceover" in issue.message for issue in report.issues)
    assert any("missing visual" in issue.message for issue in report.issues)


def test_inspect_ok_with_assets_and_overlay(tmp_path: Path):
    video = tmp_path / "video"
    video.mkdir()
    (video / "vo.mp3").write_bytes(b"x")
    (video / "img.png").write_bytes(b"x")
    (video / "output").mkdir()
    (video / "manifest.yaml").write_text(
        "version: 1\n"
        "title: T\n"
        "slug: t\n"
        "output:\n"
        "  resolution: 1920x1080\n"
        "  framerate: 30\n"
        "  format: mp4\n"
        "  codec: h264\n"
        "scenes:\n"
        "  - id: s1\n"
        "    voiceover: vo.mp3\n"
        "    title_card: Hello\n"
        "    visual:\n"
        "      type: still\n"
        "      path: img.png\n",
        encoding="utf-8",
    )
    report = inspect_video(video)
    assert report.ok


def test_inspect_warns_for_weak_agent_pacing_setup(tmp_path: Path):
    video = tmp_path / "video"
    video.mkdir()
    (video / "vo.mp3").write_bytes(b"x")
    (video / "img.png").write_bytes(b"x")
    (video / "output").mkdir()
    (video / "manifest.yaml").write_text(
        "version: 1\n"
        "title: T\n"
        "slug: t\n"
        "output:\n"
        "  resolution: 1920x1080\n"
        "  framerate: 30\n"
        "  format: mp4\n"
        "  codec: h264\n"
        "scenes:\n"
        "  - id: s1\n"
        "    voiceover: vo.mp3\n"
        "    title_card: Hello\n"
        "    pace: agent\n"
        "    visual:\n"
        "      type: still\n"
        "      path: img.png\n"
        "      description: image\n",
        encoding="utf-8",
    )
    report = inspect_video(video, agent_available=True)
    assert report.ok
    assert any("unnecessary with only one visual" in issue.message for issue in report.issues)
    assert any("too short" in issue.message for issue in report.issues)


def test_inspect_warns_for_implicit_multi_visual_sentence_default(tmp_path: Path):
    video = tmp_path / "video"
    video.mkdir()
    (video / "vo.mp3").write_bytes(b"x")
    (video / "a.png").write_bytes(b"x")
    (video / "b.png").write_bytes(b"x")
    (video / "output").mkdir()
    (video / "manifest.yaml").write_text(
        "version: 1\n"
        "title: T\n"
        "slug: t\n"
        "output:\n"
        "  resolution: 1920x1080\n"
        "  framerate: 30\n"
        "  format: mp4\n"
        "  codec: h264\n"
        "scenes:\n"
        "  - id: s1\n"
        "    voiceover: vo.mp3\n"
        "    title_card: Hello\n"
        "    visuals:\n"
        "      - type: still\n"
        "        path: a.png\n"
        "      - type: still\n"
        "        path: b.png\n",
        encoding="utf-8",
    )
    report = inspect_video(video)
    assert report.ok
    assert any("obify will use sentence pacing" in issue.message for issue in report.issues)
