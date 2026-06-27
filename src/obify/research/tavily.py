"""Compatibility import for Tavily source discovery.

Tavily is now part of `obify.discovery`; production research should use
`obify.research.providers.gpt_researcher`.
"""

from obify.discovery.providers.tavily import (
    TavilyDiscoveryError,
    TavilyResearchProvider,
    tavily_response_to_dossier,
    tavily_search,
)

TavilyResearchError = TavilyDiscoveryError

__all__ = [
    "TavilyResearchError",
    "TavilyResearchProvider",
    "tavily_response_to_dossier",
    "tavily_search",
]
