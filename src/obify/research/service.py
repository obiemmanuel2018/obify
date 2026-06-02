from __future__ import annotations

from pathlib import Path

from obify.research.artifacts import (
    default_research_artifact_dir,
    write_raw_research_artifacts,
    write_research_dossier,
)
from obify.research.models import ResearchDossier, ResearchRequest
from obify.research.normalization import normalize_research_result
from obify.research.providers.base import ResearchProvider


class ResearchService:
    def __init__(self, provider: ResearchProvider):
        self._provider = provider

    async def research(
        self,
        request: ResearchRequest,
        *,
        cache_dir: Path | None = None,
    ) -> ResearchDossier:
        result = await self._provider.research(request)
        target = cache_dir or default_research_artifact_dir(request.content_path)
        write_raw_research_artifacts(target, request=request, result=result)
        dossier = normalize_research_result(request, result)
        write_research_dossier(target, dossier)
        return dossier
