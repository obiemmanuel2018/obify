"""Optional OpenAI Responses API transport for visual-quality decisions."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from obify.domain import AssetRef, AssetRequest, VisualQualityDecision
from obify.quality.visual_review import VisualQualityReviewer


class OpenAIVisionReviewError(RuntimeError):
    """Raised when a configured OpenAI visual review cannot be completed."""


class OpenAIVisionClient(Protocol):
    def review(self, *, model: str, prompt: str, image_path: Path) -> dict[str, object]:
        """Return a structured visual-quality decision object."""


@dataclass(frozen=True)
class OpenAIResponsesVisionClient:
    api_key: str | None = None
    base_url: str = "https://api.openai.com/v1"

    def review(self, *, model: str, prompt: str, image_path: Path) -> dict[str, object]:
        if not self.api_key:
            raise OpenAIVisionReviewError("missing OpenAI API key in settings.yaml")
        image_data = _data_url(image_path)
        schema = {
            "type": "object",
            "additionalProperties": False,
            "required": ["status", "reason", "repair_prompt", "hard_constraint_misses"],
            "properties": {
                "status": {"type": "string", "enum": ["approved", "retry", "blocked", "needs_human_review"]},
                "reason": {"type": "string"},
                "repair_prompt": {"type": ["string", "null"]},
                "hard_constraint_misses": {"type": "array", "items": {"type": "string"}},
            },
        }
        payload = {
            "model": model,
            "input": [{"role": "user", "content": [{"type": "input_text", "text": prompt}, {"type": "input_image", "image_url": image_data}]}],
            "text": {"format": {"type": "json_schema", "name": "visual_quality_decision", "strict": True, "schema": schema}},
        }
        request = Request(
            f"{self.base_url}/responses",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=120) as response:  # noqa: S310 - configured official provider endpoint.
                body = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:1_000]
            raise OpenAIVisionReviewError(f"OpenAI visual review failed: HTTP {exc.code}: {detail}") from exc
        except URLError as exc:
            raise OpenAIVisionReviewError(f"OpenAI visual review failed: {exc.reason}") from exc
        text = _response_text(body)
        try:
            result = json.loads(text)
        except json.JSONDecodeError as exc:
            raise OpenAIVisionReviewError("OpenAI visual review did not return valid decision JSON") from exc
        if not isinstance(result, dict):
            raise OpenAIVisionReviewError("OpenAI visual review returned an invalid decision")
        return result


@dataclass(frozen=True)
class OpenAIVisionQualityReviewer:
    client: OpenAIVisionClient
    model: str
    project_root: Path
    name: str = "openai_vision"

    def review(self, request: AssetRequest | None, asset: AssetRef) -> VisualQualityDecision:
        image_path = self.project_root / asset.path
        result = self.client.review(model=self.model, prompt=_review_prompt(request), image_path=image_path)
        status = result.get("status")
        if status not in {"approved", "retry", "blocked", "needs_human_review"}:
            raise OpenAIVisionReviewError("OpenAI visual review returned an unsupported status")
        misses = result.get("hard_constraint_misses", ())
        return VisualQualityDecision(
            asset_id=asset.asset_id,
            status=status,
            reason=str(result.get("reason") or "OpenAI visual review returned no reason."),
            repair_prompt=result.get("repair_prompt") if isinstance(result.get("repair_prompt"), str) else None,
            hard_constraint_misses=tuple(str(item) for item in misses) if isinstance(misses, list) else (),
            metadata={"source": self.name, "model": self.model},
        )


def _data_url(path: Path) -> str:
    if not path.is_file():
        raise OpenAIVisionReviewError(f"visual asset is missing: {path}")
    mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def _response_text(response: object) -> str:
    if not isinstance(response, dict):
        raise OpenAIVisionReviewError("OpenAI response was not an object")
    for item in response.get("output", []):
        if not isinstance(item, dict):
            continue
        for content in item.get("content", []):
            if isinstance(content, dict) and content.get("type") == "output_text" and isinstance(content.get("text"), str):
                return content["text"]
    raise OpenAIVisionReviewError("OpenAI response did not contain output text")


def _review_prompt(request: AssetRequest | None) -> str:
    return (
        "Inspect the image against this production brief. Approve only if the image visibly satisfies hard requirements. "
        "If fixable, return retry and a precise repair prompt. "
        f"Brief: {request.prompt if request else 'No original brief available.'}"
    )
