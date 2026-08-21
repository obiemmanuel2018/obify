from __future__ import annotations

from typing import Protocol

from obify.domain import ResearchDossier
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState


class ResearchProvider(Protocol):
    """Research provider boundary for V2 source-grounded production."""

    name: str

    def research(self, context: PipelineContext, state: PipelineState) -> ResearchDossier | None:
        """Return a normalized dossier, or None when no research is available."""
