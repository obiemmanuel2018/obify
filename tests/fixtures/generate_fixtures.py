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


def main() -> None:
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


if __name__ == "__main__":
    sys.exit(main())
