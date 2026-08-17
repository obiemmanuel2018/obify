"""Small, provider-neutral production policy parsed from channel and episode config."""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any

from obify.quality.approval import PublishReadinessPolicy, readiness_policy_for_profile


class GenerationPolicyError(ValueError):
    """Raised when channel generation policy is incomplete or ambiguous."""


DEFAULT_IMAGE_MODEL = "openai/gpt-image-2"
DEFAULT_IMAGE_REFERENCE_MODEL = "openai/gpt-image-2/edit"
DEFAULT_IMAGE_REFERENCE_ARGUMENT = "image_urls"
DEFAULT_IMAGE_REFERENCE_MODE = "list"
DEFAULT_OUTPUT_ASPECT = "landscape"
DEFAULT_OUTPUT_QUALITY = "2k"
DEFAULT_OUTPUT_FPS = 30

SUPPORTED_OUTPUT_DIMENSIONS: dict[tuple[str, str], tuple[int, int]] = {
    ("landscape", "1k"): (1280, 720),
    ("landscape", "2k"): (1920, 1080),
    ("landscape", "4k"): (3840, 2160),
    ("portrait", "1k"): (720, 1280),
    ("portrait", "2k"): (1080, 1920),
    ("portrait", "4k"): (2160, 3840),
    ("square", "1k"): (1080, 1080),
    ("square", "2k"): (1440, 1440),
    ("square", "4k"): (2160, 2160),
}

DEFAULT_IMAGE_GENERATION_ARGUMENTS: dict[str, Any] = {
    "image_size": {"width": 1920, "height": 1080},
    "quality": "medium",
    "output_format": "png",
    "num_images": 1,
    "num_inference_steps": 4,
}


@dataclass(frozen=True)
class OutputSpec:
    aspect: str = DEFAULT_OUTPUT_ASPECT
    quality: str = DEFAULT_OUTPUT_QUALITY
    width: int = 1920
    height: int = 1080
    fps: int = DEFAULT_OUTPUT_FPS

    @property
    def image_size(self) -> dict[str, int]:
        return {"width": self.width, "height": self.height}

    def to_config(self) -> dict[str, Any]:
        return {"aspect": self.aspect, "quality": self.quality, "fps": self.fps}

    def to_metadata(self) -> dict[str, Any]:
        return {
            "aspect": self.aspect,
            "quality": self.quality,
            "width": self.width,
            "height": self.height,
            "fps": self.fps,
        }


@dataclass(frozen=True)
class ImageGenerationPolicy:
    enabled: bool = True
    provider: str = "fal"
    model: str | None = DEFAULT_IMAGE_MODEL
    reference_model: str | None = DEFAULT_IMAGE_REFERENCE_MODEL
    reference_argument: str = DEFAULT_IMAGE_REFERENCE_ARGUMENT
    reference_mode: str = DEFAULT_IMAGE_REFERENCE_MODE
    max_reference_images: int | None = None
    arguments: dict[str, Any] = field(
        default_factory=lambda: copy.deepcopy(DEFAULT_IMAGE_GENERATION_ARGUMENTS)
    )


@dataclass(frozen=True)
class VoiceGenerationPolicy:
    enabled: bool = True
    provider: str = "elevenlabs"
    voice_id: str | None = None
    model: str | None = "eleven_v3"


@dataclass(frozen=True)
class AudioGenerationPolicy:
    provider: str = "elevenlabs"
    enabled: bool = True


@dataclass(frozen=True)
class VisualQualityPolicy:
    enabled: bool = False
    provider: str | None = None
    model: str | None = None
    enforce: bool = False
    max_repair_attempts: int = 1


@dataclass(frozen=True)
class ContinuityQualityPolicy:
    enabled: bool = True
    provider: str | None = "openai"
    model: str | None = None
    enforce: bool = True
    reference_repair_attempts: int = 1
    shot_repair_attempts: int = 1
    generated_reference_migration: str = "invalidate"
    ensemble_policy: str = "population_profile"


@dataclass(frozen=True)
class GenerationPolicy:
    output: OutputSpec = OutputSpec()
    image: ImageGenerationPolicy = ImageGenerationPolicy()
    voice: VoiceGenerationPolicy = VoiceGenerationPolicy()
    music: AudioGenerationPolicy = AudioGenerationPolicy()
    sfx: AudioGenerationPolicy = AudioGenerationPolicy()
    visual_quality: VisualQualityPolicy = VisualQualityPolicy()
    continuity_quality: ContinuityQualityPolicy = ContinuityQualityPolicy()
    video_provider: str = "fal"
    voice_provider: str = "elevenlabs"
    music_provider: str = "elevenlabs"
    sfx_provider: str = "elevenlabs"


