from pathlib import Path

import yaml

from obify.core.render_readiness import check_render_readiness
from obify.generation.timing import VoiceoverTimingEntry, write_voiceover_timing_cache


def _write_manifest(video: Path, *, include_sfx: bool = False) -> None:
    (video / "assets" / "voiceover").mkdir(parents=True)
    (video / "assets" / "stills").mkdir(parents=True)
    (video / "assets" / "music").mkdir(parents=True)
    (video / "assets" / "sfx").mkdir(parents=True)
    (video / "assets" / "voiceover" / "s1.mp3").write_bytes(b"voice")
    (video / "assets" / "stills" / "s1.png").write_bytes(b"image")
    (video / "assets" / "music" / "bed.mp3").write_bytes(b"music")
    if include_sfx:
        (video / "assets" / "sfx" / "hit.mp3").write_bytes(b"sfx")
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


def test_render_readiness_warns_when_voiceover_timing_cache_missing(tmp_path: Path, monkeypatch):
    video = tmp_path / "video"
    video.mkdir()
    _write_manifest(video)
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda path: 2.0)

    report = check_render_readiness(video)

    assert report.ok
    assert any("voiceover timing cache is missing" in issue.message for issue in report.warnings)


def test_render_readiness_errors_when_voiceover_timing_cache_drifts(tmp_path: Path, monkeypatch):
    video = tmp_path / "video"
    video.mkdir()
    _write_manifest(video)
    write_voiceover_timing_cache(
        video,
        [
            VoiceoverTimingEntry(
                scene_id="s1",
                voiceover="assets/voiceover/s1.mp3",
                duration_sec=9.0,
            )
        ],
    )
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda path: 2.0)

    report = check_render_readiness(video)

    assert not report.ok
    assert any("differs from measured scene duration" in issue.message for issue in report.errors)


def test_render_readiness_accepts_matching_voiceover_timing_cache(tmp_path: Path, monkeypatch):
    video = tmp_path / "video"
    video.mkdir()
    _write_manifest(video)
    write_voiceover_timing_cache(
        video,
        [
            VoiceoverTimingEntry(
                scene_id="s1",
                voiceover="assets/voiceover/s1.mp3",
                duration_sec=2.0,
            )
        ],
    )
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda path: 2.0)

    report = check_render_readiness(video)

    assert report.ok
    assert not any("voiceover timing cache" in issue.message for issue in report.issues)
