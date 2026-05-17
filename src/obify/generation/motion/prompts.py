from __future__ import annotations

from obify.generation.models import GenerationJob


def motion_prompt(job: GenerationJob) -> str:
    return (job.prompt or "").strip()
