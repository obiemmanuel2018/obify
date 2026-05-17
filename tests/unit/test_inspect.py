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


def test_inspect_errors_for_removed_pace_field(tmp_path: Path):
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
        "      path: img.png\n",
        encoding="utf-8",
    )
    report = inspect_video(video)
    assert not report.ok
    assert any("pace field has been removed" in issue.message for issue in report.issues)


def test_inspect_warns_for_implicit_multi_visual_even_split_default(tmp_path: Path):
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
    assert any("obify will infer timing" in issue.message for issue in report.issues)


def test_inspect_reports_missing_generated_assets_with_commands(tmp_path: Path):
    video = tmp_path / "video"
    video.mkdir()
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
        "    title_card: Hello\n"
        "    still:\n"
        "      type: generated\n"
        "      output: assets/stills/s1.png\n"
        "      generation:\n"
        "        prompt: Product still\n"
        "    voiceover:\n"
        "      type: generated\n"
        "      output: assets/voiceover/s1.mp3\n"
        "      generation:\n"
        "        text: Hello.\n"
        "    visual:\n"
        "      type: generated_motion\n"
        "      source: assets/stills/s1.png\n"
        "      output: assets/motion/s1.mp4\n"
        "      generation:\n"
        "        preset: slow_product_push\n",
        encoding="utf-8",
    )

    report = inspect_video(video)

    assert not report.ok
    messages = [issue.message for issue in report.issues]
    assert any("run obify generate voiceover" in message for message in messages)
    assert any("run obify generate stills" in message for message in messages)
    assert any("run obify generate motion" in message for message in messages)


def test_inspect_ok_with_generated_assets_present(tmp_path: Path):
    video = tmp_path / "video"
    video.mkdir()
    (video / "assets" / "voiceover").mkdir(parents=True)
    (video / "assets" / "stills").mkdir(parents=True)
    (video / "assets" / "motion").mkdir(parents=True)
    (video / "assets" / "voiceover" / "s1.mp3").write_bytes(b"x")
    (video / "assets" / "stills" / "s1.png").write_bytes(b"x")
    (video / "assets" / "motion" / "s1.mp4").write_bytes(b"x")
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
        "    title_card: Hello\n"
        "    still:\n"
        "      type: generated\n"
        "      output: assets/stills/s1.png\n"
        "      generation:\n"
        "        prompt: Product still\n"
        "    voiceover:\n"
        "      type: generated\n"
        "      output: assets/voiceover/s1.mp3\n"
        "      generation:\n"
        "        text: Hello.\n"
        "    visual:\n"
        "      type: generated_motion\n"
        "      source: assets/stills/s1.png\n"
        "      output: assets/motion/s1.mp4\n"
        "      generation:\n"
        "        preset: slow_product_push\n",
        encoding="utf-8",
    )

    report = inspect_video(video)

    assert report.ok
