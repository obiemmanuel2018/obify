from pathlib import Path

import yaml

from obify.core.render_readiness import check_render_readiness
from obify.core.transcription import Transcription, Word


def _png_header(width: int, height: int) -> bytes:
    return (
        b"\x89PNG\r\n\x1a\n"
        b"\x00\x00\x00\rIHDR"
        + width.to_bytes(4, "big")
        + height.to_bytes(4, "big")
        + b"\x08\x02\x00\x00\x00"
        + b"\x00\x00\x00\x00"
    )


def _write_manifest(
    video: Path,
    *,
    include_sfx: bool = False,
    include_ambience: bool = False,
    write_ambience_asset: bool = True,
    ambience_bytes: bytes = b"ambience",
) -> None:
    (video / "assets" / "voiceover").mkdir(parents=True)
    (video / "assets" / "stills").mkdir(parents=True)
    (video / "assets" / "music").mkdir(parents=True)
    (video / "assets" / "sfx").mkdir(parents=True)
    (video / "assets" / "voiceover" / "s1.mp3").write_bytes(b"voice")
    (video / "assets" / "stills" / "s1.png").write_bytes(b"image")
    (video / "assets" / "music" / "bed.mp3").write_bytes(b"music")
    if include_sfx:
        (video / "assets" / "sfx" / "hit.mp3").write_bytes(b"sfx")
    if include_ambience and write_ambience_asset:
        (video / "assets" / "sfx" / "room-tone.mp3").write_bytes(ambience_bytes)
    audio = {
        "music": [
            {
                "path": "assets/music/bed.mp3",
                "start_sec": 0,
                "duration_sec": 2,
            }
        ]
    }
    if include_sfx:
        audio["sound_effects"] = [
            {
                "path": "assets/sfx/hit.mp3",
                "start_sec": 0.5,
                "duration_sec": 1,
            }
        ]
    if include_ambience:
        audio["ambience"] = [
            {
                "path": "assets/sfx/room-tone.mp3",
                "start_scene_id": "s1",
                "duration_sec": 2,
            }
        ]
    (video / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "Render Ready",
                "slug": "render-ready",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "s1",
                        "voiceover": "assets/voiceover/s1.mp3",
                        "title_card": "Hello",
                        "visual": {
                            "type": "still",
                            "path": "assets/stills/s1.png",
                        },
                    }
                ],
                "audio": audio,
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )


def test_render_readiness_ok_for_complete_assets(tmp_path: Path, monkeypatch):
    video = tmp_path / "video"
    video.mkdir()
    _write_manifest(video, include_sfx=True)
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda path: 2.0)

    report = check_render_readiness(video)

    assert report.ok
    assert report.scene_list is not None
    assert report.output_path == video / "output" / "render-ready.mp4"
    assert any("output folder will be created" in issue.message for issue in report.warnings)


def test_render_readiness_checks_ambience_assets(tmp_path: Path, monkeypatch):
    video = tmp_path / "video"
    video.mkdir()
    _write_manifest(video, include_ambience=True, ambience_bytes=b"")
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda path: 2.0)

    report = check_render_readiness(video)

    assert not report.ok
    assert any("ambience is empty" in issue.message for issue in report.errors)


def test_render_readiness_reports_empty_visual(tmp_path: Path, monkeypatch):
    video = tmp_path / "video"
    video.mkdir()
    _write_manifest(video)
    (video / "assets" / "stills" / "s1.png").write_bytes(b"")
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda path: 2.0)

    report = check_render_readiness(video)

    assert not report.ok
    assert any("still visual is empty" in issue.message for issue in report.errors)


def test_render_readiness_warns_for_audio_past_timeline(tmp_path: Path, monkeypatch):
    video = tmp_path / "video"
    video.mkdir()
    _write_manifest(video)
    manifest = yaml.safe_load((video / "manifest.yaml").read_text(encoding="utf-8"))
    manifest["audio"]["music"][0]["duration_sec"] = 9
    (video / "manifest.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda path: 2.0)

    report = check_render_readiness(video)

    assert report.ok
    assert any("extends past final frame" in issue.message for issue in report.warnings)


def test_render_readiness_uses_probed_voiceover_duration_without_timing_cache(
    tmp_path: Path,
    monkeypatch,
):
    video = tmp_path / "video"
    video.mkdir()
    _write_manifest(video)
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda path: 2.0)

    report = check_render_readiness(video)

    assert report.ok
    assert not any("voiceover timing cache" in issue.message for issue in report.issues)


def test_render_readiness_ignores_stale_voiceover_timing_cache(tmp_path: Path, monkeypatch):
    video = tmp_path / "video"
    video.mkdir()
    _write_manifest(video)
    cache = video / "cache" / "timing"
    cache.mkdir(parents=True)
    (cache / "voiceover.json").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "voiceovers": [
                    {
                        "scene_id": "s1",
                        "voiceover": "assets/voiceover/s1.mp3",
                        "duration_sec": 9.0,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda path: 2.0)

    report = check_render_readiness(video)

    assert report.ok
    assert not any("voiceover timing cache" in issue.message for issue in report.issues)


def test_render_readiness_accepts_implicit_visual_durations(tmp_path: Path, monkeypatch):
    video = tmp_path / "video"
    video.mkdir()
    _write_manifest(video)
    manifest = yaml.safe_load((video / "manifest.yaml").read_text(encoding="utf-8"))
    manifest["scenes"][0].pop("visual")
    manifest["scenes"][0]["visuals"] = [
        {"type": "still", "path": "assets/stills/s1.png"},
        {"type": "still", "path": "assets/stills/s1.png"},
    ]
    (video / "manifest.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda path: 2.0)
    monkeypatch.setattr(
        "obify.core.assembler.transcribe",
        lambda *args, **kwargs: Transcription(
            words=(
                Word(start=0.0, end=1.0, text="First."),
                Word(start=1.0, end=2.0, text="Second."),
            )
        ),
    )

    report = check_render_readiness(video)

    assert report.ok
    assert report.scene_list is not None
    assert [clip.duration_sec for clip in report.scene_list.scenes[0].visuals] == [1.0, 1.0]


def test_render_readiness_rejects_tiny_still_asset(tmp_path: Path, monkeypatch):
    video = tmp_path / "video"
    video.mkdir()
    _write_manifest(video)
    (video / "assets" / "stills" / "s1.png").write_bytes(_png_header(120, 120))
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda path: 2.0)

    report = check_render_readiness(video)

    assert not report.ok
    assert any("still visual is too small" in issue.message for issue in report.errors)


def test_render_readiness_warns_on_low_resolution_and_duplicate_stills(
    tmp_path: Path,
    monkeypatch,
):
    video = tmp_path / "video"
    video.mkdir()
    _write_manifest(video)
    image = _png_header(1280, 720)
    (video / "assets" / "stills" / "s1.png").write_bytes(image)
    (video / "assets" / "stills" / "s2.png").write_bytes(image)
    manifest = yaml.safe_load((video / "manifest.yaml").read_text(encoding="utf-8"))
    manifest["scenes"][0]["visuals"] = [
        {"type": "still", "path": "assets/stills/s1.png", "duration_sec": 1},
        {"type": "still", "path": "assets/stills/s2.png", "duration_sec": 1},
    ]
    manifest["scenes"][0].pop("visual")
    (video / "manifest.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda path: 2.0)

    report = check_render_readiness(video)

    assert report.ok
    assert any("below output resolution" in issue.message for issue in report.warnings)
    assert any("repeats an existing image" in issue.message for issue in report.warnings)
