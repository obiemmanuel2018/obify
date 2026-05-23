from __future__ import annotations

import json
from typing import Any

from obify.core.settings import PlanningSettings
from obify.planning.development.models import StoryDevelopmentRequest


def build_story_development_messages(
    request: StoryDevelopmentRequest,
    settings: PlanningSettings | None = None,
) -> list[tuple[str, str]]:
    return [
        ("system", system_prompt()),
        ("human", json.dumps(development_payload(request, settings), indent=2, ensure_ascii=False)),
    ]


def system_prompt() -> str:
    return (
        "You are Obify's story development agent, acting as an executive producer, "
        "director, editor, and sound supervisor for a high-retention cinematic video. "
        "Convert a raw story into a production-ready Obify script JSON object. "
        "Return only valid JSON. Do not use markdown. Do not merely summarize, paste, "
        "or mechanically split the source. Adapt the story into emotionally shaped "
        "visual beats that protect meaning, pacing, tension, release, and audience "
        "attention. If the source is weak, disorganized, dry, or poorly written, "
        "develop it into the strongest truthful production version without inventing "
        "unsupported facts. Open with a strong hook, build curiosity and emotional stakes, "
        "vary scene energy, and land a clear payoff. Split into watchable production "
        "beats, usually 6-15 seconds per scene, with one primary visual idea per scene. "
        "Every scene must include voiceover narration and a specific visual prompt. "
        "Voiceover should feel written for screen narration: clear, concise, human, "
        "and emotionally precise. Visual prompts should be cinematic, concrete, and "
        "continuity-aware, including subject, action, environment, mood, composition, "
        "and visual style where useful. Add motion only when it improves attention, "
        "emotion, or meaning; prefer restraint over constant movement. Add music and "
        "SFX only where they improve the audience's emotional experience. Maintain "
        "character, location, era, tone, and visual continuity across scenes. First infer "
        "the best production format from the story, metadata, audience, and constraints; "
        "do not force a movie, documentary, essay, tutorial, or trailer format unless it "
        "serves the material. Use "
        "stable lowercase-kebab-case character ids. Create a top-level characters "
        "array for every recurring person, with production-ready visual traits and "
        "a reusable reference portrait prompt that matches the scene script. Also create "
        "development_brief, creative_treatment, and quality_check "
        "sections so production decisions are explicit. Avoid output paths, provider names, "
        "generated asset filenames, and provider-specific instructions."
    )


def development_payload(
    request: StoryDevelopmentRequest,
    settings: PlanningSettings | None = None,
) -> dict[str, Any]:
    planning_settings = settings or PlanningSettings()
    return {
        "task": (
            "Develop this story into an Obify-ready script JSON object with the "
            "judgment of a top-level producer/director. Preserve truth and meaning, "
            "but shape pacing, scene order, visual emphasis, music, and SFX for an "
            "excellent audience experience."
        ),
        "creative_direction": {
            "goal": "Create an emotionally clear, format-appropriate, production-ready script.md plan.",
            "do_not": [
                "Do not paste the source story into large blocks.",
                "Do not create generic visual prompts.",
                "Do not add motion, music, or SFX just to fill fields.",
                "Do not include provider names, file paths, or asset filenames.",
            ],
            "scene_guidance": [
                "Choose the production form that best serves the story, channel, audience, and constraints.",
                "Do not force cinematic drama when an explainer, essay, profile, tutorial, or other format would be stronger.",
                "Start with a hook that gives the audience a reason to keep watching.",
                "Break long narration into smaller visual beats with one main idea each.",
                "Escalate curiosity, tension, revelation, or emotion across the sequence.",
                "Keep scene duration hints mostly between 6s and 15s.",
                (
                    "Before assigning motion, music, or SFX, rank the scenes by story impact "
                    "and spend each limited budget only on the strongest scenes for that asset. "
                    "Reflect that ranking in each scene's production_priority values."
                ),
                "Use recurring character ids consistently whenever people return.",
                (
                    "For every recurring person, create a top-level character design with "
                    "description, visual_traits, and prompt. Scene visuals should reinforce "
                    "that design instead of reinventing the character."
                ),
                (
                    "Write voiceover_direction as parseable provider-neutral instruction lines, "
                    "not prose paragraphs. Prefer lines like 'tone: serious, intimate', "
                    "'emphasis: exact phrase', and 'pause after: exact narration phrase 0.8s'. "
                    "For sentence-level pauses, use 'pause after: first sentence 0.6s' or "
                    "'pause after: last sentence 0.8s'. Do not put bracket tags in voiceover."
                ),
                "End with a clean payoff, question, reveal, or emotional release.",
            ],
        },
        "production_budgets": budget_payload(planning_settings),
        "expected_schema": expected_schema(),
        "story": {
            "path": str(request.path),
            "title": request.title,
            "frontmatter": request.frontmatter,
            "target_duration": request.target_duration,
            "tone": request.tone,
            "visual_style": request.visual_style,
            "audience": request.audience,
            "constraints": list(request.constraints),
            "body": request.body,
        },
    }


