from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from obify.core.settings import (
    ElevenLabsMusicProviderSettings,
    ElevenLabsProviderSettings,
    ElevenLabsSoundEffectsProviderSettings,
)
from obify.generation.errors import NonRetryableProviderError, RetryableProviderError
from obify.generation.models import GenerationJob
from obify.generation.providers.base import ProgressCallback, ProviderResult, emit_progress

ELEVENLABS_SFX_MAX_TEXT_CHARS = 450
ELEVENLABS_TTS_CONTEXT_UNSUPPORTED_MODELS = {
    "eleven_text_to_sound_v2",
    "eleven_text_to_sound_v2",
}


@dataclass(frozen=True)
class ElevenLabsVoiceProvider:
    settings: ElevenLabsProviderSettings
    timeout_sec: int = 120

    def generate_voiceover(
        self,
        job: GenerationJob,
        *,
        progress_callback: ProgressCallback | None = None,
    ) -> ProviderResult:
        api_key = os.environ.get(self.settings.api_key_env)
        if not api_key:
            raise NonRetryableProviderError(
                f"missing API key env var {self.settings.api_key_env}"
            )
        if not job.prompt or not job.prompt.strip():
            raise NonRetryableProviderError(
                f"voiceover job {job.scene_id!r} requires text"
            )

        voice_id = str(job.params.get("voice") or self.settings.voice_id)
        model_id = str(job.model or self.settings.model_id)
        url = (
            f"{self.settings.base_url}/v1/text-to-speech/"
            f"{quote(voice_id, safe='')}"
        )
        payload = {
            "text": job.prompt,
            "model_id": model_id,
        }
        if _supports_voiceover_context(model_id):
            if previous_text := _optional_text_param(job.params.get("previous_text")):
                payload["previous_text"] = previous_text
            if next_text := _optional_text_param(job.params.get("next_text")):
                payload["next_text"] = next_text
        
        _emit_provider_progress(
            progress_callback,
            job,
            provider="elevenlabs",
            event="provider_request",
            stage="submitting voiceover request",
            model_id=model_id,
            voice_id=voice_id,
        )
        request = Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Accept": "audio/mpeg",
                "Content-Type": "application/json",
                "xi-api-key": api_key,
            },
            method="POST",
        )

        try:
            with urlopen(request, timeout=self.timeout_sec) as response:
                audio = response.read()
                request_id = response.headers.get("request-id")
        except HTTPError as exc:
            detail = _read_error(exc)
            if exc.code in {408, 409, 429, 500, 502, 503, 504}:
                raise RetryableProviderError(
                    f"ElevenLabs HTTP {exc.code}: {detail}"
                ) from exc
            raise NonRetryableProviderError(
                f"ElevenLabs HTTP {exc.code}: {detail}"
            ) from exc
        except URLError as exc:
            raise RetryableProviderError(f"ElevenLabs request failed: {exc}") from exc

        if not audio:
            raise RetryableProviderError("ElevenLabs returned empty audio")
        job.output_path.parent.mkdir(parents=True, exist_ok=True)
        job.output_path.write_bytes(audio)
        forced_alignment = self.align_voiceover(job)
        _emit_provider_progress(
            progress_callback,
            job,
            provider="elevenlabs",
            event="provider_completed",
            stage="voiceover saved",
            model_id=model_id,
            voice_id=voice_id,
        )
        return ProviderResult(
            output_path=str(job.output_path),
            provider_job_id=request_id,
            metadata={
                "voice_id": voice_id,
                "model_id": model_id,
                "forced_alignment": forced_alignment,
                "alignment_source": "elevenlabs_forced_alignment"
                if forced_alignment is not None
                else None,
            },
        )

    def align_voiceover(self, job: GenerationJob) -> dict[str, object] | None:
        api_key = os.environ.get(self.settings.api_key_env)
        if not api_key:
            raise NonRetryableProviderError(
                f"missing API key env var {self.settings.api_key_env}"
            )
        transcript = str(job.params.get("voiceover_text") or job.prompt or "")
        forced_alignment = _force_align_voiceover(
            base_url=self.settings.base_url,
            api_key=api_key,
            audio_path=job.output_path,
            text=transcript,
            timeout_sec=self.timeout_sec,
        )
        if forced_alignment is None:
            raise NonRetryableProviderError(
                f"ElevenLabs forced alignment returned no words for {job.scene_id}"
            )
        _write_alignment_sidecar(
            job.output_path,
            forced_alignment=forced_alignment,
        )
        return forced_alignment


