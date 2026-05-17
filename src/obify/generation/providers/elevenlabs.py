from __future__ import annotations

import json
import os
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from obify.core.settings import ElevenLabsProviderSettings
from obify.generation.errors import NonRetryableProviderError, RetryableProviderError
from obify.generation.models import GenerationJob
from obify.generation.providers.base import ProviderResult


@dataclass(frozen=True)
class ElevenLabsVoiceProvider:
    settings: ElevenLabsProviderSettings
    timeout_sec: int = 120

    def generate_voiceover(self, job: GenerationJob) -> ProviderResult:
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
        return ProviderResult(
            output_path=str(job.output_path),
            provider_job_id=request_id,
            metadata={"voice_id": voice_id, "model_id": model_id},
        )


def _read_error(exc: HTTPError) -> str:
    try:
        raw = exc.read().decode("utf-8", errors="replace")
    except OSError:
        return exc.reason or "unknown error"
    return raw[:500] if raw else (exc.reason or "unknown error")
