"""YouTube integration boundaries for intelligence features."""

from obify.intelligence.youtube.public.api import (
    GooglePublicYouTubeDataApi,
    PublicYouTubeApiError,
    PublicYouTubeDataApi,
    build_public_youtube_api,
)

__all__ = [
    "GooglePublicYouTubeDataApi",
    "PublicYouTubeApiError",
    "PublicYouTubeDataApi",
    "build_public_youtube_api",
]

# Preserve the original public API module path.
from importlib import import_module as _import_module
import sys as _sys

_sys.modules.setdefault(
    f"{__name__}.public_api", _import_module("obify.intelligence.youtube.public.api")
)
