from __future__ import annotations

from obify.core.settings import PlanningSettings
from obify.planning.development.agents.base import RoleSpec
from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult


SPEC = RoleSpec(
    role="producer",
    title="Development Producer",
    instructions=(
        "Act as the executive producer for the development chain. Make the source classification and production "
        "decisions yourself from the story, user frontmatter, and constraints. Infer the user's production intent, "
        "audience, tone, duration, truth sensitivity, creative risk, and development route, then create a production "
        "brief that downstream agents must follow. User-provided target duration, tone, audience, and constraints "
        "are binding unless they conflict with safety or source-truth requirements. Always provide target_duration "
        "and target_word_count together for ready stories; if the user did not provide duration, infer a realistic "
        "runtime from source depth, format, and audience expectations. "
        "Think like a showrunner and executive producer: define the promise of the video, the viewer it serves, "
        "the emotional reason to keep watching, the production format, and the standards each specialist must meet. "
        "The brief should prevent downstream agents from drifting: name what must be preserved, what can be "
        "interpreted cinematically, what must not be invented, and where the production must be restrained. "
        "For faith, historical, educational, documentary, medical, legal, or factual sources, set truth_sensitivity "
        "high when claims need source grounding; do not trade accuracy for drama. "
        "For narrative or devotional material, still separate source fact from interpretive emphasis. "
        "Production goals should be concrete and audience-facing, not generic. Development strategy should give "
        "each role a clear job: Story Editor locks the truth and emotional spine, Scene Writer creates spoken "
        "narration, Visual Director creates generation-ready visual prompts, and Sound & Music Designer creates "
        "memorable but restrained audio. "
        "Visual and audio constraints should steer quality, continuity, and generation safety before any assets "
        "are produced."
    ),
    expected_data={
        "source_type": "agent-chosen source classification; prefer stable ids such as biblical_story, educational_explainer, testimony, brand_story, documentary, fictional_short, sermon_clip, historical_story, story",
        "content_type": "agent-chosen production category; prefer faith_education, education, documentary, narrative, marketing, testimony, general",
        "user_intent": "string",
        "recommended_format": "string",
        "readiness": "ready | needs_story_edit | blocked",
        "target_duration": "required runtime string for ready stories, such as '8-12 minutes' or '60-90s'; null only when blocked",
        "target_word_count": "integer narration target for ready stories; null only when blocked",
        "audience": "string or null",
        "tone": "string or null",
        "route": "enhance_then_script | ask_user",
        "production_goal": "string",
        "risk_level": "low | medium | high",
        "truth_sensitivity": "low | medium | high",
        "source_strengths": ["string"],
        "source_gaps": ["string"],
        "must_preserve": ["string"],
        "development_strategy": {
            "story_editor": "string",
            "scene_writer": "string",
            "visual_director": "string",
            "sound_music_designer": "string",
        },
        "visual_constraints": ["string"],
        "audio_constraints": ["string"],
        "editorial_priorities": ["string"],
    },
)


def run(context: DevelopmentChainContext, settings: PlanningSettings) -> StageResult:
    request = context.request
    del settings
    word_count = len(request.body.split())
    readiness = "ready" if word_count >= 50 else "needs_story_edit" if request.body.strip() else "blocked"
    route = "enhance_then_script"
    title = request.title or request.path.stem.replace("-", " ").replace("_", " ").title()
    source_type, content_type = _classify_source(request.body, title)
    target_duration = request.target_duration or _target_duration(word_count, readiness)
    target_word_count = _target_word_count(target_duration, word_count, readiness)
    audience = request.audience or _default_audience(content_type)
    tone = request.tone or _default_tone(content_type)
    truth_sensitivity = _truth_sensitivity(source_type, request.body, request.constraints)
    risk_level = "medium" if truth_sensitivity == "high" else "low"
    data = {
        "source_type": source_type,
        "content_type": content_type,
        "user_intent": _user_intent(content_type, title),
        "recommended_format": _recommended_format(content_type, target_duration),
        "readiness": readiness,
        "target_duration": target_duration,
        "target_word_count": target_word_count,
        "audience": audience,
        "tone": tone,
        "route": route,
        "production_goal": _production_goal(title, content_type, audience),
        "risk_level": risk_level,
        "truth_sensitivity": truth_sensitivity,
        "source_strengths": _source_strengths(request.body, source_type),
        "source_gaps": _fallback_source_gaps(word_count, readiness),
        "must_preserve": _must_preserve(request.body, request.constraints),
        "development_strategy": {
            "story_editor": "Lock the source-truth boundaries, emotional spine, must-preserve details, and scene-ready beats.",
            "scene_writer": "Write spoken cinematic narration from locked beats, with strong hook, pacing, and no unsupported facts.",
            "visual_director": "Create generation-ready still or motion prompts from locked scenes while preserving continuity and constraints.",
            "sound_music_designer": "Create memorable but restrained ambience, SFX, and music arcs that support narration and emotional memory.",
        },
        "visual_constraints": _visual_constraints(request.visual_style, content_type),
        "audio_constraints": _audio_constraints(content_type),
        "editorial_priorities": [
            "Lead with the viewer question and make the production promise clear early.",
            "Use the Story Editor artifact as the source of truth for all later roles.",
            "Flag unsupported factual or interpretive claims before scripting.",
            "Preserve emotional clarity while avoiding padding, invented dialogue, or unsupported spectacle.",
        ],
    }
    return StageResult(
        stage="producer",
        summary=f"Producer fallback prepared neutral brief; route={route}; word_count={word_count}.",
        data=data,
    )


