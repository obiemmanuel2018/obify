"""FFmpeg motion filters for Obify scene visuals."""

from __future__ import annotations

from typing import Any


IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm"}


def visual_base_filter_chain(
    *,
    metadata: dict[str, Any],
    duration_sec: float,
    source_kind: str,
    clip_index: int | None = None,
    scene_fade: bool = True,
) -> str:
    """Build the base visual filter for scene image/video assets."""

    duration = max(0.1, float(duration_sec or 0.1))
    if source_kind == "image" and not _motion_disabled(metadata):
        chain = _ken_burns_chain(_motion_preset(metadata, clip_index=clip_index), duration)
    else:
        chain = _static_chain()
    if scene_fade:
        chain = _with_scene_fade(chain, duration)
    return chain


def source_kind_from_suffix(suffix: str) -> str:
    lowered = suffix.lower()
    if lowered in IMAGE_EXTENSIONS:
        return "image"
    if lowered in VIDEO_EXTENSIONS:
        return "video"
    return "fallback"


def _static_chain() -> str:
    return "scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p"


def _ken_burns_chain(preset: str, duration_sec: float) -> str:
    frames = max(3, int(round(duration_sec * 30)))
    denominator = max(1, frames - 1)
    zoom, x_expr, y_expr = _ken_burns_expressions(preset, denominator)
    return (
        "scale=1500:844:force_original_aspect_ratio=increase,"
        "crop=1500:844,"
        f"zoompan=z='{zoom}':x='{x_expr}':y='{y_expr}':d={frames}:s=1280x720:fps=30,"
        f"trim=duration={duration_sec:.3f},setpts=PTS-STARTPTS,setsar=1,format=yuv420p"
    )


def _ken_burns_expressions(preset: str, denominator: int) -> tuple[str, str, str]:
    if preset == "slow_pull_out":
        return (
            "max(1.08-0.08*on/{denominator},1.0)".format(denominator=denominator),
            "iw/2-(iw/zoom/2)",
            "ih/2-(ih/zoom/2)",
        )
    if preset == "left_to_right_pan":
        return (
            "1.08",
            f"(iw-iw/zoom)*on/{denominator}",
            "ih/2-(ih/zoom/2)",
        )
    if preset == "right_to_left_pan":
        return (
            "1.08",
            f"(iw-iw/zoom)*(1-on/{denominator})",
            "ih/2-(ih/zoom/2)",
        )
    if preset in {"vertical_reveal", "evidence_scan"}:
        return (
            "1.10",
            "iw/2-(iw/zoom/2)",
            f"(ih-ih/zoom)*on/{denominator}",
        )
    return (
        "min(1.0+0.08*on/{denominator},1.08)".format(denominator=denominator),
        "iw/2-(iw/zoom/2)",
        "ih/2-(ih/zoom/2)",
    )


def _with_scene_fade(chain: str, duration_sec: float) -> str:
    fade_in = min(0.18, duration_sec / 4)
    fade_out = min(0.22, duration_sec / 4)
    fade_out_start = max(0.0, duration_sec - fade_out)
    return f"{chain},fade=t=in:st=0:d={fade_in:.3f},fade=t=out:st={fade_out_start:.3f}:d={fade_out:.3f}"


def _motion_preset(metadata: dict[str, Any], *, clip_index: int | None) -> str:
    raw = (
        metadata.get("motion_preset")
        or metadata.get("motion_style")
        or _motion_from_clip_intent(metadata)
        or "slow_push_in"
    )
    preset = str(raw or "slow_push_in").strip() or "slow_push_in"
    if preset == "subtle_split_pan":
        return "slow_push_in"
    if preset == "alternate_pan":
        return "left_to_right_pan" if (clip_index or 0) % 2 == 0 else "right_to_left_pan"
    return preset


def _motion_from_clip_intent(metadata: dict[str, Any]) -> str | None:
    kind = str(metadata.get("kind") or "").lower()
    text = " ".join(
        str(value or "").lower()
        for value in (
            metadata.get("visual_brief"),
            metadata.get("narration"),
            metadata.get("anchor_source"),
        )
    )
    nested = metadata.get("metadata")
    if isinstance(nested, dict):
        text = f"{text} " + " ".join(str(value or "").lower() for value in nested.values())
    if "timeline" in text or "map" in text:
        return "left_to_right_pan"
    if kind == "graphic":
        return "evidence_scan"
    if "reveal" in text or "uncover" in text or "vertical" in text:
        return "vertical_reveal"
    if "contrast" in text or "before" in text and "after" in text:
        return "alternate_pan"
    if "pull back" in text or "wide" in text or "scale" in text:
        return "slow_pull_out"
    return None


def _motion_disabled(metadata: dict[str, Any]) -> bool:
    if metadata.get("motion_disabled") is True:
        return True
    if str(metadata.get("visual_sensitivity") or "").lower() in {"chart", "document", "receipt", "map"}:
        return True
    return False
