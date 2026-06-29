"""V2 research providers and normalization helpers."""

from __future__ import annotations

from importlib import import_module
from typing import Any


_EXPORTS = {
    "GPTResearcherError": "obify.research.providers.gpt_researcher",
    "GPTResearcherProvider": "obify.research.providers.gpt_researcher",
    "ManualResearchProvider": "obify.research.manual",
    "NORMALIZER_VERSION": "obify.research.normalizer",
    "ResearchProvider": "obify.research.contracts",
    "ResearchNormalizerOptions": "obify.research.normalizer",
    "TavilyResearchProvider": "obify.discovery.providers.tavily",
    "evidence_packet_for_role": "obify.research.evidence",
    "evidence_packets_for_agents": "obify.research.evidence",
    "gpt_researcher_output_to_dossier": "obify.research.providers.gpt_researcher",
    "normalize_research_dossier": "obify.research.normalizer",
    "normalize_source_notes": "obify.research.briefing",
    "persist_evidence_packets": "obify.research.evidence",
    "research_briefing": "obify.research.briefing",
    "research_dossier_from_mapping": "obify.research.manual",
    "research_validation_issues": "obify.research.briefing",
    "tavily_response_to_dossier": "obify.discovery.providers.tavily",
}

__all__ = (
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
)


def __getattr__(name: str) -> Any:
    if name == "TavilyResearchError":
        value = getattr(import_module("obify.discovery.providers.tavily"), "TavilyDiscoveryError")
    else:
        module_name = _EXPORTS.get(name)
        if module_name is None:
            raise AttributeError(f"module 'obify.research' has no attribute {name!r}")
        value = getattr(import_module(module_name), name)
    globals()[name] = value
    return value
