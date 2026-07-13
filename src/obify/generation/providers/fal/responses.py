from __future__ import annotations

from typing import Any

from obify.generation.providers.fal.errors import FalModelResponseError


def image_url(response: object) -> str:
    if not isinstance(response, dict):
        raise FalModelResponseError("Fal returned an invalid image response")
    images = response.get("images")
    if isinstance(images, list) and images:
        url = _url_from_object(images[0])
        if url:
            return url
    for key in ("image", "output", "file"):
        url = _url_from_object(response.get(key))
        if url:
            return url
    raise FalModelResponseError("Fal response did not contain an image URL")


def video_url(response: object) -> str:
    if not isinstance(response, dict):
        raise FalModelResponseError("Fal returned an invalid video response")
    for key in ("video", "output", "file"):
        url = _url_from_object(response.get(key))
        if url:
            return url
    videos = response.get("videos")
    if isinstance(videos, list) and videos:
        url = _url_from_object(videos[0])
        if url:
            return url
    raise FalModelResponseError("Fal response did not contain a video URL")


def _url_from_object(value: object) -> str | None:
    if isinstance(value, str) and value.startswith(("http://", "https://")):
        return value
    if isinstance(value, dict):
        url = value.get("url")
        if isinstance(url, str) and url.startswith(("http://", "https://")):
            return url
    return None