def load_output_spec(config: dict[str, Any]) -> OutputSpec:
    """Resolve the single supported output contract for one channel/episode."""

    raw = config.get("output")
    if raw is None:
        legacy = _legacy_output_spec(config)
        return (
            legacy
            if legacy is not None
            else _output_spec(DEFAULT_OUTPUT_ASPECT, DEFAULT_OUTPUT_QUALITY, DEFAULT_OUTPUT_FPS)
        )
    if not isinstance(raw, dict):
        raise GenerationPolicyError("output must be a mapping")
    aspect = _choice(
        raw.get("aspect"),
        DEFAULT_OUTPUT_ASPECT,
        {"landscape", "portrait", "square"},
        "output.aspect",
    )
    quality = _choice(
        raw.get("quality"), DEFAULT_OUTPUT_QUALITY, {"1k", "2k", "4k"}, "output.quality"
    )
    fps = _fps_value(raw.get("fps"))
    return _output_spec(aspect, quality, fps)


def load_readiness_policy(config: dict[str, Any]) -> PublishReadinessPolicy:
    """Read channel/episode readiness profile and explicit boolean overrides."""

    existing = config.get("readiness_policy")
    if isinstance(existing, PublishReadinessPolicy):
        return existing
    raw = config.get("readiness") or config.get("publish_readiness") or {}
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise GenerationPolicyError("readiness must be a mapping")
    inferred_source_grounding = _should_require_source_grounding(config)
    if not raw and config.get("readiness_profile") is None and not inferred_source_grounding:
        return PublishReadinessPolicy()
    if not raw and config.get("readiness_profile") is None and inferred_source_grounding:
        return PublishReadinessPolicy(require_source_grounding=True)
    profile = _readiness_profile(raw.get("profile") or config.get("readiness_profile") or "publish")
    overrides: dict[str, bool] = {}
    for key in (
        "require_human_approval",
        "require_zero_warning_review",
        "require_rendered_assembly",
        "require_media_ready",
        "require_real_media",
        "require_real_voiceover",
        "require_visual_quality_review",
        "enforce_quality_reviewer",
        "require_source_grounding",
    ):
        if key in raw:
            overrides[key] = _bool_value(raw[key], f"readiness.{key}")
    if "require_source_grounding" not in overrides and inferred_source_grounding:
        overrides["require_source_grounding"] = True
    return readiness_policy_for_profile(profile, **overrides)


def load_generation_policy(config: dict[str, Any]) -> GenerationPolicy:
    """Read creator-facing generation choices; system settings stay credential-only."""

    output = load_output_spec(config)
    raw = config.get("generation") or {}
    if not isinstance(raw, dict):
        raise GenerationPolicyError("generation must be a mapping")
    image = raw.get("image") or {}
    if not isinstance(image, dict):
        raise GenerationPolicyError("generation.image must be a mapping")
    provider = _text(image.get("provider"), "fal")
    if provider != "fal":
        raise GenerationPolicyError("generation.image.provider must be fal")
    image_enabled = _enabled_value(image.get("enabled"), "generation.image.enabled")
    return GenerationPolicy(
        output=output,
        image=ImageGenerationPolicy(
            enabled=image_enabled,
            provider=provider,
            model=_optional_text(image.get("model")) or DEFAULT_IMAGE_MODEL,
            reference_model=_optional_text(image.get("reference_model"))
            or DEFAULT_IMAGE_REFERENCE_MODEL,
            reference_argument=_text(
                image.get("reference_argument"), DEFAULT_IMAGE_REFERENCE_ARGUMENT
            ),
            reference_mode=_reference_mode(image.get("reference_mode")),
            max_reference_images=_max_reference_images(image.get("max_reference_images")),
            arguments=_image_generation_arguments(image.get("arguments"), output=output),
        ),
        voice=_voice_policy(_voice_config(raw)),
        video_provider=_provider_name(raw, "video", "fal"),
        voice_provider=_provider_name(raw, "voice", "elevenlabs"),
        music=_audio_policy(raw.get("music"), "music"),
        sfx=_audio_policy(raw.get("sfx"), "sfx"),
        visual_quality=_visual_quality_policy(config.get("quality")),
        continuity_quality=_continuity_quality_policy(config.get("quality")),
        music_provider=_provider_name(raw, "music", "elevenlabs"),
        sfx_provider=_provider_name(raw, "sfx", "elevenlabs"),
    )


