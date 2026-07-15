from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class StageProgressCopy:
    title: str
    purpose: str
    group: str
    idle_work: str


COMMAND_VERBS: dict[str, str] = {
    "plan": "Planning",
    "prepare": "Preparing",
    "render": "Rendering",
    "review": "Reviewing",
    "produce": "Producing",
}


def command_progress_verb(command: str | None) -> str:
    return COMMAND_VERBS.get(command or "", "Running")


def stage_progress_copy(stage_name: str) -> StageProgressCopy:
    return STAGE_PROGRESS_COPY.get(
        stage_name,
        StageProgressCopy(
            title=_titleize(stage_name),
            purpose="running production stage",
            group="Pipeline",
            idle_work="waiting for stage work",
        ),
    )


def _titleize(value: str) -> str:
    return " ".join(part.capitalize() for part in value.replace("_", " ").split())


STAGE_PROGRESS_COPY: dict[str, StageProgressCopy] = {
    "research": StageProgressCopy(
        "Research Setup",
        "checking supplied research and source policy",
        "Planning",
        "checking input, research policy, and supplied dossier",
    ),
    "channel_strategy": StageProgressCopy(
        "Channel Strategy",
        "loading durable channel direction and selected opportunity",
        "Planning",
        "loading channel memory and episode strategy",
    ),
    "planning_bundle": StageProgressCopy(
        "Plan Director",
        "bundling producer, retention, and story structure",
        "Planning",
        "bundling producer, retention, and story structure",
    ),
    "production_brief": StageProgressCopy(
        "Producer",
        "shaping the video promise, angle, and production constraints",
        "Planning",
        "shaping promise, angle, constraints, and target duration",
    ),
    "brief_research": StageProgressCopy(
        "Deep Research",
        "collecting or normalizing source-grounded research",
        "Planning",
        "collecting or normalizing source-grounded research",
    ),
    "retention": StageProgressCopy(
        "Retention Director",
        "building hooks, tension, reveal ladder, and payoff",
        "Planning",
        "building hook, tension, reveal ladder, and payoff",
    ),
    "editorial": StageProgressCopy(
        "Story Editor",
        "turning the idea into a structured episode progression",
        "Planning",
        "turning idea into episode beats",
    ),
    "script": StageProgressCopy(
        "Scene Writer",
        "writing narration, visual anchors, and source notes",
        "Planning",
        "writing narration, visual anchors, and source notes",
    ),
    "script_quality": StageProgressCopy(
        "Script Review",
        "checking pacing, duration, hook strength, and clarity",
        "Planning",
        "checking pacing, duration, hook, and clarity",
    ),
    "scene": StageProgressCopy(
        "Scene Planner",
        "converting the script into scenes and visual beats",
        "Planning",
        "converting script into timed scene plan",
    ),
    "source_grounding_repair": StageProgressCopy(
        "Source Grounding",
        "repairing or softening unsupported factual claims",
        "Planning",
        "repairing unsupported factual claims",
    ),
    "evidence_binder": StageProgressCopy(
        "Evidence Binder",
        "matching claims and sources to scenes",
        "Planning",
        "matching claims and sources to scenes",
    ),
    "plan_quality": StageProgressCopy(
        "Plan Quality",
        "checking readiness before media preparation",
        "Planning",
        "checking readiness before media preparation",
    ),
    "upload_package": StageProgressCopy(
        "Upload Package",
        "writing upload copy and thumbnail concepts",
        "Planning",
        "writing title, description, tags, chapters, and thumbnail concepts",
    ),
    "voiceover_direction": StageProgressCopy(
        "Voice Director",
        "preparing performed narration chunks",
        "Preparation",
        "preparing performed narration chunks",
    ),
    "voiceover": StageProgressCopy(
        "Voiceover",
        "generating narration and provider timing metadata",
        "Preparation",
        "generating narration and provider timing metadata",
    ),
    "timing": StageProgressCopy(
        "Timing",
        "aligning narration timing to scenes and cues",
        "Preparation",
        "aligning narration timing to scenes and cues",
    ),
    "clip_planning": StageProgressCopy(
        "Clip Planner",
        "splitting scenes into visual clips",
        "Preparation",
        "splitting scenes into visual clips",
    ),
    "visual": StageProgressCopy(
        "Visual Director",
        "designing image and video prompts for each clip",
        "Preparation",
        "directing visual scene batches and clip prompts",
    ),
    "character_planning": StageProgressCopy(
        "Character Planning",
        "extracting character continuity needs",
        "Preparation",
        "extracting character continuity needs",
    ),
    "character_reference": StageProgressCopy(
        "Character References",
        "creating or reusing character reference sets",
        "Preparation",
        "creating or reusing character reference sets",
    ),
    "continuity": StageProgressCopy(
        "Continuity",
        "binding references to visual requests",
        "Preparation",
        "binding character references to visual requests",
    ),
    "sound": StageProgressCopy(
        "Sound Director",
        "planning music, ambience, and sound effects",
        "Preparation",
        "planning music, ambience, and SFX cues",
    ),
    "asset_decisions": StageProgressCopy(
        "Asset Decisions",
        "choosing reuse, import, generation, or blocked requests",
        "Preparation",
        "deciding whether each asset should be reused, imported, cached, generated, or blocked",
    ),
    "assets": StageProgressCopy(
        "Asset Generation",
        "producing or loading media assets",
        "Preparation",
        "producing or loading media assets",
    ),
    "visual_quality": StageProgressCopy(
        "Visual Review",
        "reviewing generated visuals against the brief",
        "Preparation",
        "reviewing generated visuals against prompt and continuity",
    ),
    "visual_repair": StageProgressCopy(
        "Visual Repair",
        "repairing visuals that miss the creative brief",
        "Preparation",
        "repairing visuals that miss the creative brief",
    ),
    "motion": StageProgressCopy(
        "Motion Director",
        "planning motion style for visual clips",
        "Rendering",
        "planning motion style for each visual clip",
    ),
    "depth_maps": StageProgressCopy(
        "Depth Maps",
        "preparing depth maps for local cinematic motion",
        "Rendering",
        "preparing depth maps for local cinematic motion",
    ),
    "motion_render": StageProgressCopy(
        "Motion Render",
        "rendering image clips into timed motion clips",
        "Rendering",
        "rendering image clips into timed motion clips",
    ),
    "motion_quality": StageProgressCopy(
        "Motion Quality",
        "checking motion clips before scene assembly",
        "Rendering",
        "checking motion clips for duration, freeze, and blur issues",
    ),
    "render": StageProgressCopy(
        "Render Jobs",
        "rendering scene segments",
        "Rendering",
        "rendering scene segments",
    ),
    "assembly": StageProgressCopy(
        "Assembly",
        "combining rendered segments into one video",
        "Rendering",
        "joining rendered segments into the final video",
    ),
    "audio_mix": StageProgressCopy(
        "Audio Mix",
        "balancing voiceover, music, ambience, and SFX",
        "Rendering",
        "balancing voiceover, music, ambience, and SFX",
    ),
    "subtitles": StageProgressCopy(
        "Subtitles",
        "writing caption sidecars from voice timing",
        "Rendering",
        "writing final SRT and ASS captions from timing",
    ),
    "review": StageProgressCopy(
        "Final Review",
        "checking publish readiness and final quality",
        "Review",
        "checking publish readiness and unresolved issues",
    ),
}
