from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from obify.publishing.thumbnails import MAX_TEXT_OVERLAY_WORDS, clean_text_overlay

TARGET_ASPECT_RATIO = 16 / 9
MIN_WIDTH = 1200
MIN_HEIGHT = 675


@dataclass(frozen=True)
class ThumbnailInspection:
    path: Path
    valid_image: bool
    width: int | None = None
    height: int | None = None
    issues: tuple[str, ...] = ()


def inspect_thumbnail(path: Path) -> ThumbnailInspection:
    if not path.exists():
        return ThumbnailInspection(path=path, valid_image=False, issues=("file is missing",))
    try:
        from PIL import Image, UnidentifiedImageError
    except ImportError:
        return ThumbnailInspection(path=path, valid_image=False, issues=("Pillow is not installed",))

    try:
        with Image.open(path) as image:
            width, height = image.size
    except (UnidentifiedImageError, OSError):
        return ThumbnailInspection(path=path, valid_image=False, issues=("file is not a readable image",))

    issues: list[str] = []
    if width < MIN_WIDTH or height < MIN_HEIGHT:
        issues.append(f"image is smaller than recommended 1280x720 ({width}x{height})")
    aspect = width / height if height else 0
    if not aspect or abs(aspect - TARGET_ASPECT_RATIO) / TARGET_ASPECT_RATIO > 0.03:
        issues.append(f"image is not close to 16:9 ({width}x{height})")
    return ThumbnailInspection(
        path=path,
        valid_image=True,
        width=width,
        height=height,
        issues=tuple(issues),
    )


def publish_thumbnail_quality_issues(package: dict[str, Any], video_dir: Path) -> list[str]:
    thumbnail = package.get("thumbnail") if isinstance(package.get("thumbnail"), dict) else {}
    if not isinstance(thumbnail, dict):
        return []
    issues: list[str] = []
    overlay = clean_text_overlay(thumbnail.get("text_overlay"))
    if overlay and len(overlay.split()) > MAX_TEXT_OVERLAY_WORDS:
        issues.append("thumbnail text_overlay should be 1-4 words for mobile readability")
    generated_paths = thumbnail.get("generated_paths")
    if not isinstance(generated_paths, list):
        return issues
    for raw_path in generated_paths:
        if not isinstance(raw_path, str) or not raw_path.strip():
            continue
        path = video_dir / raw_path
        report = inspect_thumbnail(path)
        if not report.valid_image:
            if report.issues and "Pillow is not installed" not in report.issues:
                issues.append(f"thumbnail {raw_path}: {report.issues[0]}")
            continue
        for issue in report.issues:
            issues.append(f"thumbnail {raw_path}: {issue}")
    return issues


def apply_exact_text_overlay(path: Path, text: str, *, layout: str = "") -> bool:
    text = clean_text_overlay(text)
    if not text:
        return False
    try:
        from PIL import Image, ImageDraw, ImageFont, UnidentifiedImageError
    except ImportError:
        return False

    try:
        with Image.open(path) as source:
            image = source.convert("RGBA")
    except (UnidentifiedImageError, OSError):
        return False

    width, height = image.size
    draw = ImageDraw.Draw(image)
    font = _fit_font(text, draw, width, height)
    box = _text_box(text, draw, font)
    text_width = box[2] - box[0]
    text_height = box[3] - box[1]
    x, y = _overlay_position(layout, width, height, text_width, text_height)
    pad_x = max(18, int(width * 0.018))
    pad_y = max(12, int(height * 0.018))
    background = (
        max(0, x - pad_x),
        max(0, y - pad_y),
        min(width, x + text_width + pad_x),
        min(height, y + text_height + pad_y),
    )
    draw.rounded_rectangle(background, radius=max(8, int(height * 0.018)), fill=(0, 0, 0, 190))
    stroke = max(3, int(height * 0.01))
    draw.text(
        (x, y),
        text,
        font=font,
        fill=(255, 238, 70, 255),
        stroke_width=stroke,
        stroke_fill=(0, 0, 0, 255),
    )
    image.convert("RGB").save(path)
    return True


def _fit_font(text: str, draw: Any, width: int, height: int) -> Any:
    max_width = int(width * 0.45)
    max_height = int(height * 0.26)
    for size in range(int(height * 0.16), 24, -2):
        font = _load_font(size)
        box = _text_box(text, draw, font)
        if box[2] - box[0] <= max_width and box[3] - box[1] <= max_height:
            return font
    return _load_font(32)


def _load_font(size: int) -> Any:
    from PIL import ImageFont

    candidates = (
        "arialbd.ttf",
        "Arial Bold.ttf",
        "DejaVuSans-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/impact.ttf",
    )
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _text_box(text: str, draw: Any, font: Any) -> tuple[int, int, int, int]:
    box = draw.textbbox((0, 0), text, font=font, stroke_width=0)
    return int(box[0]), int(box[1]), int(box[2]), int(box[3])


def _overlay_position(
    layout: str,
    width: int,
    height: int,
    text_width: int,
    text_height: int,
) -> tuple[int, int]:
    raw = layout.lower()
    margin_x = int(width * 0.06)
    margin_y = int(height * 0.09)
    if "left" in raw:
        x = margin_x
    elif "center" in raw:
        x = (width - text_width) // 2
    else:
        x = width - text_width - margin_x
    if "top" in raw:
        y = margin_y
    elif "bottom" in raw:
        y = height - text_height - margin_y
    else:
        y = (height - text_height) // 2
    return max(0, x), max(0, y)
