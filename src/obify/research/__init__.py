"""V2 research providers and normalization helpers."""

from obify.research.briefing import normalize_source_notes, research_briefing, research_validation_issues
from obify.research.gpt_researcher import (
    GPTResearcherError,
    GPTResearcherProvider,
    gpt_researcher_output_to_dossier,
)
from obify.research.manual import ManualResearchProvider, research_dossier_from_mapping
from obify.research.normalizer import ResearchNormalizerOptions, normalize_research_dossier
from obify.research.contracts import ResearchProvider
from obify.research.tavily import TavilyResearchError, TavilyResearchProvider, tavily_response_to_dossier

__all__ = [
    "GPTResearcherError",
    "GPTResearcherProvider",
    "ManualResearchProvider",
    "ResearchProvider",
    "ResearchNormalizerOptions",
    "TavilyResearchError",
    "TavilyResearchProvider",
    "gpt_researcher_output_to_dossier",
    "normalize_research_dossier",
    "normalize_source_notes",
    "research_briefing",
    "research_dossier_from_mapping",
    "research_validation_issues",
    "tavily_response_to_dossier",
]
