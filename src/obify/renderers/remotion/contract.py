from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from obify.core.models import MotionVisual, Scene, SceneList, StillVisual, VideoVisual


PresentationProfile = Literal[
    "news",
    "documentary",
    "storytelling",
    "finance",
    "tech_review",
    "education",
    "sports",
]
VisualRole = Literal[
    "hero",
    "evidence",
    "background_context",
    "comparison",
    "portrait",
    "timeline",
]
VisualKind = Literal["image", "motion", "video"]
VisualFocus = Literal["center", "left", "right", "top", "bottom", "face", "object"]
HighlightKind = Literal["callout", "quote", "number", "location", "fact"]
MotionMood = Literal["calm", "broadcast", "cinematic", "emotional", "data"]


@dataclass(frozen=True)
class PresentationVisual:
    kind: VisualKind
    src: str
    role: VisualRole = "hero"
    focus: VisualFocus = "center"
    fit: str = "cover"
    asset_id: str | None = None


@dataclass(frozen=True)
class PresentationMessage:
    headline: str
    supporting_line: str | None = None


@dataclass(frozen=True)
class PresentationHighlight:
    kind: HighlightKind
    text: str
    anchor: str = "right-center"


@dataclass(frozen=True)
class PresentationTiming:
    duration_in_frames: int
    headline_in_frame: int = 8
    highlight_in_frame: int | None = None


@dataclass(frozen=True)
class PresentationMotion:
    mood: MotionMood = "calm"
    visual_move: str = "slow_push"
    text_reveal: str = "fade_up"


@dataclass(frozen=True)
class PresentationSafeArea:
    top: int = 80
    right: int = 96
    bottom: int = 92
    left: int = 96


@dataclass(frozen=True)
class PresentationBrand:
    fonts: dict[str, str]
    colors: dict[str, str]
    logo: str | None = None


@dataclass(frozen=True)
class PresentationScene:
    scene_id: str
    profile: PresentationProfile
    visual: PresentationVisual | None
    message: PresentationMessage
    supporting_line: str | None = None
    highlight: PresentationHighlight | None = None
    data_blocks: list[dict[str, Any]] = field(default_factory=list)
    timing: PresentationTiming | None = None
    motion: PresentationMotion = field(default_factory=PresentationMotion)
    safe_area: PresentationSafeArea = field(default_factory=PresentationSafeArea)
    layout_variant: str | None = None


@dataclass(frozen=True)
class PresentationContract:
    version: int
    default_profile: PresentationProfile
    brand: PresentationBrand
    scenes: list[PresentationScene]


