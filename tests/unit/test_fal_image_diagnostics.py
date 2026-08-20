from __future__ import annotations

from pathlib import Path
from typing import Any

from obify.domain import AssetRequest
from obify.generation.providers.fal.images import FalImageProvider


class _RecordingImageClient:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    def generate_image(
        self,
        *,
        model: str,
        prompt: str,
        output_path: Path,
        reference_images: tuple[str, ...],
        generation_arguments: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.prompts.append(prompt)
        output_path.write_bytes(b"generated")
        return {"model": model}


def test_fal_image_provider_removes_cached_rule_but_preserves_later_sections(
    tmp_path: Path,
) -> None:
    client = _RecordingImageClient()
    request = AssetRequest(
        request_id="visual-legacy",
        kind="image",
        prompt=(
            "## Scene Prompt\nA patient waits in a shelter.\n\n"
            "## Character Reference Rules\n"
            "Character reference rule: legacy provider wording.\n\n"
            "## Character Appearance Contract\n"
            "- patient: preserve the established appearance"
        ),
        metadata={"reference_images": ("patient.png",)},
    )
    provider = FalImageProvider(
        client=client,
        model="openai/gpt-image-2",
        reference_model="openai/gpt-image-2/edit",
    )

    provider.generate(request, tmp_path / "visual-legacy.png")

    prompt = client.prompts[0]
    assert "Character Reference Rules" not in prompt
    assert "Character reference rule:" not in prompt
    assert "## Scene Prompt\nA patient waits in a shelter." in prompt
    assert "## Character Appearance Contract" in prompt
