from obify.planning.development.agents.base import (
    RoleAgentError,
    RoleAgentProvider,
    RoleSpec,
    build_role_agent_input,
    parse_role_response,
    run_role_agent,
)
from obify.planning.development.agents.producer.run import SPEC as PRODUCER_SPEC
from obify.planning.development.agents.publisher.run import SPEC as PUBLISHER_SPEC
from obify.planning.development.agents.scene_writer.run import SPEC as SCENE_WRITER_SPEC
from obify.planning.development.agents.shorts_editor.run import SPEC as SHORTS_EDITOR_SPEC
from obify.planning.development.agents.sound_music_designer.run import SPEC as SOUND_MUSIC_DESIGNER_SPEC
from obify.planning.development.agents.story_editor.run import SPEC as STORY_EDITOR_SPEC
from obify.planning.development.agents.visual_director.run import SPEC as VISUAL_DIRECTOR_SPEC

STAGE_PROMPTS = {
    spec.role: spec
    for spec in (
        PRODUCER_SPEC,
        PUBLISHER_SPEC,
        STORY_EDITOR_SPEC,
        SCENE_WRITER_SPEC,
        VISUAL_DIRECTOR_SPEC,
        SOUND_MUSIC_DESIGNER_SPEC,
        SHORTS_EDITOR_SPEC,
    )
}

StageAgentProvider = RoleAgentProvider


def resolve_stage_prompt(stage, settings):
    return STAGE_PROMPTS[stage]


def build_stage_agent_input(stage, context, settings):
    return build_role_agent_input(resolve_stage_prompt(stage, settings), context, settings)


def run_agentic_stage(stage, context, settings, provider, fallback, stream_callback=None, allow_fallback=False):
    spec = resolve_stage_prompt(stage, settings)
    return run_role_agent(
        spec,
        context,
        settings,
        provider,
        fallback,
        stream_callback=stream_callback,
        allow_fallback=allow_fallback,
    )

__all__ = [
    "RoleAgentError",
    "RoleAgentProvider",
    "RoleSpec",
    "SHORTS_EDITOR_SPEC",
    "STAGE_PROMPTS",
    "StageAgentProvider",
    "build_role_agent_input",
    "build_stage_agent_input",
    "parse_role_response",
    "resolve_stage_prompt",
    "run_agentic_stage",
    "run_role_agent",
]
