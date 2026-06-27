"""ElevenLabs narration adapter with real-duration verification."""

from __future__ import annotations

import base64
import json
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from obify.domain import ScriptPlan, VoiceoverPlan


class ElevenLabsProviderError(RuntimeError):
    """Raised when narration cannot be generated and measured reliably."""


class ElevenLabsVoiceClient(Protocol):
    def synthesize(self, *, text: str, voice_id: str, model: str, output_path: Path) -> dict[str, object] | None:
        """Write narration and return direct provider timing when available."""

    def align(self, *, text: str, audio_path: Path) -> dict[str, object] | None:
        """Return provider word alignment for generated narration."""


@dataclass(frozen=True)
class ElevenLabsHttpVoiceClient:
    api_key: str | None = None
    base_url: str = "https://api.elevenlabs.io/v1"

    def synthesize(self, *, text: str, voice_id: str, model: str, output_path: Path) -> dict[str, object] | None:
        api_key = self.api_key
        if not api_key:
            raise ElevenLabsProviderError("missing ElevenLabs API key in settings.yaml")
        payload = json.dumps({"text": text, "model_id": model}).encode("utf-8")
        request = Request(
            f"{self.base_url}/text-to-speech/{voice_id}/with-timestamps",
            data=payload,
            headers={"xi-api-key": api_key, "Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=120) as response:  # noqa: S310 - configured official provider endpoint.
                raw = response.read()
        except HTTPError as exc:
            raise ElevenLabsProviderError(f"ElevenLabs narration request failed: HTTP {exc.code}") from exc
        except URLError as exc:
            raise ElevenLabsProviderError(f"ElevenLabs narration request failed: {exc.reason}") from exc
        except TimeoutError as exc:
            raise ElevenLabsProviderError("ElevenLabs narration request timed out while reading audio") from exc
        try:
            payload = json.loads(raw.decode("utf-8"))
            audio_base64 = payload["audio_base64"]
            audio = base64.b64decode(audio_base64, validate=True)
        except (KeyError, TypeError, ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ElevenLabsProviderError("ElevenLabs timestamped narration response was invalid") from exc
        if not audio:
            raise ElevenLabsProviderError("ElevenLabs timestamped narration response contained no audio")
        output_path.write_bytes(audio)
        alignment = payload.get("normalized_alignment") or payload.get("alignment")
        return alignment if isinstance(alignment, dict) else None

    def align(self, *, text: str, audio_path: Path) -> dict[str, object] | None:
        api_key = self.api_key
        if not api_key:
            raise ElevenLabsProviderError("missing ElevenLabs API key in settings.yaml")
        text = text.strip()
        if not text:
            return None
        boundary = f"----obify-elevenlabs-{uuid.uuid4().hex}"
        request = Request(
            f"{self.base_url}/forced-alignment",
            data=_multipart_form_data(
                boundary=boundary,
                fields={"text": text},
                files={"file": (audio_path.name, "audio/mpeg", audio_path.read_bytes())},
            ),
            headers={
                "xi-api-key": api_key,
                "Accept": "application/json",
                "Content-Type": f"multipart/form-data; boundary={boundary}",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=120) as response:  # noqa: S310 - configured official provider endpoint.
                raw = response.read()
        except HTTPError as exc:
            raise ElevenLabsProviderError(f"ElevenLabs forced alignment request failed: HTTP {exc.code}") from exc
        except URLError as exc:
            raise ElevenLabsProviderError(f"ElevenLabs forced alignment request failed: {exc.reason}") from exc
        except TimeoutError as exc:
            raise ElevenLabsProviderError("ElevenLabs forced alignment request timed out") from exc
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ElevenLabsProviderError("ElevenLabs forced alignment returned invalid JSON") from exc
        return _compact_forced_alignment(data)


@dataclass(frozen=True)
class ElevenLabsVoiceoverProvider:
    client: ElevenLabsVoiceClient
    voice_id: str
    model: str
    ffprobe_exe: str = "ffprobe"
    name: str = "elevenlabs"

    def output_suffix(self) -> str:
        return ".mp3"

    def synthesize(self, script: ScriptPlan, output_path: Path) -> VoiceoverPlan:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        text = _voiceover_text(script)
        direct_alignment = self.client.synthesize(text=text, voice_id=self.voice_id, model=self.model, output_path=output_path)
        duration_sec = _probe_duration(output_path, self.ffprobe_exe)
        forced_alignment = None if direct_alignment is not None else self.client.align(text=text, audio_path=output_path)
        if direct_alignment is None and not forced_alignment:
            raise ElevenLabsProviderError("ElevenLabs forced alignment returned no usable word timing")
        _write_alignment_sidecar(output_path, alignment=direct_alignment, forced_alignment=forced_alignment)
        return VoiceoverPlan(
            asset_id="voiceover-main",
            path=output_path.as_posix(),
            duration_sec=duration_sec,
            provider=self.name,
            voice_id=self.voice_id,
            metadata={
                "model": self.model,
                "placeholder": False,
                "duration_source": "ffprobe",
                "alignment_source": "elevenlabs_character_alignment" if direct_alignment else "elevenlabs_forced_alignment",
                "forced_alignment": forced_alignment,
                "alignment": direct_alignment,
            },
        )

    def align_existing(self, script: ScriptPlan, output_path: Path) -> VoiceoverPlan:
        """Recover mandatory word timing for a cached narration without re-synthesizing it."""
        text = _voiceover_text(script)
        forced_alignment = self.client.align(text=text, audio_path=output_path)
        if not forced_alignment:
            raise ElevenLabsProviderError("ElevenLabs forced alignment returned no usable word timing")
        _write_alignment_sidecar(output_path, forced_alignment=forced_alignment)
        return VoiceoverPlan(
            asset_id="voiceover-main",
            path=output_path.as_posix(),
            duration_sec=_probe_duration(output_path, self.ffprobe_exe),
            provider=self.name,
            voice_id=self.voice_id,
            metadata={
                "model": self.model,
                "placeholder": False,
                "cached": True,
                "cache_policy": "reuse_existing_audio_recovered_alignment",
                "duration_source": "ffprobe",
                "alignment_source": "elevenlabs_forced_alignment" if forced_alignment else None,
                "forced_alignment": forced_alignment,
            },
        )


def _probe_duration(path: Path, executable: str) -> float:
    command = [executable, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)]
    try:
        result = subprocess.run(command, check=True, capture_output=True, text=True, timeout=30)
        return round(float(result.stdout.strip()), 3)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise ElevenLabsProviderError(f"could not measure generated voiceover duration with {executable}: {exc}") from exc


def _compact_forced_alignment(value: object) -> dict[str, object] | None:
    if not isinstance(value, dict):
        return None
    raw_words = value.get("words")
    if not isinstance(raw_words, list):
        return None
    words: list[dict[str, object]] = []
    for raw_word in raw_words:
        if not isinstance(raw_word, dict):
            continue
        try:
            text = str(raw_word["text"])
            start = float(raw_word["start"])
            end = float(raw_word["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if not text.strip():
            continue
        words.append({"text": text, "start": start, "end": end})
    if not words:
        return None
    payload: dict[str, object] = {"words": words}
    try:
        payload["loss"] = float(value["loss"])
    except (KeyError, TypeError, ValueError):
        pass
    return payload


def _write_alignment_sidecar(
    output_path: Path,
    *,
    alignment: dict[str, object] | None = None,
    forced_alignment: dict[str, object] | None = None,
) -> None:
    if alignment is None and forced_alignment is None:
        return
    sidecar = output_path.with_suffix(output_path.suffix + ".alignment.json")
    payload: dict[str, object] = {}
    if alignment is not None:
        payload["alignment"] = alignment
    if forced_alignment is not None:
        payload["forced_alignment"] = forced_alignment
    sidecar.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False),
        encoding="utf-8",
    )


def _voiceover_text(script: ScriptPlan) -> str:
    return "\n\n".join(_segment_voiceover_text(segment) for segment in script.segments)


def _segment_voiceover_text(segment) -> str:
    value = segment.metadata.get("tts_text") if isinstance(segment.metadata, dict) else None
    if isinstance(value, str) and value.strip():
        return value.strip()
    return segment.text


def _multipart_form_data(
    *,
    boundary: str,
    fields: dict[str, str],
    files: dict[str, tuple[str, str, bytes]],
) -> bytes:
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.extend(
            [
                f"--{boundary}\r\n".encode("utf-8"),
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8"),
                value.encode("utf-8"),
                b"\r\n",
            ]
        )
    for name, (filename, content_type, content) in files.items():
        chunks.extend(
            [
                f"--{boundary}\r\n".encode("utf-8"),
                (
                    f'Content-Disposition: form-data; name="{name}"; '
                    f'filename="{filename}"\r\n'
                ).encode("utf-8"),
                f"Content-Type: {content_type}\r\n\r\n".encode("utf-8"),
                content,
                b"\r\n",
            ]
        )
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks)