def _provider_name(raw: dict[str, Any], key: str, default: str) -> str:
    value = raw.get(key)
    if value is None:
        return default
    if not isinstance(value, dict):
        raise GenerationPolicyError(f"generation.{key} must be a mapping")
    return _text(value.get("provider"), default)


def _voice_config(raw: dict[str, Any]) -> object:
    if raw.get("voice") is not None:
        return raw.get("voice")
    return raw.get("voiceover")


def _voice_policy(raw: object) -> VoiceGenerationPolicy:
    if raw is None:
        return VoiceGenerationPolicy()
    if not isinstance(raw, dict):
        raise GenerationPolicyError("generation.voice must be a mapping")
    provider = _text(raw.get("provider"), "elevenlabs")
    if provider != "elevenlabs":
        raise GenerationPolicyError("generation.voice.provider must be elevenlabs")
    enabled = _enabled_value(raw.get("enabled"), "generation.voice.enabled")
    if "require_alignment" in raw:
        raise GenerationPolicyError(
            "generation.voice.require_alignment is no longer configurable; ElevenLabs word alignment is mandatory"
        )
    return VoiceGenerationPolicy(
        enabled=enabled,
        provider=provider,
        voice_id=_optional_text(raw.get("voice_id") or raw.get("voice")),
        model=_optional_text(raw.get("model")) or "eleven_v3",
    )


def _audio_policy(raw: object, kind: str) -> AudioGenerationPolicy:
    if raw is None:
        return AudioGenerationPolicy()
    if not isinstance(raw, dict):
        raise GenerationPolicyError(f"generation.{kind} must be a mapping")
    provider = _text(raw.get("provider"), "elevenlabs")
    if provider != "elevenlabs":
        raise GenerationPolicyError(f"generation.{kind}.provider must be elevenlabs")
    enabled = raw.get("enabled", True)
    if not isinstance(enabled, bool):
        raise GenerationPolicyError(f"generation.{kind}.enabled must be true or false")
    return AudioGenerationPolicy(provider=provider, enabled=enabled)


def _visual_quality_policy(raw: object) -> VisualQualityPolicy:
    if raw is None:
        return VisualQualityPolicy()
    if not isinstance(raw, dict):
        raise GenerationPolicyError("quality must be a mapping")
    visual = raw.get("visual")
    if visual is None:
        return VisualQualityPolicy()
    if not isinstance(visual, dict):
        raise GenerationPolicyError("quality.visual must be a mapping")
    provider = _optional_text(visual.get("provider"))
    if provider is not None and provider != "openai":
        raise GenerationPolicyError("quality.visual.provider must be openai")
    enabled = visual.get("enabled")
    enforce = visual.get("enforce", False)
    attempts = visual.get("max_repair_attempts", 1)
    if enabled is None:
        enabled = bool(provider or visual.get("model") or enforce)
    if not isinstance(enabled, bool):
        raise GenerationPolicyError("quality.visual.enabled must be true or false")
    if not isinstance(enforce, bool):
        raise GenerationPolicyError("quality.visual.enforce must be true or false")
    if not isinstance(attempts, int) or attempts < 1 or attempts > 5:
        raise GenerationPolicyError(
            "quality.visual.max_repair_attempts must be an integer from 1 to 5"
        )
    return VisualQualityPolicy(
        enabled=enabled,
        provider=provider,
        model=_optional_text(visual.get("model")),
        enforce=enforce,
        max_repair_attempts=attempts,
    )