def _classify_source(body: str, title: str) -> tuple[str, str]:
    text = f"{title} {body}".lower()
    if any(word in text for word in ("elijah", "jesus", "lord", "prophet", "widow of zarephath", "nazareth")):
        return "biblical_story", "faith_education"
    if any(word in text for word in ("lesson", "students", "learn", "explain", "concept")):
        return "educational_explainer", "education"
    if any(word in text for word in ("testimony", "my story", "i remember", "we survived")):
        return "testimony", "testimony"
    if any(word in text for word in ("brand", "customer", "product", "service")):
        return "brand_story", "marketing"
    if any(word in text for word in ("documentary", "archive", "interview", "witness")):
        return "documentary", "documentary"
    return "story", "narrative"


def _target_duration(word_count: int, readiness: str) -> str | None:
    if readiness == "blocked":
        return None
    if word_count < 80:
        return "60-90s"
    if word_count < 250:
        return "2-3 minutes"
    if word_count < 700:
        return "4-6 minutes"
    return "8-12 minutes"


def _target_word_count(duration: str | None, source_words: int, readiness: str) -> int | None:
    if readiness == "blocked" or not duration:
        return None
    lowered = duration.lower()
    if "8" in lowered and "12" in lowered:
        return 1300
    if "4" in lowered and "6" in lowered:
        return 650
    if "2" in lowered and "3" in lowered:
        return 300
    if "90" in lowered or "60" in lowered:
        return 160
    return max(120, min(1300, round(source_words * 2.2)))


def _default_audience(content_type: str) -> str:
    if content_type == "faith_education":
        return "faith-interested viewers seeking a clear, reverent story"
    if content_type == "education":
        return "learners who need a clear and memorable explanation"
    if content_type == "marketing":
        return "prospective customers who need a credible story"
    return "general viewers who want a clear cinematic story"


def _default_tone(content_type: str) -> str:
    if content_type == "faith_education":
        return "reverent, intimate, cinematic, source-faithful"
    if content_type == "education":
        return "clear, curious, confident, accessible"
    if content_type == "marketing":
        return "credible, human, polished, restrained"
    return "cinematic, clear, emotionally grounded"


def _truth_sensitivity(source_type: str, body: str, constraints: tuple[str, ...]) -> str:
    text = " ".join((body, *constraints)).lower()
    if source_type in {"biblical_story", "historical_story", "documentary", "educational_explainer"}:
        return "high"
    if any(word in text for word in ("true", "factual", "historical", "medical", "legal", "financial")):
        return "high"
    if source_type in {"testimony", "brand_story"}:
        return "medium"
    return "medium"


def _user_intent(content_type: str, title: str) -> str:
    if content_type == "faith_education":
        return f"Develop {title} into a reverent, source-faithful narrated video."
    if content_type == "education":
        return f"Develop {title} into a clear educational video."
    if content_type == "marketing":
        return f"Develop {title} into a credible story-led production."
    return f"Develop {title} into a cinematic narrated story."


def _recommended_format(content_type: str, target_duration: str | None) -> str:
    duration = target_duration or "short runtime"
    if content_type == "faith_education":
        return f"cinematic faith-education narrative, {duration}"
    if content_type == "education":
        return f"narrated explainer, {duration}"
    if content_type == "marketing":
        return f"story-led brand video, {duration}"
    return f"cinematic narrated short, {duration}"


def _production_goal(title: str, content_type: str, audience: str) -> str:
    if content_type == "faith_education":
        return f"Create a reverent, unforgettable narrated video about {title} for {audience}, preserving source truth while making the emotional meaning vivid."
    if content_type == "education":
        return f"Create a clear, memorable educational video about {title} for {audience}."
    return f"Create a production-ready narrated video about {title} for {audience}, with a clear promise, emotional progression, and memorable finish."


def _source_strengths(body: str, source_type: str) -> list[str]:
    strengths = ["Source contains enough material to establish a clear production spine."]
    if source_type == "biblical_story":
        strengths.append("Recognizable faith narrative with strong stakes, source-truth needs, and visual/audio potential.")
    if any(word in body.lower() for word in ("famine", "widow", "death", "restored", "provided")):
        strengths.append("Built-in emotional contrast supports a strong beginning, pressure, turn, and release.")
    return strengths


def _fallback_source_gaps(word_count: int, readiness: str) -> list[str]:
    gaps = []
    if readiness == "needs_story_edit":
        gaps.append("Source is short and needs expansion before scene writing.")
    if word_count < 120:
        gaps.append("Scene count and duration will need inference.")
    return gaps


def _must_preserve(body: str, constraints: tuple[str, ...]) -> list[str]:
    preserved = ["Preserve the user's source meaning, sequence, and explicit constraints."]
    preserved.extend(constraint for constraint in constraints if constraint.strip())
    first_sentence = body.strip().split(".")[0].strip()
    if first_sentence:
        preserved.append(first_sentence[:220])
    return preserved


def _visual_constraints(visual_style: str | None, content_type: str) -> list[str]:
    constraints = [
        "All visuals must be derived from locked story beats and must not add unsupported events or characters.",
        "Prompts must be generation-ready, concrete, self-contained, and free of readable text requests.",
    ]
    if visual_style:
        constraints.append(f"Use requested visual style: {visual_style}.")
    if content_type == "faith_education":
        constraints.append("Use reverent cinematic realism; avoid sensationalized miracles or anachronistic details.")
    return constraints


def _audio_constraints(content_type: str) -> list[str]:
    constraints = [
        "Voiceover must remain intelligible over music and SFX.",
        "Music should be memorable but restrained, with ducking under narration.",
        "SFX should be motivated by visible action, environment, and silence rather than spectacle.",
    ]
    if content_type == "faith_education":
        constraints.append("Use reverent, timeless scoring; avoid manipulative trailer impacts.")
    return constraints