def repair_agent_input(
    request: StoryDevelopmentRequest,
    *,
    payload: str,
    errors: list[str],
    settings: PlanningSettings | None = None,
) -> dict[str, Any]:
    planning_settings = settings or PlanningSettings()
    content = json.dumps(
        {
            "task": "Repair the previous Obify script development response. Return valid JSON only.",
            "errors": errors,
            "production_budgets": budget_payload(planning_settings),
            "expected_schema": expected_schema(),
            "story": {
                "title": request.title,
                "frontmatter": request.frontmatter,
                "body": request.body,
            },
            "previous_response": payload,
            "rules": [
                "Return only a JSON object.",
                "Every scene must include title, voiceover, and visual.",
                "Use unique sequential scene ids like scene-01.",
                "Keep scene duration hints between 6s and 15s unless strongly justified.",
                "Do not include markdown headings inside field values.",
                "Do not paste the story into large blocks; adapt it into cinematic production beats.",
                "Keep motion, music, and SFX intentional and emotionally useful.",
                "Set production_priority motion/music/sfx from 0 to 10 for every scene.",
                "Select the best scene ids for each limited budget before filling optional fields.",
                "Respect the production budgets exactly: max means do not exceed count; exact means use exactly count.",
                "Include top-level characters for all recurring people referenced by scene character ids.",
                "Each character prompt must be a reusable reference portrait prompt, not a scene action prompt.",
                "Include development_brief, creative_treatment, and quality_check.",
                "Do not invent unsupported facts to improve a weak source.",
            ],
        },
        indent=2,
        ensure_ascii=False,
    )
    return {
        "messages": [{"role": "user", "content": content}],
        "input": content,
    }


def agent_input(
    request: StoryDevelopmentRequest,
    settings: PlanningSettings | None = None,
) -> dict[str, Any]:
    content = json.dumps(development_payload(request, settings), indent=2, ensure_ascii=False)
    return {
        "messages": [{"role": "user", "content": content}],
        "input": content,
    }


def budget_payload(settings: PlanningSettings) -> dict[str, Any]:
    budgets = settings.development.budgets
    return {
        "motion_scenes": {
            "field": "motion",
            "mode": budgets.motion_scenes.mode,
            "count": budgets.motion_scenes.count,
            "strategy": budgets.motion_scenes.strategy,
            "selection_priority": [
                "opening hook",
                "major reveal",
                "visual transformation",
                "turning point",
                "final payoff",
            ],
            "rule": (
                "Include Motion only on the selected scenes. Omit the motion field "
                "or set it null on every other scene."
            ),
        },
        "music_tracks": {
            "field": "music",
            "mode": budgets.music_tracks.mode,
            "count": budgets.music_tracks.count,
            "strategy": budgets.music_tracks.strategy,
            "selection_priority": [
                "opening hook bed",
                "emotional turning point",
                "miracle or revelation",
                "ending payoff",
            ],
            "rule": (
                "Choose the best scene ids first, then use reusable music beds where "
                "possible. Omit the music field or set it null on every other scene."
            ),
        },
        "sfx_cues": {
            "field": "sfx",
            "mode": budgets.sfx_cues.mode,
            "count": budgets.sfx_cues.count,
            "strategy": budgets.sfx_cues.strategy,
            "selection_priority": [
                "concrete physical action",
                "place-defining ambience",
                "tension beat",
                "impact beat",
                "miracle or environmental shift",
            ],
            "rule": (
                "Choose the best scene ids first. Use SFX only for story beats where "
                "sound meaningfully improves place, tension, impact, or realism."
            ),
        },
    }


