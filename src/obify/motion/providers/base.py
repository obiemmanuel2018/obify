from __future__ import annotations

from dataclasses import dataclass

from obify.domain.motion import MotionProviderRequest, MotionProviderResult
from obify.motion.contracts import MotionProviderCapabilities


class MotionProviderError(RuntimeError):
    """Raised when a motion provider cannot render a request."""


@dataclass(frozen=True)
class BaseMotionProvider:
    """Base class for concrete motion providers."""

    capabilities: MotionProviderCapabilities

    def render(self, request: MotionProviderRequest) -> MotionProviderResult:
        raise NotImplementedError
