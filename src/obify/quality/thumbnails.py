from __future__ import annotations

import shutil
import struct
import zlib
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol

from obify.domain import AssetRef, AssetRequest, PublishPackage, ThumbnailCandidate, ThumbnailConcept, UploadChecklistItem
from obify.pipeline.context import PipelineContext


DEFAULT_THUMBNAIL_WIDTH = 1280
DEFAULT_THUMBNAIL_HEIGHT = 720


class ThumbnailImageProvider(Protocol):
    """Provider boundary for generated thumbnail images."""

    name: str

    def output_suffix(self, request: AssetRequest) -> str:
        """Return the image suffix this provider will write."""

    def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
        """Generate an image thumbnail candidate."""


@dataclass(frozen=True)
class ThumbnailSettings:
    candidate_count: int = 3
    selected_candidate: int = 1
    width: int = DEFAULT_THUMBNAIL_WIDTH
    height: int = DEFAULT_THUMBNAIL_HEIGHT

    @property
    def aspect_ratio(self) -> str:
        return "16:9"


def resolve_thumbnail_settings(settings: dict[str, Any]) -> ThumbnailSettings:
    raw_publish = settings.get("publish")
    publish = raw_publish if isinstance(raw_publish, dict) else {}
    raw_thumbnail = publish.get("thumbnail")
    thumbnail = raw_thumbnail if isinstance(raw_thumbnail, dict) else {}
    candidate_count = _bounded_int(thumbnail.get("candidate_count"), default=3, minimum=1, maximum=5)
    selected_candidate = _bounded_int(
        thumbnail.get("selected_candidate"),
        default=1,
        minimum=1,
        maximum=candidate_count,
    )
    width = _positive_int(thumbnail.get("width"), default=DEFAULT_THUMBNAIL_WIDTH)
    height = _positive_int(thumbnail.get("height"), default=DEFAULT_THUMBNAIL_HEIGHT)
    if width * 9 != height * 16:
        width = DEFAULT_THUMBNAIL_WIDTH
        height = DEFAULT_THUMBNAIL_HEIGHT
    return ThumbnailSettings(
        candidate_count=candidate_count,
        selected_candidate=selected_candidate,
        width=width,
        height=height,
    )


def generate_thumbnail_candidates(
    context: PipelineContext,
    package: PublishPackage,
    *,
    provider: ThumbnailImageProvider | None = None,
) -> PublishPackage:
    """Generate thumbnail candidates and selected thumbnail output."""

    settings = resolve_thumbnail_settings(context.settings)
    concepts = package.thumbnail_concepts or ()
    candidates: list[ThumbnailCandidate] = []
    prompt_records: list[dict[str, Any]] = []
    for index in range(1, settings.candidate_count + 1):
        concept = concepts[(index - 1) % len(concepts)] if concepts else _fallback_concept(package, index)
        candidate_id = f"thumbnail-{index:02d}"
        if provider is not None:
            request = _thumbnail_asset_request(package, concept, candidate_id=candidate_id, settings=settings)
            suffix = provider.output_suffix(request) or ".png"
            output_path = context.cache.asset_artifact("image", f"{candidate_id}{suffix}")
            asset = provider.generate(request, output_path)
            if not output_path.exists():
                raise RuntimeError(f"{candidate_id}: thumbnail provider {provider.name!r} did not write {output_path}")
            prompt_records.append(
                {
                    "candidate_id": candidate_id,
                    "concept_id": concept.concept_id,
                    "provider": provider.name,
                    "prompt": request.prompt,
                    "asset_id": asset.asset_id,
                }
            )
        else:
            output_path = context.cache.asset_artifact("image", f"{candidate_id}.png")
            _write_thumbnail_png(
                output_path,
                concept=concept,
                title=package.title,
                index=index,
                width=settings.width,
                height=settings.height,
            )
            prompt_records.append(
                {
                    "candidate_id": candidate_id,
                    "concept_id": concept.concept_id,
                    "provider": "deterministic_thumbnail",
                    "prompt": _thumbnail_prompt(package, concept, settings=settings),
                }
            )
        candidates.append(
            ThumbnailCandidate(
                candidate_id=candidate_id,
                path=context.project.relative_path(output_path),
                width=settings.width,
                height=settings.height,
                selected=index == settings.selected_candidate,
                concept_id=concept.concept_id,
            )
        )

    selected = candidates[settings.selected_candidate - 1]
    selected_path = context.project.dist_dir / "upload" / "thumbnail.png"
    selected_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(context.project.resolve(selected.path), selected_path)
    metadata = {
        **package.metadata,
        "thumbnail_settings": {
            "candidate_count": settings.candidate_count,
            "selected_candidate": settings.selected_candidate,
            "width": settings.width,
            "height": settings.height,
            "aspect_ratio": settings.aspect_ratio,
        },
        "thumbnail_generation_provider": provider.name if provider is not None else "deterministic_thumbnail",
        "thumbnail_prompts": tuple(prompt_records),
    }
    checklist = tuple(item for item in package.upload_checklist if item.item != "Thumbnail candidates generated")
    return replace(
        package,
        thumbnail_candidates=tuple(candidates),
        upload_checklist=(
            *checklist,
            UploadChecklistItem("Thumbnail candidates generated", True, context.project.relative_path(selected_path)),
        ),
        selected_thumbnail_path=context.project.relative_path(selected_path),
        metadata=metadata,
    )


