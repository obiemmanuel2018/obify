from __future__ import annotations


class FalProviderError(RuntimeError):
    """Base error for Fal provider integration failures."""


class FalClientError(FalProviderError):
    """Raised when the Fal client library or request lifecycle fails."""


class FalUploadError(FalClientError):
    """Raised when a local file cannot be uploaded to Fal CDN."""


class FalModelResponseError(FalClientError):
    """Raised when a Fal model response does not match the expected schema."""


class FalImageProviderError(FalProviderError):
    """Raised when Fal image generation cannot honour the requested policy."""
