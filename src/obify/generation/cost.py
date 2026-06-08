from __future__ import annotations

from dataclasses import dataclass
from math import ceil

from obify.generation.models import AssetType, GenerationJob, GenerationPlan, JobStatus


FAL_FLUX_SCHNELL_COST_PER_MEGAPIXEL_USD = 0.003
FAL_KLING_21_MASTER_COST_PER_SECOND_USD = 0.28
ELEVENLABS_DEFAULT_COST_PER_1K_CREDITS_USD = 0.18
ELEVENLABS_MUSIC_COST_PER_MINUTE_USD = 0.30
ELEVENLABS_SFX_COST_PER_GENERATION_USD = 0.018
ELEVENLABS_SFX_COST_PER_SECOND_USD = 0.0036

FALLBACK_UNIT_COST_USD = {
    AssetType.STILL: 0.05,
    AssetType.MOTION: 0.50,
    AssetType.VIDEO: 0.75,
    AssetType.VOICEOVER: 0.10,
    AssetType.MUSIC: 0.25,
    AssetType.SFX: 0.05,
}

ELEVENLABS_CREDITS_PER_CHARACTER = {
    "eleven_multilingual_v2": 1.0,
    "eleven_turbo_v2_5": 0.5,
    "eleven_flash_v2_5": 0.5,
}

FAL_ONE_MEGAPIXEL_SIZES = {
    "square_hd",
    "square",
    "portrait_4_3",
    "portrait_16_9",
    "landscape_4_3",
    "landscape_16_9",
}


@dataclass(frozen=True)
class CostLine:
    asset_type: AssetType
    count: int
    unit_cost_usd: float
    provider: str | None = None
    model: str | None = None
    unit_label: str = "job"
    quantity: float | None = None
    timing_source: str | None = None

    @property
    def total_usd(self) -> float:
        return (self.quantity if self.quantity is not None else self.count) * self.unit_cost_usd

    @property
    def label(self) -> str:
        if self.provider and self.model:
            return f"{self.provider}/{self.model}"
        if self.provider:
            return self.provider
        if self.model:
            return self.model
        return "unknown-provider"


@dataclass(frozen=True)
class CostEstimate:
    lines: list[CostLine]

    @property
    def total_usd(self) -> float:
        return sum(line.total_usd for line in self.lines)

    @property
    def timing_sources(self) -> tuple[str, ...]:
        sources = {line.timing_source for line in self.lines if line.timing_source}
        return tuple(sorted(str(source) for source in sources))

    @property
    def timing_mode(self) -> str:
        return timing_mode_from_sources(self.timing_sources)


def estimate_plan_cost(plan: GenerationPlan) -> CostEstimate:
    grouped: dict[tuple[AssetType, str | None, str | None, str, float, str | None], CostLine] = {}
    for job in plan.jobs:
        if job.status != JobStatus.PENDING:
            continue
        line = estimate_job_cost(job)
        key = (
            line.asset_type,
            line.provider,
            line.model,
            line.unit_label,
            line.unit_cost_usd,
            line.timing_source,
        )
        previous = grouped.get(key)
        if previous is None:
            grouped[key] = line
            continue
        grouped[key] = CostLine(
            asset_type=previous.asset_type,
            count=previous.count + line.count,
            unit_cost_usd=previous.unit_cost_usd,
            provider=previous.provider,
            model=previous.model,
            unit_label=previous.unit_label,
            quantity=(previous.quantity or previous.count) + (line.quantity or line.count),
            timing_source=previous.timing_source,
        )
    return CostEstimate(lines=list(grouped.values()))


def estimate_job_cost(job: GenerationJob) -> CostLine:
    provider = job.provider
    model = job.model
    timing_source = _timing_source(job)

    if provider == "fal" and job.asset_type == AssetType.STILL and _is_fal_flux_schnell(model):
        return _fal_still_cost(job)
    if provider == "fal" and job.asset_type == AssetType.MOTION and _is_fal_kling_21_master(model):
        return _fal_motion_cost(job, timing_source=timing_source)
    if provider == "fal" and job.asset_type == AssetType.VIDEO and _is_fal_kling_21_master(model):
        return _fal_motion_cost(job, timing_source=timing_source)
    if provider == "elevenlabs" and job.asset_type == AssetType.VOICEOVER:
        return _elevenlabs_voiceover_cost(job)
    if provider == "elevenlabs_music" and job.asset_type == AssetType.MUSIC:
        return _elevenlabs_music_cost(job, timing_source=timing_source)
    if provider == "elevenlabs_sfx" and job.asset_type == AssetType.SFX:
        return _elevenlabs_sfx_cost(job, timing_source=timing_source)

    return CostLine(
        asset_type=job.asset_type,
        count=1,
        unit_cost_usd=FALLBACK_UNIT_COST_USD[job.asset_type],
        provider=provider,
        model=model,
        unit_label="job",
        timing_source=timing_source,
    )