def thumbnail_asset_requests(package: PublishPackage, *, settings: dict[str, Any]) -> tuple[AssetRequest, ...]:
    """Create normal image asset requests for upload thumbnail candidates."""

    thumbnail_settings = resolve_thumbnail_settings(settings)
    concepts = package.thumbnail_concepts or ()
    requests: list[AssetRequest] = []
    for index in range(1, thumbnail_settings.candidate_count + 1):
        concept = concepts[(index - 1) % len(concepts)] if concepts else _fallback_concept(package, index)
        candidate_id = f"thumbnail-{index:02d}"
        requests.append(_thumbnail_asset_request(package, concept, candidate_id=candidate_id, settings=thumbnail_settings))
    return tuple(requests)


def publish_package_with_thumbnail_assets(
    context: PipelineContext,
    package: PublishPackage,
    assets: tuple[AssetRef, ...],
) -> PublishPackage:
    """Attach resolved thumbnail asset paths to a publish package."""

    settings = resolve_thumbnail_settings(context.settings)
    thumbnail_assets = tuple(
        asset
        for asset in assets
        if asset.kind == "image" and asset.metadata.get("stage") == "thumbnail" and asset.metadata.get("publish_thumbnail")
    )
    if not thumbnail_assets:
        return package
    by_id = {asset.asset_id: asset for asset in thumbnail_assets}
    candidates: list[ThumbnailCandidate] = []
    for index in range(1, settings.candidate_count + 1):
        candidate_id = f"thumbnail-{index:02d}"
        asset = by_id.get(candidate_id)
        if asset is None:
            continue
        candidates.append(
            ThumbnailCandidate(
                candidate_id=candidate_id,
                path=context.project.relative_path(context.project.resolve(asset.path)),
                width=asset.width or settings.width,
                height=asset.height or settings.height,
                selected=index == settings.selected_candidate,
                concept_id=asset.metadata.get("concept_id") if isinstance(asset.metadata.get("concept_id"), str) else None,
            )
        )
    if not candidates:
        return package
    selected = next((candidate for candidate in candidates if candidate.selected), candidates[0])
    checklist = tuple(item for item in package.upload_checklist if item.item != "Thumbnail candidates generated")
    return replace(
        package,
        thumbnail_candidates=tuple(candidates),
        selected_thumbnail_path=selected.path,
        upload_checklist=(
            *checklist,
            UploadChecklistItem("Thumbnail candidates generated", True, selected.path),
        ),
        metadata={
            **package.metadata,
            "thumbnail_settings": {
                "candidate_count": settings.candidate_count,
                "selected_candidate": settings.selected_candidate,
                "width": settings.width,
                "height": settings.height,
                "aspect_ratio": settings.aspect_ratio,
            },
            "thumbnail_generation_provider": _thumbnail_provider_name(thumbnail_assets),
            "thumbnail_asset_request_ids": tuple(candidate.candidate_id for candidate in candidates),
        },
    )


def _thumbnail_asset_request(
    package: PublishPackage,
    concept: ThumbnailConcept,
    *,
    candidate_id: str,
    settings: ThumbnailSettings,
) -> AssetRequest:
    return AssetRequest(
        request_id=candidate_id,
        kind="image",
        prompt=_thumbnail_prompt(package, concept, settings=settings),
        style_tags=("youtube_thumbnail", "publish_thumbnail", settings.aspect_ratio),
        metadata={
            "stage": "thumbnail",
            "publish_thumbnail": True,
            "title": package.title,
            "concept_id": concept.concept_id,
            "overlay_text": concept.overlay_text,
            "source_hint": concept.source_hint,
            "width": settings.width,
            "height": settings.height,
            "aspect_ratio": settings.aspect_ratio,
        },
    )


def _thumbnail_provider_name(assets: tuple[AssetRef, ...]) -> str:
    providers = tuple(
        str(asset.metadata.get("provider"))
        for asset in assets
        if isinstance(asset.metadata.get("provider"), str) and asset.metadata.get("provider")
    )
    return providers[0] if providers else "asset_provider"


