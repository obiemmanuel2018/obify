"""Create the platform-specific update manifest that is signed in CI."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", required=True)
    parser.add_argument("--platform", required=True)
    parser.add_argument("--artifact", required=True, type=Path)
    parser.add_argument("--download-url", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    payload = {
        "version": args.version,
        "platform": args.platform,
        "artifact": {
            "name": args.artifact.name,
            "browser_download_url": args.download_url,
            "sha256": _sha256(args.artifact),
        },
    }
    args.output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _sha256(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


if __name__ == "__main__":
    main()
