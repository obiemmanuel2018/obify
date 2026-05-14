from pathlib import Path
import json

import yaml

from obify.core.manifest.inspect import inspect_manifest


def _write_inspect_video(base: Path) -> Path:
    (base / "assets" / "voiceover").mkdir(parents=True)
    (base / "assets" / "stills").mkdir(parents=True)
    (base / "assets" / "music").mkdir(parents=True)
    (base / "cache" / "manifest").mkdir(parents=True)
    (base / "assets" / "voiceover" / "scene-01.mp3").write_bytes(b"x")
    (base / "assets" / "voiceover" / "scene-02.mp3").write_bytes(b"x")
    (base / "assets" / "stills" / "shot-01.png").write_bytes(b"x")
    (base / "assets" / "stills" / "shot-02.png").write_bytes(b"x")
    (base / "assets" / "stills" / "shot-03.png").write_bytes(b"x")
    (base / "assets" / "music" / "cue.mp3").write_bytes(b"x")
    (base / "manifest.yaml").write_text(
        yaml.safe_dump({
            "version": 1,
            "title": "Test",
            "slug": "test",
            "output": {
                "resolution": "1920x1080",
                "framerate": 30,
                "format": "mp4",
                "codec": "h264",
            },
            "scenes": [
                {
                    "id": "scene-01",
                    "voiceover": "assets/voiceover/scene-01.mp3",
                    "visuals": [
                        {
                            "type": "still",
                            "path": "assets/stills/shot-01.png",
                            "duration_sec": 2.0,
                        },
                        {
                            "type": "still",
                            "path": "assets/stills/shot-01.png",
                            "duration_sec": 2.0,
                        },
                    ],
                },
                {
                    "id": "scene-02",
                    "voiceover": "assets/voiceover/scene-02.mp3",
                    "visuals": [
                        {
                            "type": "still",
                            "path": "assets/stills/shot-02.png",
                            "duration_sec": 3.0,
                        },
                        {
                            "type": "still",
                            "path": "assets/stills/shot-01.png",
                            "duration_sec": 2.0,
                        },
                    ],
                },
            ],
            "audio": {
                "music": [{
                    "path": "assets/music/cue.mp3",
                    "volume_db": -14.0,
                    "start_sec": 1.0,
                    "duration_sec": 6.0,
                }],
            },
        }, sort_keys=False),
        encoding="utf-8",
    )
    (base / "cache" / "manifest" / "episode-analysis.json").write_text(
        json.dumps({
            "scenes": [
                {"id": "scene-01", "duration_sec": 4.0},
                {"id": "scene-02", "duration_sec": 5.0},
            ],
        }),
        encoding="utf-8",
    )
    (base / "cache" / "manifest" / "shot-plan.json").write_text(
        json.dumps({
            "scenes": [{
                "scene_id": "scene-01",
                "shots": [{
                    "asset_path": "assets/stills/shot-01.png",
                    "fit_score": 0.62,
                    "reason": "symbolic fallback",
                }],
            }],
        }),
        encoding="utf-8",
    )
    return base


def test_inspect_manifest_reports_quality_signals(tmp_path: Path, monkeypatch):
    video = _write_inspect_video(tmp_path)
    monkeypatch.setattr("obify.core.manifest.context.probe_duration_sec", lambda path: 1.0)

    report = inspect_manifest(video, reuse_threshold=3)

    assert report.coverage_label == "2/3"
    assert report.omitted_local_visual_assets == ["assets/stills/shot-03.png"]
    assert report.reused_visuals[0].path == "assets/stills/shot-01.png"
    assert report.reused_visuals[0].count == 3
    assert report.low_fit_shots[0].fit_score == 0.62
    assert all(item.delta_sec == 0 for item in report.scene_timings)
    assert report.music_timings[0].ends_at_final_shot_start is True