def _thumbnail_prompt(package: PublishPackage, concept: ThumbnailConcept, *, settings: ThumbnailSettings) -> str:
    lines = [
        "Create a high-retention YouTube thumbnail image.",
        f"Canvas: {settings.width}x{settings.height}, {settings.aspect_ratio} aspect ratio.",
        f"Video title: {package.title}.",
        f"Visual direction: {concept.visual_direction}.",
        f"Overlay text to reserve space for: {concept.overlay_text}.",
        "Make one clear emotional subject, strong contrast, simple silhouette, and clean negative space for later text overlay.",
        "Do not include readable text, logos, watermarks, UI, subtitles, captions, or random typography inside the generated image.",
    ]
    if concept.source_hint:
        lines.append(f"Source/reference hint: {concept.source_hint}.")
    if concept.rationale:
        lines.append(f"Why this should work: {concept.rationale}.")
    return "\n".join(lines)


def _write_thumbnail_png(
    path: Path,
    *,
    concept: ThumbnailConcept,
    title: str,
    index: int,
    width: int,
    height: int,
) -> None:
    canvas = _Canvas(width, height)
    palette = _palette(index)
    canvas.fill(palette["background"])
    canvas.fill_rect(0, 0, width, height, palette["background"])
    canvas.fill_rect(0, 0, max(18, width // 42), height, palette["accent"])
    canvas.fill_rect(width - max(42, width // 8), 0, max(42, width // 8), height, palette["deep"])
    canvas.fill_rect(width // 12, height // 10, width * 7 // 12, height * 4 // 5, palette["panel"])
    canvas.fill_rect(width // 12, height // 10, width * 7 // 12, max(8, height // 72), palette["accent"])
    canvas.fill_rect(width * 2 // 3, height // 5, width // 5, height // 3, palette["accent"])
    canvas.fill_rect(width * 2 // 3 + width // 40, height // 5 + height // 24, width // 5, height // 3, palette["shadow"])

    overlay = concept.overlay_text or title
    _draw_wrapped_text(
        canvas,
        overlay,
        x=width // 9,
        y=height // 4,
        max_width=width * 13 // 24,
        max_lines=3,
        color=(255, 255, 255),
        shadow=(0, 0, 0),
    )
    subtitle = concept.visual_direction or title
    _draw_wrapped_text(
        canvas,
        subtitle,
        x=width // 9,
        y=height * 3 // 4,
        max_width=width * 13 // 24,
        max_lines=2,
        color=palette["muted"],
        shadow=None,
        max_scale=6,
    )
    _draw_label(canvas, f"{index:02d}", width=width, height=height, color=palette["background"], background=palette["accent"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_encode_png(width, height, bytes(canvas.pixels)))


class _Canvas:
    def __init__(self, width: int, height: int) -> None:
        self.width = width
        self.height = height
        self.pixels = bytearray(width * height * 3)

    def fill(self, color: tuple[int, int, int]) -> None:
        row = bytes(color) * self.width
        for y in range(self.height):
            start = y * self.width * 3
            self.pixels[start : start + self.width * 3] = row

    def fill_rect(self, x: int, y: int, width: int, height: int, color: tuple[int, int, int]) -> None:
        x0 = max(0, x)
        y0 = max(0, y)
        x1 = min(self.width, x + width)
        y1 = min(self.height, y + height)
        if x1 <= x0 or y1 <= y0:
            return
        row = bytes(color) * (x1 - x0)
        for yy in range(y0, y1):
            start = (yy * self.width + x0) * 3
            self.pixels[start : start + len(row)] = row


def _draw_wrapped_text(
    canvas: _Canvas,
    text: str,
    *,
    x: int,
    y: int,
    max_width: int,
    max_lines: int,
    color: tuple[int, int, int],
    shadow: tuple[int, int, int] | None,
    max_scale: int = 22,
) -> None:
    lines = _wrap_text(text, max_chars=18, max_lines=max_lines)
    if not lines:
        return
    longest = max(len(line) for line in lines)
    scale = max(3, min(max_scale, max_width // max(1, longest * 6)))
    line_height = scale * 9
    for offset, line in enumerate(lines):
        yy = y + offset * line_height
        if shadow is not None:
            _draw_text(canvas, line, x + scale, yy + scale, scale=scale, color=shadow)
        _draw_text(canvas, line, x, yy, scale=scale, color=color)


def _draw_label(
    canvas: _Canvas,
    text: str,
    *,
    width: int,
    height: int,
    color: tuple[int, int, int],
    background: tuple[int, int, int],
) -> None:
    label_width = max(84, width // 12)
    label_height = max(54, height // 12)
    x = width - label_width - width // 30
    y = height - label_height - height // 24
    canvas.fill_rect(x, y, label_width, label_height, background)
    _draw_text(canvas, text, x + label_width // 5, y + label_height // 4, scale=max(5, height // 100), color=color)


def _draw_text(
    canvas: _Canvas,
    text: str,
    x: int,
    y: int,
    *,
    scale: int,
    color: tuple[int, int, int],
) -> None:
    cursor = x
    for char in text.upper():
        if char == " ":
            cursor += scale * 4
            continue
        pattern = _FONT.get(char, _FONT.get("?"))
        if pattern is not None:
            for row_index, row in enumerate(pattern):
                for col_index, enabled in enumerate(row):
                    if enabled == "1":
                        canvas.fill_rect(
                            cursor + col_index * scale,
                            y + row_index * scale,
                            scale,
                            scale,
                            color,
                        )
        cursor += scale * 6


def _wrap_text(text: str, *, max_chars: int, max_lines: int) -> tuple[str, ...]:
    words = [word.strip() for word in str(text or "").replace("\n", " ").split() if word.strip()]
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if len(candidate) <= max_chars or not current:
            current = candidate[:max_chars]
            continue
        lines.append(current)
        current = word[:max_chars]
        if len(lines) >= max_lines:
            break
    if current and len(lines) < max_lines:
        lines.append(current)
    return tuple(lines[:max_lines])


def _encode_png(width: int, height: int, rgb: bytes) -> bytes:
    stride = width * 3
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw.extend(rgb[y * stride : (y + 1) * stride])
    return b"".join(
        (
            b"\x89PNG\r\n\x1a\n",
            _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)),
            _chunk(b"IDAT", zlib.compress(bytes(raw), 6)),
            _chunk(b"IEND", b""),
        )
    )


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def _palette(index: int) -> dict[str, tuple[int, int, int]]:
    palettes = (
        {
            "background": (22, 24, 28),
            "panel": (43, 48, 55),
            "accent": (255, 191, 90),
            "deep": (12, 13, 16),
            "shadow": (119, 67, 29),
            "muted": (212, 219, 224),
        },
        {
            "background": (18, 35, 43),
            "panel": (34, 57, 66),
            "accent": (89, 202, 183),
            "deep": (8, 19, 25),
            "shadow": (30, 96, 89),
            "muted": (214, 233, 230),
        },
        {
            "background": (44, 23, 32),
            "panel": (68, 39, 50),
            "accent": (255, 101, 116),
            "deep": (22, 11, 16),
            "shadow": (126, 39, 51),
            "muted": (242, 221, 225),
        },
        {
            "background": (29, 29, 48),
            "panel": (49, 49, 77),
            "accent": (161, 139, 255),
            "deep": (15, 15, 26),
            "shadow": (72, 59, 139),
            "muted": (226, 224, 244),
        },
        {
            "background": (28, 37, 24),
            "panel": (48, 61, 42),
            "accent": (183, 222, 89),
            "deep": (14, 20, 12),
            "shadow": (82, 109, 37),
            "muted": (228, 239, 214),
        },
    )
    return palettes[(index - 1) % len(palettes)]


def _fallback_concept(package: PublishPackage, index: int) -> ThumbnailConcept:
    return ThumbnailConcept(
        concept_id=f"thumb-{index:02d}",
        overlay_text=package.title,
        visual_direction=package.title,
        source_hint="Generated from publish package title.",
        rationale="Fallback thumbnail concept.",
    )


def _bounded_int(value: Any, *, default: int, minimum: int, maximum: int) -> int:
    parsed = _positive_int(value, default=default)
    return max(minimum, min(maximum, parsed))


def _positive_int(value: Any, *, default: int) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, int) and value > 0:
        return value
    if isinstance(value, str) and value.strip().isdigit():
        parsed = int(value.strip())
        return parsed if parsed > 0 else default
    return default


_FONT: dict[str, tuple[str, ...]] = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01111", "10000", "10000", "10000", "10000", "10000", "01111"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01111", "10000", "10000", "10111", "10001", "10001", "01111"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("11111", "00100", "00100", "00100", "00100", "00100", "11111"),
    "J": ("00111", "00010", "00010", "00010", "10010", "10010", "01100"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "Q": ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "10101", "01010"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00010", "00100", "01000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "10000", "11110", "00001", "00001", "11110"),
    "6": ("01110", "10000", "10000", "11110", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00001", "01110"),
    "?": ("01110", "10001", "00001", "00010", "00100", "00000", "00100"),
    "!": ("00100", "00100", "00100", "00100", "00100", "00000", "00100"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    ".": ("00000", "00000", "00000", "00000", "00000", "01100", "01100"),
    "'": ("00100", "00100", "01000", "00000", "00000", "00000", "00000"),
}
