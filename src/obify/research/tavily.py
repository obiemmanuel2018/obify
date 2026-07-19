"""Compatibility exports for Tavily source discovery."""

from obify.integrations.tavily import TavilySearchClient, tavily_search
from obify.research.providers.tavily import (
    TavilyResearchError,
    TavilyResearchProvider,
    tavily_response_to_dossier,
)

__all__ = [
    "TavilyResearchError",
    "TavilyResearchProvider",
    "TavilySearchClient",
    "tavily_response_to_dossier",
    "tavily_search",
]