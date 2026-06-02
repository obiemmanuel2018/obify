from __future__ import annotations

from obify.research.models import RawResearchResult, ResearchRequest


class ManualResearchProvider:
    """Offline provider for manually supplied evidence and deterministic tests."""

    def __init__(self, result: RawResearchResult):
        self._result = result

    async def research(self, request: ResearchRequest) -> RawResearchResult:
        del request
        return self._result
