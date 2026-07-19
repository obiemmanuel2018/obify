from __future__ import annotations

import json
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request as UrlRequest
from urllib.request import urlopen


class TavilyError(RuntimeError):
    """Raised when the shared Tavily search transport fails."""


TavilySearchClient = Callable[[dict[str, Any], str], dict[str, Any]]


def tavily_search(payload: dict[str, Any], api_key: str) -> dict[str, Any]:
    """Execute one Tavily search request and return its object response."""

    data = json.dumps(payload).encode("utf-8")
    request = UrlRequest(
        "https://api.tavily.com/search",
        data=data,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=60) as response:
            body = response.read().decode("utf-8")
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise TavilyError(f"Tavily search failed with HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise TavilyError(f"Tavily search failed: {exc.reason}") from exc
    parsed = json.loads(body)
    if not isinstance(parsed, dict):
        raise TavilyError("Tavily search returned a non-object response.")
    return parsed