@dataclass(frozen=True)
class ElevenLabsMusicProvider:
    settings: ElevenLabsMusicProviderSettings
    timeout_sec: int = 600

    def generate_music(
        self,
        job: GenerationJob,
        *,
        progress_callback: ProgressCallback | None = None,
    ) -> ProviderResult:
        api_key = os.environ.get(self.settings.api_key_env)
        if not api_key:
            raise NonRetryableProviderError(
                f"missing API key env var {self.settings.api_key_env}"
            )
        if not job.prompt or not job.prompt.strip():
            raise NonRetryableProviderError(
                f"music job {job.scene_id!r} requires a prompt"
            )

        model_id = str(job.model or self.settings.model_id)
        output_format = str(job.params.get("output_format") or self.settings.output_format)
        payload = {
            "prompt": job.prompt,
            "model_id": model_id,
            "force_instrumental": bool(
                job.params.get("force_instrumental", self.settings.force_instrumental)
            ),
        }
        
        duration_sec = job.params.get("duration_sec")
        if duration_sec is not None:
            payload["music_length_ms"] = _music_length_ms(duration_sec)
        if job.params.get("seed") is not None:
            raise NonRetryableProviderError(
                "ElevenLabs Music does not support seed with prompt-based generation"
            )

        _emit_provider_progress(
            progress_callback,
            job,
            provider="elevenlabs_music",
            event="provider_request",
            stage="submitting music request",
            model_id=model_id,
            output_format=output_format,
        )
        request = Request(
            f"{self.settings.base_url}/v1/music?output_format={quote(output_format, safe='')}",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Accept": "audio/mpeg",
                "Content-Type": "application/json",
                "xi-api-key": api_key,
            },
            method="POST",
        )

        try:
            with urlopen(request, timeout=self.timeout_sec) as response:
                audio = response.read()
                song_id = response.headers.get("song-id")
                request_id = response.headers.get("request-id")
        except HTTPError as exc:
            detail = _read_error(exc)
            if exc.code in {408, 409, 429, 500, 502, 503, 504}:
                raise RetryableProviderError(
                    f"ElevenLabs Music HTTP {exc.code}: {detail}"
                ) from exc
            raise NonRetryableProviderError(
                f"ElevenLabs Music HTTP {exc.code}: {detail}"
            ) from exc
        except URLError as exc:
            raise RetryableProviderError(f"ElevenLabs Music request failed: {exc}") from exc

        if not audio:
            raise RetryableProviderError("ElevenLabs Music returned empty audio")
        job.output_path.parent.mkdir(parents=True, exist_ok=True)
        job.output_path.write_bytes(audio)
        _emit_provider_progress(
            progress_callback,
            job,
            provider="elevenlabs_music",
            event="provider_completed",
            stage="music saved",
            model_id=model_id,
            output_format=output_format,
        )
        return ProviderResult(
            output_path=str(job.output_path),
            provider_job_id=song_id or request_id,
            metadata={
                "model_id": model_id,
                "output_format": output_format,
                "song_id": song_id,
            },
        )


@dataclass(frozen=True)
class ElevenLabsSoundEffectsProvider:
    settings: ElevenLabsSoundEffectsProviderSettings
    timeout_sec: int = 180

    def generate_sound_effect(
        self,
        job: GenerationJob,
        *,
        progress_callback: ProgressCallback | None = None,
    ) -> ProviderResult:
        api_key = os.environ.get(self.settings.api_key_env)
        if not api_key:
            raise NonRetryableProviderError(
                f"missing API key env var {self.settings.api_key_env}"
            )
        if not job.prompt or not job.prompt.strip():
            raise NonRetryableProviderError(
                f"sound effect job {job.scene_id!r} requires a prompt"
            )

        model_id = str(job.model or self.settings.model_id)
        output_format = str(job.params.get("output_format") or self.settings.output_format)
        text = _sfx_text(job.prompt)
        payload = {
            "text": text,
            "model_id": model_id,
            "loop": bool(job.params.get("loop", False)),
            "prompt_influence": _prompt_influence(
                job.params.get("prompt_influence", self.settings.prompt_influence)
            ),
        }
        duration_sec = job.params.get("duration_sec")
        if duration_sec is not None:
            payload["duration_seconds"] = _sound_duration_sec(duration_sec)

        _emit_provider_progress(
            progress_callback,
            job,
            provider="elevenlabs_sfx",
            event="provider_request",
            stage="submitting sound effect request",
            model_id=model_id,
            output_format=output_format,
        )
        request = Request(
            f"{self.settings.base_url}/v1/sound-generation?output_format={quote(output_format, safe='')}",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Accept": "audio/mpeg",
                "Content-Type": "application/json",
                "xi-api-key": api_key,
            },
            method="POST",
        )

        try:
            with urlopen(request, timeout=self.timeout_sec) as response:
                audio = response.read()
                request_id = response.headers.get("request-id")
                character_cost = response.headers.get("character-cost")
        except HTTPError as exc:
            detail = _read_error(exc)
            if exc.code in {408, 409, 429, 500, 502, 503, 504}:
                raise RetryableProviderError(
                    f"ElevenLabs SFX HTTP {exc.code}: {detail}"
                ) from exc
            raise NonRetryableProviderError(
                f"ElevenLabs SFX HTTP {exc.code}: {detail}"
            ) from exc
        except URLError as exc:
            raise RetryableProviderError(f"ElevenLabs SFX request failed: {exc}") from exc

        if not audio:
            raise RetryableProviderError("ElevenLabs SFX returned empty audio")
        job.output_path.parent.mkdir(parents=True, exist_ok=True)
        job.output_path.write_bytes(audio)
        _emit_provider_progress(
            progress_callback,
            job,
            provider="elevenlabs_sfx",
            event="provider_completed",
            stage="sound effect saved",
            model_id=model_id,
            output_format=output_format,
        )
        return ProviderResult(
            output_path=str(job.output_path),
            provider_job_id=request_id,
            metadata={
                "model_id": model_id,
                "output_format": output_format,
                "character_cost": character_cost,
            },
        )


