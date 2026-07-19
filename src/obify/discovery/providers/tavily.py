"""Compatibility exports for the pre-split Tavily provider module."""

from obify.discovery.topics.tavily import (
    TavilyDiscoveryError,
    TavilyTopicDiscoveryProvider,
)
from obify.integrations.tavily import TavilySearchClient, tavily_search
from obify.research.providers.tavily import (
    TavilyResearchError,
    TavilyResearchProvider,
    tavily_response_to_dossier,
)

__all__ = [
    "TavilyDiscoveryError",
    "TavilyResearchError",
    "TavilyResearchProvider",
    "TavilySearchClient",
    "TavilyTopicDiscoveryProvider",
    "tavily_response_to_dossier",
    "tavily_search",
]