def _fal_still_cost(job: GenerationJob) -> CostLine:
    size = str(job.params.get("size") or "").strip()
    megapixels = _image_megapixels(size)
    return CostLine(
        asset_type=job.asset_type,
        count=1,
        unit_cost_usd=FAL_FLUX_SCHNELL_COST_PER_MEGAPIXEL_USD,
        provider=job.provider,
        model=job.model,
        unit_label="megapixel",
        quantity=megapixels,
    )


def _fal_motion_cost(job: GenerationJob, *, timing_source: str | None) -> CostLine:
    duration = _duration_sec(job.params.get("duration_sec"))
    return CostLine(
        asset_type=job.asset_type,
        count=1,
        unit_cost_usd=FAL_KLING_21_MASTER_COST_PER_SECOND_USD,
        provider=job.provider,
        model=job.model,
        unit_label="second",
        quantity=duration,
        timing_source=timing_source,
    )


def _elevenlabs_voiceover_cost(job: GenerationJob) -> CostLine:
    text = job.prompt or ""
    model = job.model or "eleven_multilingual_v2"
    credits_per_character = ELEVENLABS_CREDITS_PER_CHARACTER.get(model, 1.0)
    credits = max(1.0, len(text) * credits_per_character)
    return CostLine(
        asset_type=job.asset_type,
        count=1,
        unit_cost_usd=ELEVENLABS_DEFAULT_COST_PER_1K_CREDITS_USD,
        provider=job.provider,
        model=job.model,
        unit_label="1k credits",
        quantity=credits / 1000,
    )


def _elevenlabs_music_cost(job: GenerationJob, *, timing_source: str | None) -> CostLine:
    duration_min = _duration_sec(job.params.get("duration_sec")) / 60
    return CostLine(
        asset_type=job.asset_type,
        count=1,
        unit_cost_usd=ELEVENLABS_MUSIC_COST_PER_MINUTE_USD,
        provider=job.provider,
        model=job.model,
        unit_label="minute",
        quantity=duration_min,
        timing_source=timing_source,
    )


def _elevenlabs_sfx_cost(job: GenerationJob, *, timing_source: str | None) -> CostLine:
    if job.params.get("duration_sec") is None:
        return CostLine(
            asset_type=job.asset_type,
            count=1,
            unit_cost_usd=ELEVENLABS_SFX_COST_PER_GENERATION_USD,
            provider=job.provider,
            model=job.model,
            unit_label="generation",
            timing_source=timing_source,
        )
    return CostLine(
        asset_type=job.asset_type,
        count=1,
        unit_cost_usd=ELEVENLABS_SFX_COST_PER_SECOND_USD,
        provider=job.provider,
        model=job.model,
        unit_label="second",
        quantity=_duration_sec(job.params.get("duration_sec")),
        timing_source=timing_source,
    )


def timing_mode_from_sources(sources: tuple[str, ...] | list[str] | set[str]) -> str:
    normalized = tuple(sorted(str(source) for source in sources if source))
    if not normalized:
        return "not_applicable"
    if normalized == ("measured_voiceover",):
        return "measured_voiceover"
    if len(normalized) == 1:
        return normalized[0]
    return "mixed"


def _timing_source(job: GenerationJob) -> str | None:
    if job.asset_type not in {AssetType.MOTION, AssetType.VIDEO, AssetType.MUSIC, AssetType.SFX}:
        return None
    value = job.params.get("timing_source")
    return str(value) if value is not None else None


def _duration_sec(value: object) -> float:
    if value is None:
        return 5.0
    try:
        duration = float(value)
    except (TypeError, ValueError):
        return 5.0
    return max(1.0, duration)


def _image_megapixels(size: str) -> float:
    if size in FAL_ONE_MEGAPIXEL_SIZES:
        return 1.0
    width, sep, height = size.lower().partition("x")
    if sep:
        try:
            return float(ceil((int(width) * int(height)) / 1_000_000))
        except ValueError:
            return 1.0
    return 1.0


def _is_fal_flux_schnell(model: str | None) -> bool:
    if model is None:
        return True
    normalized = model.lower()
    return normalized in {"openai/gpt-image-2", "flux/schnell", "flux-schnell"}


def _is_fal_kling_21_master(model: str | None) -> bool:
    if model is None:
        return True
    normalized = model.lower()
    return normalized in {
        "fal-ai/kling-video/v2.1/master/image-to-video",
        "kling-video/v2.1/master/image-to-video",
        "kling-2.1-master",
    }
