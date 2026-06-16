from __future__ import annotations

from typing import Any

from obify.generation.models import GenerationJob


def template_adaptation_metadata(job: GenerationJob) -> dict[str, Any] | None:
    direction = job.params.get("template_direction")
    if not isinstance(direction, dict):
        return None
    visual = direction.get("visual_style_brief")
    typography = direction.get("typography_plan")
    motion = direction.get("motion_plan")
    slot_plan = direction.get("scene_slot_plan")
    template = direction.get("template")
    visual_requirements = (
        visual.get("visual_requirements")
        if isinstance(visual, dict) and isinstance(visual.get("visual_requirements"), dict)
        else {}
    )
    slots = visual.get("template_slots") if isinstance(visual, dict) else None
    slot = slots[0] if isinstance(slots, list) and slots else None
    metadata = {
        "template_id": template.get("id") if isinstance(template, dict) else None,
        "template_name": template.get("name") if isinstance(template, dict) else None,
        "render_mode": direction.get("render_mode"),
        "slot": slot,
        "template_slots": slots if isinstance(slots, list) else [],
        "script_intent": visual.get("script_intent") if isinstance(visual, dict) else None,
        "must_preserve": visual.get("must_preserve") if isinstance(visual, dict) else None,
        "avoid_rules": [
            "do not add unsupported characters, locations, props, events, or emotional beats",
            "do not generate readable text, logos, watermarks, captions, or UI unless explicitly required",
            "preserve the script intent and listed story facts over template decoration",
        ],
        "safe_areas": visual_requirements.get("safe_areas"),
        "palette": visual_requirements.get("palette"),
        "visual_style": visual_requirements.get("visual_style"),
        "negative_space": visual_requirements.get("negative_space"),
        "typography": (
            {
                "title_card_copy": typography.get("title_card_copy"),
                "caption_density": typography.get("caption_density"),
                "line_length_constraints": typography.get("line_length_constraints"),
            }
            if isinstance(typography, dict)
            else None
        ),
        "motion": (
            {
                "motion_pace": motion.get("motion_pace"),
                "generated_motion_guidance": motion.get("generated_motion_guidance"),
                "transition_feel": motion.get("transition_feel"),
            }
            if isinstance(motion, dict)
            else None
        ),
        "scene_slot_plan": slot_plan,
    }
    return _without_empty(metadata)


def _without_empty(value: dict[str, Any]) -> dict[str, Any]:
    return {
        key: item
        for key, item in value.items()
        if item is not None and item != "" and item != [] and item != {}
    }
