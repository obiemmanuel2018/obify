from __future__ import annotations

from typing import Protocol

from obify.research.models import RawResearchResult, ResearchRequest


class ResearchProvider(Protocol):
    async def research(self, request: ResearchRequest) -> RawResearchResult:
        ...
