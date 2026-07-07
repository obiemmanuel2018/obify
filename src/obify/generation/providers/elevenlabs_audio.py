"""ElevenLabs music and sound-effect providers for the V2 asset contract."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from obify.domain import AssetRef, AssetRequest


AudioKind = Literal["music", "sfx"]


class ElevenLabsAudioProviderError(RuntimeError):
    """Raised when a requested music or SFX asset cannot be generated."""


class ElevenLabsAudioClient(Protocol):
    def generate(self, *, kind: AudioKind, prompt: str, duration_sec: float | None, output_path: Path) -> None:
        """Write generated audio to output_path."""


@dataclass(frozen=True)
class ElevenLabsHttpAudioClient:
    """HTTP transport for the distinct ElevenLabs music and SFX endpoints."""

    api_key: str | None = None
    base_url: str = "https://api.elevenlabs.io/v1"

    def generate(self, *, kind: AudioKind, prompt: str, duration_sec: float | None, output_path: Path) -> None:
        api_key = self.api_key
        if not api_key:
            raise ElevenLabsAudioProviderError("missing ElevenLabs API key in settings.yaml")
        endpoint, payload = _request_for(kind, prompt, duration_sec)
        request = Request(
            f"{self.base_url}{endpoint}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"xi-api-key": api_key, "Content-Type": "application/json", "Accept": "audio/mpeg"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=180) as response:  # noqa: S310 - configured official provider endpoint.
                output_path.write_bytes(response.read())
        except HTTPError as exc:
            detail = _http_error_detail(exc)
            raise ElevenLabsAudioProviderError(
                f"ElevenLabs {kind} request failed: HTTP {exc.code}{detail}"
            ) from exc
        except URLError as exc:
            raise ElevenLabsAudioProviderError(f"ElevenLabs {kind} request failed: {exc.reason}") from exc
        except TimeoutError as exc:
            raise ElevenLabsAudioProviderError(f"ElevenLabs {kind} request timed out while reading audio") from exc


@dataclass(frozen=True)
class ElevenLabsAudioProvider:
    """AssetStage-compatible music/SFX provider with transparent metadata."""

    client: ElevenLabsAudioClient
    kind: AudioKind
    name: str = "elevenlabs"

    def output_suffix(self, request: AssetRequest) -> str:
        return ".mp3"

    def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
        if request.kind != self.kind:
            raise ElevenLabsAudioProviderError(f"{self.kind} provider cannot generate {request.kind!r}")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        prompt = _instrumental_music_prompt(request.prompt or "") if self.kind == "music" else request.prompt or ""
        self.client.generate(
            kind=self.kind,
            prompt=prompt,
            duration_sec=request.duration_sec,
            output_path=output_path,
        )
        if not output_path.exists():
            raise ElevenLabsAudioProviderError(f"{request.request_id}: provider did not write {output_path}")
        return AssetRef(
            asset_id=request.request_id,
            kind=request.kind,
            path=output_path.as_posix(),
            scene_id=request.scene_id,
            beat_id=request.beat_id,
            duration_sec=request.duration_sec,
            metadata={
                "provider": self.name,
                "generator": f"elevenlabs_{self.kind}",
                "placeholder": False,
                "source_request_id": request.request_id,
            },
        )


def _request_for(kind: AudioKind, prompt: str, duration_sec: float | None) -> tuple[str, dict[str, object]]:
    if kind == "music":
        payload: dict[str, object] = {"prompt": _instrumental_music_prompt(prompt)}
        if duration_sec is not None:
            payload["music_length_ms"] = max(1_000, round(duration_sec * 1_000))
        return "/music", payload
    payload = {"text": prompt}
    if duration_sec is not None:
        payload["duration_seconds"] = min(30.0, max(0.5, duration_sec))
    return "/sound-generation", payload


def _instrumental_music_prompt(prompt: str) -> str:
    policy = "Instrumental score only. No vocals, no singing, no lyrics, no spoken words, no choir, no humming."
    clean = " ".join(str(prompt or "").split()).strip()
    lower = clean.lower()
    if "instrumental" in lower and "no vocals" in lower and "no lyrics" in lower:
        return clean
    return f"{clean}. {policy}" if clean else policy


def _http_error_detail(exc: HTTPError) -> str:
    try:
        body = exc.read().decode("utf-8", errors="replace").strip()
    except Exception:
        return ""
    if not body:
        return ""
    single_line = " ".join(body.split())
    if len(single_line) > 500:
        single_line = f"{single_line[:497]}..."
    return f" - {single_line}"
