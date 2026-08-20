from __future__ import annotations

from pathlib import Path

from obify.domain import CharacterProfile


MIN_CHARACTER_REFERENCE_DIMENSION = 256
SUPPORTED_CHARACTER_REFERENCE_FORMATS = {"JPEG", "PNG", "WEBP"}


class CharacterReferenceValidationError(ValueError):
    """Raised when generated canonical reference media is not technically usable."""


def validate_character_reference_image(path: Path) -> tuple[int, int, str]:
    if not path.is_file() or path.stat().st_size <= 0:
        raise CharacterReferenceValidationError(
            f"character reference does not exist or is empty: {path}"
        )
    try:
        from PIL import Image, UnidentifiedImageError
    except ImportError as exc:
        raise CharacterReferenceValidationError(
            "Pillow is required to validate generated character references."
        ) from exc
    try:
        with Image.open(path) as opened:
            opened.verify()
        with Image.open(path) as opened:
            width, height = opened.size
            image_format = str(opened.format or "").upper()
    except (OSError, ValueError, UnidentifiedImageError) as exc:
        raise CharacterReferenceValidationError(
            f"character reference is not a readable image: {path}"
        ) from exc
    if image_format not in SUPPORTED_CHARACTER_REFERENCE_FORMATS:
        raise CharacterReferenceValidationError(
            f"character reference format {image_format or 'unknown'} is not supported: {path}"
        )
    if min(width, height) < MIN_CHARACTER_REFERENCE_DIMENSION:
        raise CharacterReferenceValidationError(
            f"character reference is {width}x{height}; minimum dimension is "
            f"{MIN_CHARACTER_REFERENCE_DIMENSION}px: {path}"
        )
    return width, height, image_format


def character_reference_image_is_valid(path: Path) -> bool:
    try:
        validate_character_reference_image(path)
    except CharacterReferenceValidationError:
        return False
    return True


def next_character_reference_attempt(profile: CharacterProfile) -> int:
    return max((reference.attempt for reference in profile.references), default=0) + 1
