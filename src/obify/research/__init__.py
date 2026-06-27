"""V2 research providers and normalization helpers."""

from obify.research.briefing import normalize_source_notes, research_briefing, research_validation_issues
from obify.discovery.providers.tavily import TavilyDiscoveryError, TavilyResearchProvider, tavily_response_to_dossier
from obify.research.providers.gpt_researcher import (
    GPTResearcherError,
    GPTResearcherProvider,
    gpt_researcher_output_to_dossier,
)
from obify.research.manual import ManualResearchProvider, research_dossier_from_mapping
from obify.research.normalizer import NORMALIZER_VERSION, ResearchNormalizerOptions, normalize_research_dossier
from obify.research.contracts import ResearchProvider
from obify.research.evidence import evidence_packet_for_role, evidence_packets_for_agents, persist_evidence_packets

TavilyResearchError = TavilyDiscoveryError

__all__ = [
    "GPTResearcherError",
    "GPTResearcherProvider",
    "ManualResearchProvider",
    "NORMALIZER_VERSION",
    "ResearchProvider",
    "ResearchNormalizerOptions",
    "TavilyResearchError",
    "TavilyResearchProvider",
    "evidence_packet_for_role",
    "evidence_packets_for_agents",
    "gpt_researcher_output_to_dossier",
    "normalize_research_dossier",
    "normalize_source_notes",
    "persist_evidence_packets",
    "research_briefing",
    "research_dossier_from_mapping",
    "research_validation_issues",
    "tavily_response_to_dossier",
]
