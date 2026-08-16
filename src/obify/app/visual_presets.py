"""Faceless YouTube visual presets used by channel scaffolds."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any


DEFAULT_VISUAL_PRESET = "stick_figure_lecture"
DEFAULT_VISUAL_STRENGTH = "balanced"
VISUAL_STRENGTHS = ("loose", "balanced", "strong")


@dataclass(frozen=True)
class VisualPreset:
    preset_id: str
    label: str
    description: str
    visual_identity: dict[str, Any]


_PRESETS = (
    VisualPreset(
        preset_id="stick_figure_lecture",
        label="Stick-figure lecture",
        description="Simple stickmen, crude diagrams, fast visual jokes, and white-background explainers.",
        visual_identity={
            "preset": "stick_figure_lecture",
            "variant": "comic_explainer",
            "art_direction": {
                "medium": "minimal stick-figure animation frames and simple whiteboard diagrams",
                "character_style": "faceless stick figures with clear poses and readable silhouettes",
                "linework": "plain black marker lines, deliberately rough but legible",
                "lighting": "flat clean whiteboard lighting with no cinematic shadows",
                "palette": "white background, black linework, one or two bright accent colors",
                "composition": "large simple gag or concept drawing, sparse labels, clear left-to-right explanation flow",
            },
            "channel_rules": {
                "no_readable_text": False,
                "use_split_panels": True,
                "use_symbolic_props": True,
                "avoid": [
                    "realistic humans",
                    "polished corporate vector characters",
                    "anime",
                    "childish nursery cartoon",
                    "complex backgrounds",
                    "cinematic glamour lighting",
                    "photorealism",
                ],
            },
        },
    ),
    VisualPreset(
        preset_id="whiteboard_hand_drawn",
        label="Whiteboard hand-drawn",
        description="Hand-drawn marker sketches, unfolding ideas, arrows, maps, and symbolic scenes.",
        visual_identity={
            "preset": "whiteboard_hand_drawn",
            "variant": "educational_storytelling",
            "art_direction": {
                "medium": "hand-drawn whiteboard illustration and marker sketch explainer",
                "character_style": "simple expressive drawn people only when needed, not mascot-heavy",
                "linework": "confident marker strokes with sketch texture and clean diagram arrows",
                "lighting": "bright neutral studio whiteboard lighting",
                "palette": "white, black marker, muted blue, yellow highlight, occasional red warning accent",
                "composition": "progressive drawing layout with one main idea, supporting arrows, and uncluttered negative space",
            },
            "channel_rules": {
                "no_readable_text": False,
                "use_split_panels": True,
                "use_symbolic_props": True,
                "avoid": [
                    "photorealism",
                    "AI gloss",
                    "cluttered notes",
                    "tiny unreadable labels",
                    "stock-photo compositions",
                    "anime",
                ],
            },
        },
    ),
    VisualPreset(
        preset_id="infographic_explainer",
        label="Infographic explainer",
        description="Flat vector scenes, charts, maps, icons, timelines, and labeled evidence.",
        visual_identity={
            "preset": "infographic_explainer",
            "variant": "data_story",
            "art_direction": {
                "medium": "flat vector infographic and motion-graphic explainer frames",
                "character_style": "simple faceless vector people used sparingly as scale references",
                "linework": "clean geometric shapes, icons, thin dividers, and crisp data marks",
                "lighting": "flat editorial lighting with high contrast between foreground and background",
                "palette": "off-white, charcoal, cobalt, teal, amber, red for risk",
                "composition": "one chart, map, timeline, or comparison system per frame with strong focal hierarchy",
            },
            "channel_rules": {
                "no_readable_text": False,
                "use_split_panels": True,
                "use_symbolic_props": True,
                "avoid": [
                    "busy dashboards",
                    "random 3D icons",
                    "stock illustration people",
                    "photorealistic scenes",
                    "decorative clutter",
                ],
            },
        },
    ),
    VisualPreset(
        preset_id="cinematic_documentary_broll",
        label="Cinematic documentary B-roll",
        description="Narration over generated stills, B-roll, documents, maps, rooms, and slow camera movement.",
        visual_identity={
            "preset": "cinematic_documentary_broll",
            "variant": "evidence_led",
            "art_direction": {
                "medium": "cinematic documentary stills, sourced-looking B-roll, documents, maps, and object studies",
                "character_style": "anonymous or partially obscured real-world subjects, no presenter",
                "linework": "natural photographic detail with clear documentary realism",
                "lighting": "motivated window, practical lamp, monitor, overcast, or archival light",
                "palette": "natural neutrals, deep charcoal, muted blue, paper cream, restrained warning red",
                "composition": "inspectable evidence object or location as hero subject with clean foreground-midground-background",
            },
            "channel_rules": {
                "no_readable_text": False,
                "use_split_panels": False,
                "use_symbolic_props": True,
                "avoid": [
                    "talking-head host",
                    "glamour lighting",
                    "fake trailer spectacle",
                    "random luxury imagery",
                    "AI over-sharpening",
                    "childish cartoon",
                ],
            },
        },
    ),
    VisualPreset(
        preset_id="archival_mystery",
        label="Archival mystery",
        description="Case files, redacted documents, grain, old photos, maps, newspapers, and investigation boards.",
        visual_identity={
            "preset": "archival_mystery",
            "variant": "case_file",
            "art_direction": {
                "medium": "archival documentary collage, case-file stills, old paper, maps, photos, and redactions",
                "character_style": "anonymous silhouettes, archival portraits, or cropped hands only when needed",
                "linework": "scanned-paper texture, stamped marks, map lines, document edges, and subtle grain",
                "lighting": "desk lamp, scanner bed, projector, or dim archive room lighting",
                "palette": "aged paper, ink black, tobacco brown, faded blue, redaction black, red string accent",
                "composition": "one evidence artifact or mystery clue per frame, arranged like an investigation file",
            },
            "channel_rules": {
                "no_readable_text": False,
                "use_split_panels": True,
                "use_symbolic_props": True,
                "avoid": [
                    "modern glossy UI",
                    "clean corporate graphics",
                    "bright childish colors",
                    "gore",
                    "fake readable newspaper walls",
                    "anime",
                ],
            },
        },
    ),
    VisualPreset(
        preset_id="dark_horror_stills",
        label="Dark horror stills",
        description="Moody story stills, dim locations, slow push-ins, VHS/noise texture, and restrained dread.",
        visual_identity={
            "preset": "dark_horror_stills",
            "variant": "slow_dread",
            "art_direction": {
                "medium": "dark atmospheric horror narration stills and slow cinematic image sequences",
                "character_style": "distant silhouettes, obscured faces, empty spaces, and implied presence",
                "linework": "soft grain, low-detail shadows, VHS or analog noise only when motivated",
                "lighting": "moonlight, flashlight, hallway light, sodium streetlight, or dim practical lamps",
                "palette": "near-black, cold blue, sickly green, rust red, muted gray",
                "composition": "negative space, single threatening detail, deep doorway or corridor, no explicit gore",
            },
            "channel_rules": {
                "no_readable_text": True,
                "use_split_panels": False,
                "use_symbolic_props": True,
                "avoid": [
                    "graphic gore",
                    "jump-scare faces",
                    "comedy cartoon",
                    "bright cheerful palettes",
                    "glamour lighting",
                    "busy text",
                ],
            },
        },
    ),
    VisualPreset(
        preset_id="motion_graphic_minimal",
        label="Motion graphic minimal",
        description="Bold type, abstract systems, icons, kinetic labels, clean charts, and tech/business explainers.",
        visual_identity={
            "preset": "motion_graphic_minimal",
            "variant": "editorial_system",
            "art_direction": {
                "medium": "minimal motion-graphic frames, bold typography, abstract systems, icons, and charts",
                "character_style": "no characters unless represented as simple abstract avatars",
                "linework": "precise geometric rules, clean grids, sharp masks, and simple icon strokes",
                "lighting": "flat high-contrast editorial presentation with no realistic lighting",
                "palette": "black, white, electric blue, signal green, amber, red for alerts",
                "composition": "large type or diagram as hero, one idea per frame, strong alignment and whitespace",
            },
            "channel_rules": {
                "no_readable_text": False,
                "use_split_panels": True,
                "use_symbolic_props": True,
                "avoid": [
                    "3D stock icons",
                    "gradient blobs",
                    "mascot characters",
                    "photorealism",
                    "cluttered dashboards",
                    "tiny type",
                ],
            },
        },
    ),
    VisualPreset(
        preset_id="screen_record_tutorial",
        label="Screen-record tutorial",
        description="Real UI captures, cursor motion, zooms, callouts, clean overlays, and workflow proof.",
        visual_identity={
            "preset": "screen_record_tutorial",
            "variant": "workflow_walkthrough",
            "art_direction": {
                "medium": "screen-record tutorial visuals, UI crops, cursor paths, callouts, zooms, and clean overlays",
                "character_style": "no characters; interface and workflow are the subject",
                "linework": "thin annotation arrows, rectangles, focus rings, and simple numbered markers",
                "lighting": "flat screen capture clarity with high-contrast overlays",
                "palette": "actual product UI colors with white, charcoal, blue callouts, and amber warnings",
                "composition": "full-screen UI proof with one highlighted control, result, or workflow step per frame",
            },
            "channel_rules": {
                "no_readable_text": False,
                "use_split_panels": True,
                "use_symbolic_props": False,
                "avoid": [
                    "fake UI",
                    "decorative stock images",
                    "random avatars",
                    "tiny unreadable screen text",
                    "unnecessary cinematic scenes",
                ],
            },
        },
    ),
    VisualPreset(
        preset_id="curiosity_listicle",
        label="Curiosity listicle",
        description="Fast mixed visuals, bright thumbnails, countdown energy, simple icons, and punchy captions.",
        visual_identity={
            "preset": "curiosity_listicle",
            "variant": "fast_countdown",
            "art_direction": {
                "medium": "fast-paced faceless listicle visuals mixing simple AI scenes, icons, captions, and comparison frames",
                "character_style": "generic faceless people or silhouettes only when they clarify scale or emotion",
                "linework": "clean bold shapes, punchy outlines, clear arrows, and large simple symbols",
                "lighting": "bright high-contrast editorial lighting",
                "palette": "white, black, bright yellow, cyan, red, and saturated accent colors",
                "composition": "big curiosity object, number marker, simple contrast, and mobile-readable visual hook",
            },
            "channel_rules": {
                "no_readable_text": False,
                "use_split_panels": True,
                "use_symbolic_props": True,
                "avoid": [
                    "generic stock-photo smiles",
                    "long paragraphs",
                    "tiny labels",
                    "overly dark scenes",
                    "serious documentary stiffness",
                    "random clutter",
                ],
            },
        },
    ),
    VisualPreset(
        preset_id="custom_later",
        label="Custom / decide later",
        description="Create the channel now with neutral placeholders, then edit visual_identity later.",
        visual_identity={
            "preset": "custom_later",
            "variant": None,
            "art_direction": {
                "medium": None,
                "character_style": None,
                "linework": None,
                "lighting": None,
                "palette": None,
                "composition": None,
            },
            "channel_rules": {
                "no_readable_text": None,
                "use_split_panels": None,
                "use_symbolic_props": None,
                "avoid": [],
            },
        },
    ),
)

VISUAL_PRESETS: dict[str, VisualPreset] = {preset.preset_id: preset for preset in _PRESETS}
VISUAL_PRESET_IDS = tuple(VISUAL_PRESETS)


def visual_preset_choices() -> tuple[VisualPreset, ...]:
    return _PRESETS


def visual_identity_for_preset(
    preset_id: str | None = None,
    *,
    strength: str | None = None,
) -> dict[str, Any]:
    resolved_id = _resolve_preset_id(preset_id)
    resolved_strength = _resolve_strength(strength)
    identity = copy.deepcopy(VISUAL_PRESETS[resolved_id].visual_identity)
    identity["strength"] = resolved_strength
    return identity


def visual_preset_label(preset_id: str | None) -> str:
    return VISUAL_PRESETS[_resolve_preset_id(preset_id)].label


def _resolve_preset_id(value: str | None) -> str:
    preset_id = (value or DEFAULT_VISUAL_PRESET).strip().lower().replace("-", "_")
    if preset_id not in VISUAL_PRESETS:
        raise ValueError(f"Unknown visual preset: {value}")
    return preset_id


def _resolve_strength(value: str | None) -> str:
    strength = (value or DEFAULT_VISUAL_STRENGTH).strip().lower().replace("-", "_")
    if strength not in VISUAL_STRENGTHS:
        raise ValueError(f"Unknown visual strength: {value}")
    return strength