def build_presentation_contract(
    *,
    scene_list: SceneList,
    public_dir: Path,
    fps: int,
    fonts: dict[str, Any],
    colors: dict[str, Any],
    default_profile: str | None = None,
    source_label: str | None = None,
    scene_contexts: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    profile = _profile(default_profile)
    scene_contexts = scene_contexts or {}
    contract = PresentationContract(
        version=1,
        default_profile=profile,
        brand=PresentationBrand(
            fonts={str(key): str(value) for key, value in fonts.items()},
            colors={str(key): str(value) for key, value in colors.items()},
        ),
        scenes=[
            _presentation_scene(
                scene,
                public_dir=public_dir,
                fps=fps,
                profile=profile,
                source_label=source_label,
                context=scene_contexts.get(scene.id, {}),
            )
            for scene in scene_list.scenes
        ],
    )
    return _drop_none(asdict(contract))


def _presentation_scene(
    scene: Scene,
    *,
    public_dir: Path,
    fps: int,
    profile: PresentationProfile,
    source_label: str | None,
    context: dict[str, Any],
) -> PresentationScene:
    title_overlay = next((item for item in scene.text_overlays if item.kind == "title"), None)
    caption_overlay = next((item for item in scene.text_overlays if item.kind == "caption"), None)
    resolved_profile = _profile(_string(context.get("profile")) or profile)
    headline = (
        _screen_headline(title_overlay.text if title_overlay else None)
        or _screen_headline(_string(context.get("headline")))
        or _scene_label(scene.id)
    )
    supporting = (
        _screen_support(caption_overlay.text if caption_overlay else None, headline=headline)
        or _screen_support(_string(context.get("supporting_line")), headline=headline)
        or _screen_support(source_label, headline=headline)
    )
    highlight = _highlight_from_context(context, headline=headline, supporting=supporting)
    duration = max(1, round(scene.duration_sec * fps))
    return PresentationScene(
        scene_id=scene.id,
        profile=resolved_profile,
        visual=_primary_visual(scene, public_dir=public_dir),
        message=PresentationMessage(
            headline=headline,
            supporting_line=supporting,
        ),
        supporting_line=supporting,
        highlight=highlight,
        timing=PresentationTiming(
            duration_in_frames=duration,
            highlight_in_frame=round(duration * 0.38) if highlight else None,
        ),
        motion=PresentationMotion(mood=_motion_mood(resolved_profile)),
    )


def _primary_visual(scene: Scene, *, public_dir: Path) -> PresentationVisual | None:
    if not scene.visuals:
        return None
    clip = scene.visuals[0]
    visual = clip.visual
    if isinstance(visual, StillVisual):
        return PresentationVisual(
            kind="image",
            src=_public_asset_src(visual.path, public_dir=public_dir),
            role=_visual_role(clip.shot_type),
            focus=_visual_focus(clip.camera.anchor if clip.camera else None, clip.shot_type),
            fit=visual.fit,
            asset_id=clip.id,
        )
    if isinstance(visual, MotionVisual):
        return PresentationVisual(
            kind="motion",
            src=_public_asset_src(visual.path, public_dir=public_dir),
            role=_visual_role(clip.shot_type),
            focus=_visual_focus(clip.camera.anchor if clip.camera else None, clip.shot_type),
            fit=visual.fit,
            asset_id=clip.id,
        )
    if isinstance(visual, VideoVisual):
        return PresentationVisual(
            kind="video",
            src=_public_asset_src(visual.path, public_dir=public_dir),
            role=_visual_role(clip.shot_type),
            focus=_visual_focus(clip.camera.anchor if clip.camera else None, clip.shot_type),
            fit=visual.fit,
            asset_id=clip.id,
        )
    return None


def _public_asset_src(path: Path, *, public_dir: Path) -> str:
    relative = path.resolve().relative_to(public_dir.resolve())
    return f"public:{relative.as_posix()}"


def _profile(raw: str | None) -> PresentationProfile:
    normalized = (raw or "news").strip().lower().replace("-", "_")
    aliases = {
        "general_news": "news",
        "current_affairs": "news",
        "reported_update": "news",
        "news_report": "news",
        "market_explainer": "finance",
        "macro": "finance",
        "macroeconomic": "finance",
        "microeconomic": "finance",
        "economics": "finance",
        "business": "finance",
        "markets": "finance",
        "documentary_narrative": "documentary",
        "long_form_narrative": "storytelling",
        "narrative": "storytelling",
        "story": "storytelling",
        "tech": "tech_review",
        "technology": "tech_review",
        "product_review": "tech_review",
        "explainer": "education",
        "educational_explainer": "education",
        "educational": "education",
        "sports_report": "sports",
        "sport": "sports",
    }
    candidate = aliases.get(normalized, normalized)
    allowed = {
        "news",
        "documentary",
        "storytelling",
        "finance",
        "tech_review",
        "education",
        "sports",
    }
    return candidate if candidate in allowed else "news"  # type: ignore[return-value]


def _motion_mood(profile: PresentationProfile) -> MotionMood:
    if profile == "news":
        return "broadcast"
    if profile == "documentary":
        return "cinematic"
    if profile == "storytelling":
        return "emotional"
    if profile in {"finance", "sports", "tech_review"}:
        return "data"
    return "calm"


def _visual_role(shot_type: str | None) -> VisualRole:
    if shot_type in {"detail", "insert"}:
        return "evidence"
    if shot_type == "closeup":
        return "portrait"
    return "hero"


def _visual_focus(anchor: str | None, shot_type: str | None) -> VisualFocus:
    if anchor == "face_left_third":
        return "face"
    if anchor == "object_right" or shot_type in {"detail", "insert"}:
        return "object"
    if anchor == "horizon":
        return "top"
    return "center"


def _scene_label(scene_id: str) -> str:
    return scene_id.replace("_", " ").replace("-", " ").strip().title() or "Scene"


PRESENTATION_LABEL_PREFIXES = (
    "news brief",
    "the headline",
    "headline",
    "visual montage",
    "fact check",
    "latest",
    "source",
    "verified update",
    "update",
    "chapter",
    "act",
)


def _screen_headline(value: str | None) -> str | None:
    text = _strip_presentation_label(_clean_text(value))
    if not text:
        return None
    if re.fullmatch(r"scene\s+\d+", text.lower()):
        return None
    return _limit_words(text, max_words=10, max_chars=76)


def _screen_support(value: str | None, *, headline: str) -> str | None:
    text = _strip_presentation_label(_clean_text(value))
    if not text:
        return None
    if _same_screen_idea(text, headline):
        return None
    return _limit_words(text, max_words=8, max_chars=44)


def _screen_highlight(value: str | None, *, headline: str, supporting: str | None) -> str | None:
    text = _strip_presentation_label(_clean_text(value))
    if not text:
        return None
    if _same_screen_idea(text, headline) or _same_screen_idea(text, supporting):
        return None
    return _limit_words(text, max_words=14, max_chars=86)


def _strip_presentation_label(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip(" ,:;-")
    for _ in range(2):
        lowered = text.lower()
        replaced = False
        for prefix in PRESENTATION_LABEL_PREFIXES:
            if lowered == prefix:
                return None
            if lowered.startswith(prefix + ":"):
                text = text[len(prefix) + 1 :].strip(" ,:;-")
                replaced = True
                break
            if lowered.startswith(prefix + " - "):
                text = text[len(prefix) + 3 :].strip(" ,:;-")
                replaced = True
                break
        if not replaced:
            break
    return text or None


def _limit_words(value: str, *, max_words: int, max_chars: int) -> str:
    words = value.split()
    text = " ".join(words[:max_words])
    if len(text) <= max_chars:
        return text
    clipped = text[:max_chars].rsplit(" ", 1)[0].strip(" ,:;-")
    return clipped or text[:max_chars].strip(" ,:;-")


def _clean_text(value: str | None) -> str | None:
    if value is None:
        return None
    compact = " ".join(value.split())
    return compact or None


def _highlight_from_context(
    context: dict[str, Any],
    *,
    headline: str,
    supporting: str | None,
) -> PresentationHighlight | None:
    text = _screen_highlight(
        _string(context.get("highlight")),
        headline=headline,
        supporting=supporting,
    )
    if not text:
        return None
    kind = _string(context.get("highlight_kind")) or "callout"
    if kind not in {"callout", "quote", "number", "location", "fact"}:
        kind = "callout"
    anchor = _string(context.get("highlight_anchor")) or "right-center"
    return PresentationHighlight(
        kind=kind,  # type: ignore[arg-type]
        text=text,
        anchor=anchor,
    )


def _string(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _comparison_key(value: str | None) -> str:
    if not value:
        return ""
    return "".join(char.lower() for char in value if char.isalnum())


def _same_screen_idea(left: str | None, right: str | None) -> bool:
    left_key = _comparison_key(left)
    right_key = _comparison_key(right)
    if not left_key or not right_key:
        return False
    return left_key == right_key or left_key in right_key or right_key in left_key


def _drop_none(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _drop_none(item) for key, item in value.items() if item is not None}
    if isinstance(value, list):
        return [_drop_none(item) for item in value]
    return value
