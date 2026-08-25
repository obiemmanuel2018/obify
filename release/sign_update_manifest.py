"""Create the detached Ed25519 metadata signature used by the private updater."""

from __future__ import annotations

import argparse
import base64
import os
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    parser.add_argument("signature", type=Path)
    args = parser.parse_args()
    encoded_key = os.environ.get("OBIFY_UPDATE_SIGNING_KEY")
    if not encoded_key:
        raise SystemExit("OBIFY_UPDATE_SIGNING_KEY is required and must never be committed.")
    private_key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(encoded_key, validate=True))
    args.signature.write_bytes(base64.b64encode(private_key.sign(args.manifest.read_bytes())))


if __name__ == "__main__":
    main()
