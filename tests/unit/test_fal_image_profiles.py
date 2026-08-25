from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from obify.app.production import GenerationPolicyError, load_generation_policy
from obify.domain import AssetPlan, AssetReference, AssetRequest
from obify.generation.providers.fal.errors import FalImageProviderError
from obify.generation.providers.fal.images import FalImageProvider
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.prepare.assets.stage import AssetStage


class _RecordingClient:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def generate_image(
        self,
        *,
        model: str,
        prompt: str,
        output_path: Path,
        reference_images: tuple[str, ...],
        generation_arguments: dict[str, Any] | None = None,
        cache_metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.calls.append(
            {
                "model": model,
                "prompt": prompt,
                "reference_images": reference_images,
                "generation_arguments": generation_arguments,
                "cache_metadata": cache_metadata,
            }
        )
        output_path.write_bytes(b"image")
        return {"model": model}


def _request(*references: AssetReference) -> AssetRequest:
    return AssetRequest(
        request_id="visual-001",
        kind="image",
        prompt="Show the current narration-led visual.",
        references=references,
        reference_images=tuple(reference.path for reference in references),
        metadata={"stage": "visual"},
    )


def test_flux_compiles_indexed_roles_and_preserves_identity_before_previous_frame(tmp_path: Path) -> None:
    client = _RecordingClient()
    request = _request(
        AssetReference("messi.png", "character_identity", "lionel-messi"),
        AssetReference("previous.png", "previous_frame"),
    )
    provider = FalImageProvider(
        client=client,
        model="fal-ai/flux-2-pro",
        reference_model="fal-ai/flux-2-pro/edit",
    )

    asset = provider.generate(request, tmp_path / "visual.png")

    call = client.calls[0]
    assert call["model"] == "fal-ai/flux-2-pro/edit"
    assert call["reference_images"] == ("messi.png", "previous.png")
    assert "image 1 is character identity for lionel-messi" in call["prompt"]
    assert "image 2 is the previous-frame continuity guide" in call["prompt"]
    assert "REFERENCES:" in call["prompt"]
    assert "Shot controls" not in call["prompt"]
    assert "STYLE:" not in call["prompt"]
    assert asset.metadata["image_model_profile"] == "flux_2_pro_edit"
    assert asset.metadata["selected_references"][0]["role"] == "character_identity"


def test_provider_uses_clean_provider_prompt_without_visual_style_lock(tmp_path: Path) -> None:
    client = _RecordingClient()
    request = AssetRequest(
        request_id="visual-clean-prompt",
        kind="image",
        prompt="Main shot instruction, premium illustrated historical animation, cinematic palette.",
        metadata={
            "stage": "visual",
            "provider_prompt": "Main shot instruction.",
            "visual_style_lock": "Premium illustrated historical animation.",
        },
    )
    provider = FalImageProvider(client=client, model="fal-ai/flux-2-pro")

    provider.generate(request, tmp_path / "visual.png")

    assert client.calls[0]["prompt"] == (
        "Main shot instruction.\n\nSTYLE: Premium illustrated historical animation."
    )


def test_gpt_image_compiles_plain_language_reference_roles(tmp_path: Path) -> None:
    client = _RecordingClient()
    request = _request(AssetReference("character.png", "character_identity", "coach"))
    provider = FalImageProvider(
        client=client,
        model="openai/gpt-image-2",
        reference_model="openai/gpt-image-2/edit",
        generation_arguments={"quality": "high", "image_size": {"width": 1920, "height": 1080}},
    )

    provider.generate(request, tmp_path / "visual.png")

    call = client.calls[0]
    assert call["model"] == "openai/gpt-image-2/edit"
    assert "the first reference is character identity for coach" in call["prompt"]
    assert "image 1 is" not in call["prompt"]


def test_provider_compiles_only_prompt_and_references(tmp_path: Path) -> None:
    client = _RecordingClient()
    request = AssetRequest(
        request_id="visual-style",
        kind="image",
        prompt="Show the current action in a new camera angle.",
        metadata={
            "visual_style_lock": "Premium illustrated historical animation.",
            "stage": "visual",
        },
    )
    provider = FalImageProvider(client=client, model="fal-ai/flux-2-pro")

    provider.generate(request, tmp_path / "visual.png")

    prompt = client.calls[0]["prompt"]
    assert prompt == (
        "Show the current action in a new camera angle.\n\n"
        "STYLE: Premium illustrated historical animation."
    )
    assert "SHOT:" not in prompt
    assert "REFERENCES:" not in prompt



def test_flux_capacity_drops_previous_frame_after_character_references(tmp_path: Path) -> None:
    client = _RecordingClient()
    characters = tuple(
        AssetReference(f"character-{index}.png", "character_identity", f"character-{index}")
        for index in range(1, 10)
    )
    request = _request(*characters, AssetReference("previous.png", "previous_frame"))
    provider = FalImageProvider(
        client=client,
        model="fal-ai/flux-2-pro",
        reference_model="fal-ai/flux-2-pro/edit",
    )

    asset = provider.generate(request, tmp_path / "visual.png")

    assert client.calls[0]["reference_images"] == tuple(reference.path for reference in characters)
    assert asset.metadata["dropped_references"] == (
        {"index": None, "path": "previous.png", "role": "previous_frame", "character_id": None},
    )
    assert asset.metadata["previous_frame_dropped_for_capacity"] is False


def test_flux_nine_megapixel_budget_preserves_identity_before_previous_frame(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "obify.generation.providers.fal.image_compiler._image_megapixels", lambda _path: 5.0
    )
    client = _RecordingClient()
    request = _request(
        AssetReference("character.png", "character_identity", "coach"),
        AssetReference("previous.png", "previous_frame"),
    )
    provider = FalImageProvider(
        client=client,
        model="fal-ai/flux-2-pro",
        reference_model="fal-ai/flux-2-pro/edit",
    )

    asset = provider.generate(request, tmp_path / "visual.png")

    assert client.calls[0]["reference_images"] == ("character.png",)
    assert asset.metadata["dropped_references"][0]["path"] == "previous.png"


def test_generic_model_without_edit_endpoint_drops_references_with_metadata(tmp_path: Path) -> None:
    client = _RecordingClient()
    request = _request(AssetReference("character.png", "character_identity", "coach"))
    provider = FalImageProvider(client=client, model="custom/model", reference_model=None)

    asset = provider.generate(request, tmp_path / "visual.png")

    assert client.calls[0]["reference_images"] == ()
    assert asset.metadata["dropped_references"][0]["role"] == "character_identity"
    assert asset.metadata["reference_diagnostics"][0]["code"] == "reference_dropped_for_model_capability"
    assert asset.metadata["reference_model_used"] is False


def test_invalid_profile_pair_and_arguments_fail_before_client_call(tmp_path: Path) -> None:
    client = _RecordingClient()
    request = _request(AssetReference("character.png", "character_identity", "coach"))
    wrong_pair = FalImageProvider(
        client=client,
        model="openai/gpt-image-2",
        reference_model="openai/gpt-image-2/edit",
        model_profile="flux_2_pro_edit",
    )
    unsupported_argument = FalImageProvider(
        client=client,
        model="fal-ai/flux-2-pro",
        reference_model="fal-ai/flux-2-pro/edit",
        generation_arguments={"quality": "high"},
    )

    with pytest.raises(FalImageProviderError, match="requires model"):
        wrong_pair.generate(request, tmp_path / "wrong.png")
    with pytest.raises(FalImageProviderError, match="not supported"):
        unsupported_argument.generate(request, tmp_path / "arguments.png")
    assert client.calls == []


def test_generation_policy_accepts_auto_profile_and_rejects_unknown_profile() -> None:
    policy = load_generation_policy(
        {
            "generation": {
                "image": {
                    "model": "openai/gpt-image-2",
                    "reference_model": "openai/gpt-image-2/edit",
                    "model_profile": "auto",
                }
            }
        }
    )
    assert policy.image.model_profile == "auto"
    with pytest.raises(GenerationPolicyError, match="model_profile"):
        load_generation_policy({"generation": {"image": {"model_profile": "unknown"}}})


def test_changed_model_profile_fingerprint_forces_asset_regeneration(tmp_path: Path) -> None:
    request = _request(AssetReference("character.png", "character_identity", "coach"))
    context = PipelineContext(
        project_root=tmp_path,
        episode_id="episode-001",
        settings={"generation": {"image": {"quality_gate": {"enabled": False}}}},
    )
    first_client = _RecordingClient()
    first_provider = FalImageProvider(
        client=first_client,
        model="openai/gpt-image-2",
        reference_model="openai/gpt-image-2/edit",
    )
    first = AssetStage(provider=first_provider).run(
        context, PipelineState(assets=AssetPlan(requests=(request,)))
    )
    second_client = _RecordingClient()
    second_provider = FalImageProvider(
        client=second_client,
        model="fal-ai/flux-2-pro",
        reference_model="fal-ai/flux-2-pro/edit",
    )

    AssetStage(provider=second_provider).run(context, first)

    assert len(first_client.calls) == 1
    assert len(second_client.calls) == 1