def _music_length_ms(value: object) -> int:
    try:
        duration_ms = int(round(float(value) * 1000))
    except (TypeError, ValueError) as exc:
        raise NonRetryableProviderError("music duration_sec must be numeric") from exc
    if duration_ms < 3000 or duration_ms > 600000:
        raise NonRetryableProviderError(
            "ElevenLabs Music duration must be between 3 and 600 seconds"
        )
    return duration_ms


def _sound_duration_sec(value: object) -> float:
    try:
        duration = float(value)
    except (TypeError, ValueError) as exc:
        raise NonRetryableProviderError("sound effect duration_sec must be numeric") from exc
    if duration < 0.5 or duration > 30:
        raise NonRetryableProviderError(
            "ElevenLabs SFX duration must be between 0.5 and 30 seconds"
        )
    return duration


def _sfx_text(value: str | None) -> str:
    text = " ".join((value or "").strip().split())
    if len(text) <= ELEVENLABS_SFX_MAX_TEXT_CHARS:
        return text

    suffix = "..."
    limit = ELEVENLABS_SFX_MAX_TEXT_CHARS - len(suffix)
    boundary = text.rfind(" ", 0, limit + 1)
    if boundary < 300:
        boundary = limit
    return text[:boundary].rstrip(" ,.;:") + suffix


def _prompt_influence(value: object) -> float:
    try:
        influence = float(value)
    except (TypeError, ValueError) as exc:
        raise NonRetryableProviderError("sound effect prompt_influence must be numeric") from exc
    if influence < 0.0 or influence > 1.0:
        raise NonRetryableProviderError(
            "sound effect prompt_influence must be between 0 and 1"
        )
    return influence


def _read_error(exc: HTTPError) -> str:
    try:
        raw = exc.read().decode("utf-8", errors="replace")
    except OSError:
        return exc.reason or "unknown error"
    return raw[:500] if raw else (exc.reason or "unknown error")


def _optional_text_param(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def _supports_voiceover_context(model_id: str) -> bool:
    normalized = model_id.lower().replace("-", "_")
    return normalized not in ELEVENLABS_TTS_CONTEXT_UNSUPPORTED_MODELS


def _force_align_voiceover(
    *,
    base_url: str,
    api_key: str,
    audio_path,
    text: str,
    timeout_sec: int,
) -> dict[str, object] | None:
    text = text.strip()
    if not text:
        return None
    boundary = f"----obify-elevenlabs-{uuid.uuid4().hex}"
    body = _multipart_form_data(
        boundary=boundary,
        fields={"text": text},
        files={
            "file": (
                audio_path.name,
                "audio/mpeg",
                audio_path.read_bytes(),
            )
        },
    )
    request = Request(
        f"{base_url}/v1/forced-alignment",
        data=body,
        headers={
            "Accept": "application/json",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "xi-api-key": api_key,
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout_sec) as response:
            raw = response.read()
    except HTTPError as exc:
        detail = _read_error(exc)
        if exc.code in {408, 409, 429, 500, 502, 503, 504}:
            raise RetryableProviderError(
                f"ElevenLabs forced alignment HTTP {exc.code}: {detail}"
            ) from exc
        raise NonRetryableProviderError(
            f"ElevenLabs forced alignment HTTP {exc.code}: {detail}"
        ) from exc
    except URLError as exc:
        raise RetryableProviderError(
            f"ElevenLabs forced alignment request failed: {exc}"
        ) from exc

    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RetryableProviderError("ElevenLabs forced alignment response was invalid") from exc
    return _compact_forced_alignment(data)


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
        word: dict[str, object] = {"text": text, "start": start, "end": end}
        try:
            word["loss"] = float(raw_word["loss"])
        except (KeyError, TypeError, ValueError):
            pass
        words.append(word)
    if not words:
        return None
    payload: dict[str, object] = {"words": words}
    try:
        payload["loss"] = float(value["loss"])
    except (KeyError, TypeError, ValueError):
        pass
    return payload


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


def _write_alignment_sidecar(
    output_path,
    *,
    alignment: dict[str, object] | None = None,
    forced_alignment: dict[str, object] | None = None,
) -> None:
    sidecar = output_path.with_suffix(output_path.suffix + ".alignment.json")
    payload = {}
    if forced_alignment is not None:
        payload["forced_alignment"] = forced_alignment
    if alignment is not None:
        payload["alignment"] = alignment
    sidecar.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _emit_provider_progress(
    progress_callback: ProgressCallback | None,
    job: GenerationJob,
    *,
    provider: str,
    event: str,
    stage: str,
    **payload: object,
) -> None:
    emit_progress(
        progress_callback,
        {
            "event": event,
            "provider": provider,
            "asset_type": job.asset_type.value,
            "scene_id": job.scene_id,
            "stage": stage,
            **payload,
        },
    )
