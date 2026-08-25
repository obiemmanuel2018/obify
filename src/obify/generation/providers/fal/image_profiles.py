"""Model-specific image editing capabilities kept behind the Fal boundary."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from obify.generation.providers.fal.errors import FalImageProviderError


PromptStyle = Literal["indexed", "plain", "generic"]


@dataclass(frozen=True)
class FalImageModelProfile:
    """Capabilities that change how an image request is compiled for one model pair."""

    name: str
    version: int
    base_model: str | None
    reference_model: str | None
    supports_references: bool
    max_reference_images: int | None
    max_input_megapixels: float | None
    prompt_style: PromptStyle
    reference_argument: str | None
    reference_mode: str | None
    valid_arguments: frozenset[str]

    def validate_pair(self, *, model: str, reference_model: str | None) -> None:
        if self.base_model is not None and model != self.base_model:
            raise FalImageProviderError(
                f"image model profile {self.name!r} requires model {self.base_model!r}, got {model!r}"
            )
        if self.reference_model is not None and reference_model != self.reference_model:
            raise FalImageProviderError(
                f"image model profile {self.name!r} requires reference_model "
                f"{self.reference_model!r}, got {reference_model!r}"
            )


_COMMON_ARGUMENTS = frozenset({"image_size", "num_images", "output_format"})

FLUX_2_PRO_EDIT = FalImageModelProfile(
    name="flux_2_pro_edit",
    version=1,
    base_model="fal-ai/flux-2-pro",
    reference_model="fal-ai/flux-2-pro/edit",
    supports_references=True,
    max_reference_images=9,
    max_input_megapixels=9.0,
    prompt_style="indexed",
    reference_argument="image_urls",
    reference_mode="list",
    valid_arguments=_COMMON_ARGUMENTS,
)

GPT_IMAGE_2 = FalImageModelProfile(
    name="gpt_image_2",
    version=1,
    base_model="openai/gpt-image-2",
    reference_model="openai/gpt-image-2/edit",
    supports_references=True,
    max_reference_images=None,
    max_input_megapixels=None,
    prompt_style="plain",
    reference_argument="image_urls",
    reference_mode="list",
    valid_arguments=_COMMON_ARGUMENTS | frozenset({"quality", "background"}),
)

GENERIC_FAL = FalImageModelProfile(
    name="generic_fal",
    version=1,
    base_model=None,
    reference_model=None,
    supports_references=True,
    max_reference_images=None,
    max_input_megapixels=None,
    prompt_style="generic",
    reference_argument=None,
    reference_mode=None,
    valid_arguments=_COMMON_ARGUMENTS | frozenset(
        {"quality", "background", "seed", "safety_tolerance", "enable_safety_checker"}
    ),
)

_PROFILES = {
    FLUX_2_PRO_EDIT.name: FLUX_2_PRO_EDIT,
    GPT_IMAGE_2.name: GPT_IMAGE_2,
    GENERIC_FAL.name: GENERIC_FAL,
}


def resolve_image_profile(
    *, model: str, reference_model: str | None, requested: str = "auto"
) -> FalImageModelProfile:
    """Resolve a safe profile and reject an explicit mismatched choice."""
    if requested != "auto":
        profile = _PROFILES.get(requested)
        if profile is None:
            choices = ", ".join(sorted((*_PROFILES, "auto")))
            raise FalImageProviderError(
                f"unknown Fal image model profile {requested!r}; expected one of {choices}"
            )
        profile.validate_pair(model=model, reference_model=reference_model)
        return profile
    for profile in (FLUX_2_PRO_EDIT, GPT_IMAGE_2):
        if model == profile.base_model and reference_model == profile.reference_model:
            return profile
    return GENERIC_FAL