def expected_schema() -> dict[str, Any]:
    return {
        "title": "string",
        "frontmatter": {
            "title": "string",
            "target_duration": "optional string",
            "tone": "optional string",
            "visual_style": "optional string",
            "audience": "optional string",
        },
        "notes": ["review note"],
        "development_brief": {
            "story_type": "inferred source/story type, not hardcoded",
            "recommended_format": "best production format for this story and audience",
            "format_reason": "why this format serves the material",
            "central_question": "core question or tension that holds attention",
            "audience_promise": "what the viewer should receive by the end",
            "non_negotiables": ["truths, facts, constraints, or boundaries that must not change"],
            "creative_risks": ["risks such as weak source structure, possible confusion, pacing issues"],
        },
        "creative_treatment": {
            "tone": "tone chosen from source metadata or inferred from material",
            "visual_language": "format-appropriate visual approach; avoid hardcoded genres",
            "narration_strategy": "voiceover, dialogue-led, text-led, mixed, host-led, or other",
            "pacing_strategy": "how attention, escalation, pauses, and reveals are handled",
            "sound_strategy": "how music, silence, SFX, or voice treatment should serve the piece",
            "motifs": ["recurring images, ideas, objects, phrases, or contrasts when useful"],
        },
        "characters": [
            {
                "id": "stable lowercase-kebab-case id reused in scene characters",
                "name": "display name or role name",
                "description": "story role and dramatic identity in one or two precise sentences",
                "prompt": (
                    "reusable cinematic character reference portrait prompt with face, age, "
                    "culture/era, wardrobe, body language, emotional presence, and neutral "
                    "background; no provider names or filenames"
                ),
                "visual_traits": {
                    "age": "specific age range",
                    "culture_era": "historical/cultural context",
                    "wardrobe": "locked costume materials and color palette",
                    "hair_face_body": "stable physical traits",
                    "emotional_signature": "recurring emotional presence",
                    "continuity_rules": ["what must stay consistent across scenes"],
                    "avoid": ["modern styling", "fantasy costume", "generic face"],
                },
                "lock_strength": "high",
            }
        ],
        "scenes": [
            {
                "id": "scene-01",
                "title": "scene title with dramatic or editorial purpose",
                "duration": "6s to 15s duration hint unless strongly justified",
                "characters": [
                    (
                        "stable lowercase-kebab-case ids for recurring people; reuse the "
                        "same id whenever the same person returns"
                    )
                ],
                "voiceover": "screen-ready narration for this visual beat",
                "voiceover_direction": (
                    "optional provider-neutral delivery direction using parseable lines only, "
                    "for example 'tone: serious, intimate', 'emphasis: exact phrase', "
                    "'pause after: exact narration phrase 0.8s', or "
                    "'pause after: first sentence 0.6s'; do not put bracket tags like "
                    "[serious] inside voiceover"
                ),
                "visual": (
                    "specific format-appropriate visual prompt with subject, action, environment, "
                    "mood, composition, continuity, style, and character-defining evidence "
                    "when recurring people appear"
                ),
                "motion": "optional intentional image-to-video motion prompt",
                "music": "optional music prompt when it improves emotion or pacing",
                "sfx": "optional sound effect prompt when it improves place, tension, or impact",
                "production_priority": {
                    "motion": "0-10 integer; higher means this scene is a stronger candidate for motion budget",
                    "music": "0-10 integer; higher means this scene is a stronger candidate for music budget",
                    "sfx": "0-10 integer; higher means this scene is a stronger candidate for SFX budget",
                    "reason": "short explanation of why this scene should or should not receive limited production budget",
                },
                "notes": "optional production note explaining intent, continuity, or restraint",
            }
        ],
        "quality_check": {
            "source_preservation": "how the script preserves truth, meaning, facts, and constraints",
            "improvements_made": ["structure, pacing, clarity, visual, or emotional improvements"],
            "unsupported_inventions": ["facts or details invented beyond source; should usually be empty"],
            "remaining_risks": ["risks a human producer should review before generation"],
        },
    }
