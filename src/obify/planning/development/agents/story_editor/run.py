from __future__ import annotations

import re
from typing import Any

from obify.core.settings import PlanningSettings
from obify.planning.development.agents.base import RoleSpec
from obify.planning.development.agents.common import artifact
from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult


SPEC = RoleSpec(
    role="story_editor",
    title="Story Editor",
    instructions=(
        "Create the locked editorial map for downstream agents; do not write the final video script. "
        "Use the Producer brief and source material to define the central promise, viewer question, truth boundaries, "
        "and scene-ready narrative beats. Preserve source-bound names, sequence, claims, theology, history, and "
        "user-supplied meaning exactly; separate interpretation from fact. "
        "Each narrative beat must state what changes, why it matters, the emotional state, what must be preserved, "
        "and the visual/audio potential available to Scene Writer, Visual Director, and Sound & Music Designer. "
        "Use allowed_inference only for pacing, atmosphere, emphasis, implied emotion, or scene order when the source "
        "supports it. Use must_not_invent for unsupported dialogue, new named characters, new miracles/events, causal "
        "claims, dates, locations, or moral conclusions. "
        "Tie emotional_arc directly to narrative beat ids; it should clarify progression and intensity, not create a "
        "second outline. Scene writing guidance should define target scene count, voiceover posture, emphasis, and "
        "avoid-list clearly enough that later agents do not reinterpret the raw story."
    ),
    expected_data={
        "enhanced_story": "string",
        "story_summary": "string",
        "core_promise": "string",
        "narrative_beats": [
            {
                "id": "stable beat id such as beat_01",
                "title": "string",
                "summary": "string",
                "source_anchor": "string",
                "emotional_state": "string",
                "must_preserve": ["string"],
                "visual_potential": "string",
                "audio_potential": "string",
            }
        ],
        "emotional_arc": [
            {
                "beat_id": "string",
                "emotion": "string",
                "intensity": "1-10 integer",
                "purpose": "string",
            }
        ],
        "story_contract": {
            "must_preserve": ["string"],
            "allowed_inference": ["string"],
            "must_not_invent": ["string"],
        },
        "truth_review": {
            "verified_source_claims": ["string"],
            "interpretive_framing": ["string"],
            "unsupported_or_risky_claims": ["string"],
        },
        "scene_writing_guidance": {
            "recommended_scene_count": "integer or string range",
            "target_duration": "string or null",
            "target_word_count": "integer or null",
            "voiceover_style": "string",
            "emphasize": ["string"],
            "avoid": ["string"],
        },
    },
)


def run(context: DevelopmentChainContext, settings: PlanningSettings) -> StageResult:
    del settings
    request = context.request
    producer = artifact(context, "producer")
    enhanced = request.body.strip()
    if producer.get("readiness") == "needs_story_edit":
        enhanced = (
            f"{enhanced}\n\n"
            "Agent story enhancement is required before final scene writing."
        )
    title = request.title or request.path.stem.replace("-", " ").replace("_", " ").title()
    truth_sensitivity = _string(producer.get("truth_sensitivity")) or "low"
    sentences = _sentences(enhanced)
    beats = _narrative_beats(sentences)
    contract = _story_contract(request.body, producer, truth_sensitivity)
    data = {
        "enhanced_story": enhanced,
        "story_summary": enhanced[:280],
        "core_promise": _core_promise(title, producer),
        "narrative_beats": beats,
        "emotional_arc": _emotional_arc(beats),
        "story_contract": contract,
        "truth_review": _truth_review(sentences, truth_sensitivity),
        "scene_writing_guidance": _scene_writing_guidance(beats, producer),
    }
    return StageResult(
        stage="story_editor",
        summary=f"Prepared locked narrative map with {len(beats)} beat(s).",
        data=data,
    )


def _sentences(text: str) -> list[str]:
    chunks = [
        item.strip()
        for item in re.split(r"(?<=[.!?])\s+|\n\s*\n", text)
        if item.strip()
    ]
    return chunks or [text.strip()]


def _narrative_beats(sentences: list[str]) -> list[dict[str, Any]]:
    beats: list[dict[str, Any]] = []
    grouped = _group_sentences(sentences)
    total = len(grouped)
    for index, group in enumerate(grouped, start=1):
        summary = " ".join(group).strip()
        beat_id = f"beat_{index:02d}"
        beats.append(
            {
                "id": beat_id,
                "title": _beat_title(summary, index),
                "summary": summary,
                "source_anchor": summary[:220],
                "emotional_state": _emotional_state(summary, index, total),
                "must_preserve": [summary[:220]],
                "visual_potential": _visual_potential(summary),
                "audio_potential": _audio_potential(summary),
            }
        )
    return beats


def _group_sentences(sentences: list[str]) -> list[list[str]]:
    groups: list[list[str]] = []
    buffer: list[str] = []
    words = 0
    for sentence in sentences:
        sentence_words = len(sentence.split())
        if buffer and words + sentence_words > 45:
            groups.append(buffer)
            buffer = []
            words = 0
        buffer.append(sentence)
        words += sentence_words
    if buffer:
        groups.append(buffer)
    return groups


def _beat_title(text: str, index: int) -> str:
    words = re.findall(r"[A-Za-z0-9']+", text)
    title_words = words[:5] or [f"Beat {index:02d}"]
    return " ".join(word.capitalize() for word in title_words)