def _continuity_quality_policy(raw: object) -> ContinuityQualityPolicy:
    if raw is None:
        return ContinuityQualityPolicy()
    if not isinstance(raw, dict):
        raise GenerationPolicyError("quality must be a mapping")
    continuity = raw.get("continuity")
    if continuity is None:
        return ContinuityQualityPolicy()
    if not isinstance(continuity, dict):
        raise GenerationPolicyError("quality.continuity must be a mapping")
    provider = _optional_text(continuity.get("provider")) or "openai"
    if provider != "openai":
        raise GenerationPolicyError("quality.continuity.provider must be openai")
    enabled = continuity.get("enabled", True)
    enforce = continuity.get("enforce", True)
    reference_attempts = continuity.get("reference_repair_attempts", 1)
    shot_attempts = continuity.get("shot_repair_attempts", 1)
    migration = _text(
        continuity.get("generated_reference_migration"), "invalidate"
    )
    ensemble_policy = _text(continuity.get("ensemble_policy"), "population_profile")
    if not isinstance(enabled, bool) or not isinstance(enforce, bool):
        raise GenerationPolicyError(
            "quality.continuity.enabled and enforce must be true or false"
        )
    if enforce and not enabled:
        raise GenerationPolicyError(
            "quality.continuity.enforce requires quality.continuity.enabled true"
        )
    for field, value in (
        ("reference_repair_attempts", reference_attempts),
        ("shot_repair_attempts", shot_attempts),
    ):
        if not isinstance(value, int) or isinstance(value, bool) or value < 0 or value > 5:
            raise GenerationPolicyError(
                f"quality.continuity.{field} must be an integer from 0 to 5"
            )
    if migration not in {"invalidate", "audit", "keep"}:
        raise GenerationPolicyError(
            "quality.continuity.generated_reference_migration must be invalidate, audit, or keep"
        )
    if ensemble_policy != "population_profile":
        raise GenerationPolicyError(
            "quality.continuity.ensemble_policy must be population_profile"
        )
    return ContinuityQualityPolicy(
        enabled=enabled,
        provider=provider,
        model=_optional_text(continuity.get("model")),
        enforce=enforce,
        reference_repair_attempts=reference_attempts,
        shot_repair_attempts=shot_attempts,
        generated_reference_migration=migration,
        ensemble_policy=ensemble_policy,
    )


def _readiness_profile(value: object) -> str:
    profile = _text(value, "publish")
    if profile not in {"draft", "pilot", "publish"}:
        raise GenerationPolicyError("readiness.profile must be draft, pilot, or publish")
    return profile


def _should_require_source_grounding(config: dict[str, Any]) -> bool:
    explicit = _explicit_research_need(config)
    if explicit in {"quick", "standard", "deep"}:
        return True
    text = _policy_text(config)
    if "source_led" in text or "source led" in text:
        return True
    factual_keywords = (
        "documentary",
        "history",
        "historical",
        "news",
        "explainer",
        "research",
        "investigation",
        "case study",
        "biography",
        "true story",
        "fact",
        "factual",
        "source-led",
        "source led",
    )
    return any(keyword in text for keyword in factual_keywords)


def _explicit_research_need(config: dict[str, Any]) -> str | None:
    value = config.get("research_need")
    if isinstance(value, str):
        normalized = value.strip().lower()
        return (
            normalized if normalized in {"none", "optional", "quick", "standard", "deep"} else None
        )
    research = config.get("research")
    if isinstance(research, dict):
        value = research.get("need") or research.get("depth")
        if isinstance(value, str):
            normalized = value.strip().lower()
            return (
                normalized
                if normalized in {"none", "optional", "quick", "standard", "deep"}
                else None
            )
    return None


def _policy_text(config: dict[str, Any]) -> str:
    values: list[str] = []
    for key in ("mode", "genre", "category", "topic_type", "title", "prompt"):
        value = config.get(key)
        if isinstance(value, str):
            values.append(value)
    channel = config.get("channel")
    if isinstance(channel, dict):
        for key in ("mode", "beat", "audience", "episode_goal"):
            value = channel.get(key)
            if isinstance(value, str):
                values.append(value)
    content = config.get("content")
    if isinstance(content, dict):
        for key in ("mode", "genre"):
            value = content.get(key)
            if isinstance(value, str):
                values.append(value)
    presentation = config.get("presentation")
    if isinstance(presentation, dict):
        for key in ("profile", "preset", "variant"):
            value = presentation.get(key)
            if isinstance(value, str):
                values.append(value)
    visual_identity = config.get("visual_identity")
    if isinstance(visual_identity, dict):
        for key in ("preset", "variant", "strength"):
            value = visual_identity.get(key)
            if isinstance(value, str):
                values.append(value)
    return " ".join(values).replace("_", " ").replace("-", " ").lower()


def _reference_mode(value: object) -> str:
    mode = _text(value, DEFAULT_IMAGE_REFERENCE_MODE)
    if mode not in {"list", "single"}:
        raise GenerationPolicyError("generation.image.reference_mode must be list or single")
    return mode


def _max_reference_images(value: object) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value < 1 or value > 16:
        raise GenerationPolicyError(
            "generation.image.max_reference_images must be an integer from 1 to 16"
        )
    return value


def _provider_arguments(value: object, field: str) -> dict[str, Any] | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise GenerationPolicyError(f"{field} must be a mapping")
    parsed: dict[str, Any] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not key.strip():
            raise GenerationPolicyError(f"{field} keys must be non-empty strings")
        parsed[key.strip()] = _provider_argument_value(item, f"{field}.{key}")
    return parsed


