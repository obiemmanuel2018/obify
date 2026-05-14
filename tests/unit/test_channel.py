from pathlib import Path

from obify.core.manifest import load_manifest


def test_channel_defaults_merge_into_manifest(tmp_path: Path):
    channel = tmp_path / "channels" / "c"
    video = channel / "videos" / "v"
    video.mkdir(parents=True)
    channel.joinpath("channel.yaml").write_text(
        "defaults:\n"
        "  output:\n"
        "    style: cinematic\n"
        "    default_ken_burns: subtle_zoom_in\n"
        "    ken_burns_quality: premium\n",
        encoding="utf-8",
    )
    video.joinpath("manifest.yaml").write_text(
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
        "    visual:\n"
        "      type: still\n"
        "      path: img.png\n",
        encoding="utf-8",
    )
    spec = load_manifest(video / "manifest.yaml")
    assert spec.output.style == "cinematic"
    assert spec.output.default_ken_burns == "subtle_zoom_in"
    assert spec.output.ken_burns_quality == "premium"
