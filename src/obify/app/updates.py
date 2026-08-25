"""Private-release metadata and explicit-update helpers.

Download and installer execution deliberately remain outside this module: the UI must obtain
creator approval before opening the authenticated browser release page.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import json
from typing import Any
from urllib.request import Request, urlopen

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from obify.app.credentials import CredentialStore


GITHUB_RELEASE_TOKEN_NAME = "github.release.read"


class UpdateError(ValueError):
    """Raised when release metadata is absent, unauthenticated, or untrusted."""


@dataclass(frozen=True)
class ReleaseArtifact:
    name: str
    version: str
    platform: str
    url: str
    sha256: str
    release_notes: str


def store_release_token(store: CredentialStore, token: str) -> None:
    """Persist only the GitHub token required to read private release metadata."""

    store.set(GITHUB_RELEASE_TOKEN_NAME, token)


def fetch_latest_release(
    *, repository: str,
    token: str,
    platform: str,
    public_key_base64: str,
) -> ReleaseArtifact:
    """Fetch and verify the signed per-platform release manifest from GitHub Releases."""

    request = Request(
        f"https://api.github.com/repos/{repository}/releases/latest",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with urlopen(request, timeout=15) as response:  # nosec B310: fixed GitHub API origin
            release = json.loads(response.read().decode("utf-8"))
    except OSError as exc:
        raise UpdateError("Could not check the private Obify release feed.") from exc
    assets = {str(item.get("name")): item for item in release.get("assets", ()) if isinstance(item, dict)}
    manifest_asset = assets.get(f"obify-update-{platform}.json")
    signature_asset = assets.get(f"obify-update-{platform}.sig")
    if not manifest_asset or not signature_asset:
        raise UpdateError("This release has no signed update metadata for this platform.")
    manifest = _download_asset(manifest_asset, token)
    signature = _download_asset(signature_asset, token)
    _verify_manifest(manifest, signature, public_key_base64)
    return _parse_manifest(manifest, platform, str(release.get("body") or ""))


def verify_download(path_data: bytes, expected_sha256: str) -> bool:
    return hashlib.sha256(path_data).hexdigest() == expected_sha256.casefold()


def _download_asset(asset: dict[str, Any], token: str) -> bytes:
    url = asset.get("url")
    if not isinstance(url, str):
        raise UpdateError("Release metadata contains an invalid asset URL.")
    request = Request(
        url,
        headers={
            "Accept": "application/octet-stream",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with urlopen(request, timeout=30) as response:  # nosec B310: asset URL originates from GitHub API
            return response.read()
    except OSError as exc:
        raise UpdateError("Could not download signed Obify update metadata.") from exc


def _verify_manifest(manifest: bytes, signature: bytes, public_key_base64: str) -> None:
    try:
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key_base64, validate=True))
        key.verify(base64.b64decode(signature, validate=True), manifest)
    except (ValueError, InvalidSignature) as exc:
        raise UpdateError("The Obify update manifest signature is invalid.") from exc


def _parse_manifest(manifest: bytes, platform: str, release_notes: str) -> ReleaseArtifact:
    try:
        value = json.loads(manifest.decode("utf-8"))
        artifact = value["artifact"]
        if value["platform"] != platform or not isinstance(artifact, dict):
            raise ValueError
        sha256 = str(artifact["sha256"])
        if len(sha256) != 64 or any(char not in "0123456789abcdef" for char in sha256.casefold()):
            raise ValueError
        return ReleaseArtifact(
            name=str(artifact["name"]),
            version=str(value["version"]),
            platform=platform,
            url=str(artifact["browser_download_url"]),
            sha256=sha256.casefold(),
            release_notes=release_notes,
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise UpdateError("The signed Obify update manifest has an invalid format.") from exc