def _image_generation_arguments(value: object, *, output: OutputSpec) -> dict[str, Any]:
    if value is None:
        parsed = copy.deepcopy(DEFAULT_IMAGE_GENERATION_ARGUMENTS)
        parsed["image_size"] = output.image_size
        return parsed
    parsed = _provider_arguments(value, "generation.image.arguments")
    normalized = _normalize_image_generation_arguments(parsed or {})
    normalized["image_size"] = output.image_size
    return normalized


def _legacy_output_spec(config: dict[str, Any]) -> OutputSpec | None:
    generation = config.get("generation")
    if not isinstance(generation, dict):
        return None
    image = generation.get("image")
    if not isinstance(image, dict):
        return None
    arguments = image.get("arguments")
    if not isinstance(arguments, dict):
        return None
    image_size = arguments.get("image_size")
    if isinstance(image_size, str):
        image_size = _image_size_string_to_object(image_size)
    if not isinstance(image_size, dict):
        return None
    width = image_size.get("width")
    height = image_size.get("height")
    if (
        not isinstance(width, int)
        or isinstance(width, bool)
        or not isinstance(height, int)
        or isinstance(height, bool)
    ):
        return None
    for (aspect, quality), dimensions in SUPPORTED_OUTPUT_DIMENSIONS.items():
        if dimensions == (width, height):
            return _output_spec(aspect, quality, DEFAULT_OUTPUT_FPS)
    raise GenerationPolicyError(
        "generation.image.arguments.image_size is no longer a supported custom output size; "
        "configure output.aspect and output.quality"
    )


def _output_spec(aspect: str, quality: str, fps: int) -> OutputSpec:
    dimensions = SUPPORTED_OUTPUT_DIMENSIONS.get((aspect, quality))
    if dimensions is None:
        raise GenerationPolicyError("unsupported output aspect/quality combination")
    width, height = dimensions
    return OutputSpec(aspect=aspect, quality=quality, width=width, height=height, fps=fps)


def _choice(value: object, default: str, allowed: set[str], field: str) -> str:
    if value is None:
        return default
    if not isinstance(value, str) or not value.strip():
        raise GenerationPolicyError(f"{field} must be one of: {', '.join(sorted(allowed))}")
    normalized = value.strip().lower()
    if normalized not in allowed:
        raise GenerationPolicyError(f"{field} must be one of: {', '.join(sorted(allowed))}")
    return normalized


def _fps_value(value: object) -> int:
    if value is None:
        return DEFAULT_OUTPUT_FPS
    if not isinstance(value, int) or isinstance(value, bool) or value not in {24, 25, 30, 50, 60}:
        raise GenerationPolicyError("output.fps must be one of: 24, 25, 30, 50, 60")
    return value


def _normalize_image_generation_arguments(arguments: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(arguments)
    image_size = normalized.get("image_size")
    if isinstance(image_size, str):
        parsed = _image_size_string_to_object(image_size)
        if parsed is not None:
            normalized["image_size"] = parsed
    return normalized


def _image_size_string_to_object(value: str) -> dict[str, int] | None:
    match = re.fullmatch(r"\s*(\d{3,5})\s*x\s*(\d{3,5})\s*", value)
    if match is None:
        return None
    width = int(match.group(1))
    height = int(match.group(2))
    return {"width": width, "height": height}


def _provider_argument_value(value: object, field: str) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, list):
        return [_provider_argument_value(item, field) for item in value]
    if isinstance(value, tuple):
        return [_provider_argument_value(item, field) for item in value]
    if isinstance(value, dict):
        parsed: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str) or not key.strip():
                raise GenerationPolicyError(f"{field} keys must be non-empty strings")
            parsed[key.strip()] = _provider_argument_value(item, f"{field}.{key}")
        return parsed
    raise GenerationPolicyError(f"{field} must be JSON-compatible")


def _text(value: object, default: str) -> str:
    if value is None:
        return default
    if not isinstance(value, str) or not value.strip():
        raise GenerationPolicyError("provider values must be non-empty strings")
    return value.strip()


def _optional_text(value: object) -> str | None:
    if value is None:
        return None
    return _text(value, "")


def _bool(value: object, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    raise GenerationPolicyError("boolean policy values must be true or false")


def _bool_value(value: object, field: str) -> bool:
    if isinstance(value, bool):
        return value
    raise GenerationPolicyError(f"{field} must be true or false")


def _enabled_value(value: object, field: str) -> bool:
    if value is None:
        return True
    if isinstance(value, bool):
        return value
    raise GenerationPolicyError(f"{field} must be true or false")
