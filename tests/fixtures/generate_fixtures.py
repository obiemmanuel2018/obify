"""Generate a tiny test video project. Run once: python tests/fixtures/generate_fixtures.py"""
import struct
import subprocess
import sys
import zlib
from pathlib import Path


def _png_solid(path: Path, w: int, h: int, rgb: tuple[int, int, int]) -> None:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
    raw = b""
    for _ in range(h):
        raw += b"\x00" + bytes(rgb) * w
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    idat = zlib.compress(raw, 9)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")
    path.write_bytes(png)


def _silent_mp3(path: Path, duration_sec: float) -> None:
    # ffmpeg required
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"anullsrc=r=44100:cl=mono",
        "-t", str(duration_sec),
        "-q:a", "9",
        str(path),
    ]
    subprocess.run(cmd, check=True, capture_output=True)


def generate_tiny_video() -> None:
    root = Path(__file__).parent / "tiny-video"
    (root / "assets" / "voiceover").mkdir(parents=True, exist_ok=True)
    (root / "assets" / "stills").mkdir(parents=True, exist_ok=True)
    (root / "assets" / "motion").mkdir(parents=True, exist_ok=True)

    _silent_mp3(root / "assets" / "voiceover" / "scene-01.mp3", 2.0)
    _silent_mp3(root / "assets" / "voiceover" / "scene-02.mp3", 3.0)
    _png_solid(root / "assets" / "stills" / "scene-01.png", 256, 256, (200, 0, 0))
    _png_solid(root / "assets" / "stills" / "scene-02.png", 256, 256, (0, 200, 0))

    manifest = """version: 1
title: "Tiny Test"
slug: tiny-test

output:
  resolution: 1920x1080
  framerate: 30
  format: mp4
  codec: h264

scenes:
  - id: scene-01
    voiceover: assets/voiceover/scene-01.mp3
    visual:
      type: still
      path: assets/stills/scene-01.png

  - id: scene-02
    voiceover: assets/voiceover/scene-02.mp3
    visual:
      type: still
      path: assets/stills/scene-02.png
"""
    (root / "manifest.yaml").write_text(manifest)
    print(f"generated {root}")


def generate_multi_feature_video() -> None:
    root = Path(__file__).parent / "multi-feature-video"
    (root / "assets" / "voiceover").mkdir(parents=True, exist_ok=True)
    (root / "assets" / "stills").mkdir(parents=True, exist_ok=True)
    (root / "assets" / "music").mkdir(parents=True, exist_ok=True)

    # Voiceovers: scene-01 ~3s, scene-02 ~5s (total ~8s)
    _silent_mp3(root / "assets" / "voiceover" / "scene-01.mp3", 3.0)
    _silent_mp3(root / "assets" / "voiceover" / "scene-02.mp3", 5.0)

    # Music cues: cue-1 ~5s (spans scene 1 + early scene 2), cue-2 ~3s (late scene 2)
    _silent_mp3(root / "assets" / "music" / "cue-1.mp3", 5.0)
    _silent_mp3(root / "assets" / "music" / "cue-2.mp3", 3.0)

    # Stills: distinct solid colours so they're visually distinguishable
    _png_solid(root / "assets" / "stills" / "scene-01.png",  256, 256, (200, 0,   0))
    _png_solid(root / "assets" / "stills" / "scene-02a.png", 256, 256, (0,   200, 0))
    _png_solid(root / "assets" / "stills" / "scene-02b.png", 256, 256, (0,   0,   200))

    manifest = """version: 1
title: "Multi-feature test"
slug: multi-feature-test

output:
  resolution: 1920x1080
  framerate: 30
  format: mp4
  codec: h264

scenes:
  - id: scene-01
    voiceover: assets/voiceover/scene-01.mp3
    visual:
      type: still
      path: assets/stills/scene-01.png

  - id: scene-02
    voiceover: assets/voiceover/scene-02.mp3
    visuals:
      - type: still
        path: assets/stills/scene-02a.png
        duration_sec: 2.5
      - type: still
        path: assets/stills/scene-02b.png
    transition_in: cut

audio:
  voiceover_gain_db: 0
  music:
    - path: assets/music/cue-1.mp3
      start_sec: 0
      volume_db: -12
      fade_in_sec: 0.5
      fade_out_sec: 0.5
    - path: assets/music/cue-2.mp3
      start_sec: 5
      volume_db: -10
      fade_in_sec: 0.3
      fade_out_sec: 0.3
"""
    (root / "manifest.yaml").write_text(manifest)
    print(f"generated {root}")


def main() -> None:
    generate_tiny_video()
    generate_multi_feature_video()


if __name__ == "__main__":
    sys.exit(main())
