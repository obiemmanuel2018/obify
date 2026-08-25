"""Download a release-owned FFmpeg archive only after checksum verification."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import shutil
import tempfile
from urllib.request import urlretrieve
import zipfile


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if len(args.sha256) != 64:
        raise SystemExit("FFmpeg SHA-256 must be 64 hexadecimal characters.")
    with tempfile.TemporaryDirectory() as temporary_dir:
        archive = Path(temporary_dir) / "ffmpeg.zip"
        urlretrieve(args.url, archive)  # nosec B310: release owner supplied URL is checksum-pinned
        actual = hashlib.sha256(archive.read_bytes()).hexdigest()
        if actual.casefold() != args.sha256.casefold():
            raise SystemExit("FFmpeg checksum mismatch; refusing to package the binary.")
        with zipfile.ZipFile(archive) as bundle:
            destination = args.output.resolve()
            if destination.exists():
                shutil.rmtree(destination)
            destination.mkdir(parents=True)
            _extract(bundle, destination)


def _extract(bundle: zipfile.ZipFile, destination: Path) -> None:
    for member in bundle.infolist():
        target = (destination / member.filename).resolve()
        if not target.is_relative_to(destination):
            raise SystemExit("FFmpeg archive contains an unsafe path.")
    bundle.extractall(destination)


if __name__ == "__main__":
    main()
