from pathlib import Path

import pytest
import yaml

from obify.core.manifest.audit import audit_manifest


def _write_video(base: Path, *, n_visuals: int = 1, music: dict | None = None) -> Path:
    """Build a minimal valid manifest with n_visuals stills under one scene."""
    (base / "assets" / "voiceover").mkdir(parents=True)
    (base / "assets" / "stills").mkdir(parents=True)
    (base / "assets" / "music").mkdir(parents=True)
    (base / "assets" / "voiceover" / "scene-01.mp3").write_bytes(b"x")
    (base / "assets" / "music" / "cue.mp3").write_bytes(b"x")
    for i in range(1, n_visuals + 1):
        (base / "assets" / "stills" / f"shot-{i:02d}.png").write_bytes(b"x")

    visuals = [
        {"type": "still", "path": f"assets/stills/shot-{i:02d}.png"}
        for i in range(1, n_visuals + 1)
    ]
    manifest = {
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
                "visuals": visuals,
            },
        ],
    }
    if music:
        manifest["audio"] = {"music": [music]}
    (base / "manifest.yaml").write_text(
        yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8"
    )
    return base / "manifest.yaml"


def test_audit_manifest_passes_for_well_formed_manifest(tmp_path: Path, monkeypatch):
    manifest = _write_video(tmp_path, n_visuals=1)
    monkeypatch.setattr("obify.core.manifest.audit.probe_duration_sec", lambda p: 10.0)

    report = audit_manifest(manifest)

    assert report.ok
    assert report.issues == []


def test_audit_manifest_reports_explicit_visual_duration_mismatch(tmp_path: Path, monkeypatch):
    manifest = _write_video(tmp_path, n_visuals=1)
    data = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    data["scenes"][0]["visuals"][0]["duration_sec"] = 4.0
    manifest.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    monkeypatch.setattr("obify.core.manifest.audit.probe_duration_sec", lambda p: 10.0)

    report = audit_manifest(manifest)

    assert not report.ok
    assert any("visual durations total" in issue.message for issue in report.issues)


def test_audit_manifest_reports_missing_visual_file(tmp_path: Path, monkeypatch):
    """Visual paths that don't resolve to a real file under the asset root
    must surface as errors so the producer fixes the manifest before render."""
    manifest = _write_video(tmp_path, n_visuals=1)
    data = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    data["scenes"][0]["visuals"][0]["path"] = "assets/stills/does-not-exist.png"
    manifest.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    monkeypatch.setattr("obify.core.manifest.audit.probe_duration_sec", lambda p: 10.0)

    report = audit_manifest(manifest)

    assert not report.ok
    assert any("does-not-exist.png" in issue.message for issue in report.issues)


def test_audit_manifest_checks_looping_music_to_end(tmp_path: Path, monkeypatch):
    manifest = _write_video(
        tmp_path,
        n_visuals=1,
        music={
            "path": "assets/music/cue.mp3",
            "start_sec": 4,
            "extend_to": "end",
            "loop": True,
            "volume_db": -8,
        },
    )
    monkeypatch.setattr("obify.core.manifest.audit.probe_duration_sec", lambda p: 10.0)

    report = audit_manifest(manifest)

    assert report.ok
    assert report.music_cues[0].start_sec == pytest.approx(4.0)
    assert report.music_cues[0].duration_sec == pytest.approx(6.0)
    assert report.music_cues[0].end_sec == pytest.approx(10.0)
    assert report.music_cues[0].loop is True


def test_audit_report_to_markdown_omits_visual_anchors_section(tmp_path: Path, monkeypatch):
    """The Visual Anchors section was driven by the removed description
    field; the markdown report should no longer include it."""
    manifest = _write_video(tmp_path, n_visuals=1)
    monkeypatch.setattr("obify.core.manifest.audit.probe_duration_sec", lambda p: 10.0)

    md = audit_manifest(manifest).to_markdown()

    assert "Visual Anchors" not in md
    assert "## Music" in md
