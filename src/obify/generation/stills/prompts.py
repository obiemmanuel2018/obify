from __future__ import annotations

from obify.generation.models import GenerationJob


def still_prompt(job: GenerationJob) -> str:
    prompt = (job.prompt or "").strip()
    direction = job.params.get("template_direction")
    if not isinstance(direction, dict):
        return prompt
    visual = direction.get("visual_style_brief")
    if not isinstance(visual, dict):
        return prompt
    guidance = str(visual.get("prompt_guidance") or "").strip()
    if not guidance:
        return prompt
    adaptation = job.params.get("template_adaptation")
    technical = _technical_constraints(adaptation if isinstance(adaptation, dict) else {})
    guidance = " ".join(part for part in [guidance, technical] if part)
    if not prompt:
        return guidance
    return (
        f"{prompt} Template adaptation: {guidance}. "
        "Preserve the scene meaning exactly and do not add unsupported facts."
    )


def _technical_constraints(adaptation: dict) -> str:
    parts = []
    if adaptation.get("safe_areas"):
        parts.append(f"Safe-area constraints: {adaptation['safe_areas']}.")
    if adaptation.get("palette"):
        parts.append("Palette: " + ", ".join(str(item) for item in adaptation["palette"]) + ".")
    if adaptation.get("negative_space"):
        parts.append(f"Composition: {adaptation['negative_space']}.")
    if adaptation.get("avoid_rules"):
        parts.append("Avoid: " + "; ".join(str(item) for item in adaptation["avoid_rules"]) + ".")
    return " ".join(parts)
