from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class FalClientConfig:
    """Runtime settings for Fal model calls.

    Fal's Python SDK handles queue polling, CDN upload fallback, upload retries,
    and multipart uploads. Obify keeps these values explicit so provider
    behavior remains testable and reportable without mutating process env.
    """

    api_key: str | None = None
    default_timeout_sec: float = 120.0
    client_timeout_sec: float = 900.0
    start_timeout_sec: float | None = None
    with_logs: bool = False
    headers: dict[str, str] = field(default_factory=dict)

    def require_api_key(self) -> str:
        if not isinstance(self.api_key, str) or not self.api_key.strip():
            raise ValueError("missing Fal API key in settings.yaml")
        return self.api_key.strip()
