from __future__ import annotations

from obify.research.models import ResearchRequest


def discovery_enabled(request: ResearchRequest) -> bool:
    if request.metadata.get("discovery_stage") == "selected_topic":
        return False
    channel = request.metadata.get("channel")
    return (
        isinstance(channel, dict)
        and channel.get("mode") == "discovery_led"
    )


def research_objective(request: ResearchRequest) -> str:
    if request.metadata.get("query_override"):
        return request.query.strip()
    if not discovery_enabled(request):
        return request.query.strip()
    channel = request.metadata.get("channel")
    beat = channel.get("beat") if isinstance(channel, dict) else None
    if isinstance(beat, str) and beat.strip():
        return f"Discover the strongest current episode angle on this channel beat: {beat.strip()}"
    return "Discover the strongest current episode angle for this channel."