def _story_contract(
    body: str,
    producer: dict[str, Any],
    truth_sensitivity: str,
) -> dict[str, list[str]]:
    producer_preserve = _string_list(producer.get("must_preserve"))
    must_preserve = producer_preserve or [body.strip()[:220]]
    allowed_inference = [
        "Visual atmosphere, pacing, and scene emphasis may be inferred from the source.",
    ]
    must_not_invent = [
        "Do not add unsupported factual claims or named characters.",
    ]
    if truth_sensitivity == "high":
        must_not_invent.append("Qualify or remove claims that cannot be grounded in the source.")
    return {
        "must_preserve": must_preserve,
        "allowed_inference": allowed_inference,
        "must_not_invent": must_not_invent,
    }


def _truth_review(sentences: list[str], truth_sensitivity: str) -> dict[str, list[str]]:
    verified = sentences[:8]
    interpretive = [
        "Cinematic pacing, atmosphere, emotional emphasis, and scene grouping may be shaped without adding new facts.",
    ]
    risky = []
    if truth_sensitivity == "high":
        risky.append("Any new historical, theological, or causal claim must be grounded or removed.")
    return {
        "verified_source_claims": verified,
        "interpretive_framing": interpretive,
        "unsupported_or_risky_claims": risky,
    }


def _scene_writing_guidance(
    beats: list[dict[str, Any]],
    producer: dict[str, Any],
) -> dict[str, Any]:
    avoid = _string_list(producer.get("must_preserve"))
    return {
        "recommended_scene_count": len(beats),
        "target_duration": _string(producer.get("target_duration")) or None,
        "target_word_count": producer.get("target_word_count") if isinstance(producer.get("target_word_count"), int) else None,
        "voiceover_style": _string(producer.get("tone")) or "clear, cinematic, restrained",
        "emphasize": _string_list(producer.get("editorial_priorities")),
        "avoid": avoid,
    }


def _emotional_arc(beats: list[dict[str, Any]]) -> list[dict[str, Any]]:
    arc = []
    total = len(beats)
    for index, beat in enumerate(beats, start=1):
        arc.append(
            {
                "beat_id": beat["id"],
                "emotion": beat["emotional_state"],
                "intensity": _emotion_intensity(index, total),
                "purpose": _emotion_purpose(index, total, beat["title"]),
            }
        )
    return arc


def _core_promise(title: str, producer: dict[str, Any]) -> str:
    goal = _string(producer.get("production_goal"))
    if goal:
        return goal
    return f"Reveal the central meaning of {title} through a clear, source-faithful cinematic story."


def _emotional_state(text: str, index: int, total: int) -> str:
    lowered = text.lower()
    if any(word in lowered for word in ("death", "died", "grief", "weep", "widow", "famine")):
        return "grief and need"
    if any(word in lowered for word in ("fear", "afraid", "threat", "danger", "desperate")):
        return "tension"
    if any(word in lowered for word in ("miracle", "rose", "resurrection", "fulfilled", "restored")):
        return "awe and release"
    if any(word in lowered for word in ("asked", "commanded", "called", "went", "opened")):
        return "anticipation"
    if index == 1:
        return "curiosity"
    if index == total:
        return "resolution"
    return "quiet tension"


def _visual_potential(text: str) -> str:
    lowered = text.lower()
    cues = {
        "door": "threshold imagery and changing interior light",
        "water": "water texture, vessel handling, and reflective surfaces",
        "fire": "hearth light, ember texture, and warm shadows",
        "wind": "moving dust, fabric, and open-space atmosphere",
        "night": "low-light silhouettes and sparse negative space",
        "widow": "intimate household detail, hands, cloth, and restrained faces",
        "bread": "bread preparation, flour, hands, and hearth warmth",
        "oil": "oil vessel detail and quiet tactile action",
        "crowd": "distant human presence and compressed public space",
    }
    potentials = [
        (lowered.index(key), value)
        for key, value in cues.items()
        if key in lowered
    ]
    potentials.sort(key=lambda item: item[0])
    selected = [value for _, value in potentials]
    if selected:
        return "; ".join(selected[:3]) + "."
    return "Filmable source action, symbolic objects, expressive faces or hands, and atmosphere drawn only from the beat."


def _audio_potential(text: str) -> str:
    lowered = text.lower()
    cues = {
        "door": "threshold creak, interior room tone, and changing air pressure",
        "water": "vessel handling, poured water, and close reflective texture",
        "fire": "hearth crackle, ember movement, and warm room tone",
        "wind": "moving dust, cloth movement, and open-air hush",
        "night": "sparse night tone, distant ambience, and restrained silence",
        "bread": "hands on flour, bread handling, and hearth detail",
        "oil": "small vessel movement and intimate tactile sound",
        "crowd": "distant public murmur and compressed exterior space",
    }
    potentials = [
        (lowered.index(key), value)
        for key, value in cues.items()
        if key in lowered
    ]
    potentials.sort(key=lambda item: item[0])
    selected = [value for _, value in potentials]
    if selected:
        return "; ".join(selected[:3]) + "."
    return "Restrained ambience, motivated foley, silence, and emotional music color drawn only from the beat."


def _emotion_intensity(index: int, total: int) -> int:
    if total <= 1:
        return 5
    if index == 1:
        return 4
    if index == total:
        return 7
    midpoint = (total + 1) / 2
    return 6 if index < midpoint else 8


def _emotion_purpose(index: int, total: int, title: str) -> str:
    if index == 1:
        return f"Open the viewer's question and establish the stakes for {title}."
    if index == total:
        return f"Resolve the emotional movement and make the meaning of {title} linger."
    return f"Increase pressure and clarify why {title} matters before the next turn."


def _string(value: Any) -> str:
    return value.strip() if isinstance(value, str) and value.strip() else ""


def _string_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [item.strip() for item in value if isinstance(item, str) and item.strip()]
    return []
