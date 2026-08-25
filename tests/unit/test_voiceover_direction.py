from obify.pipeline.stages.prepare.voiceover.direction import VoiceoverDirectionStage


def test_voiceover_direction_stage_exposes_agent_chunk_planner() -> None:
    """Keep the optional Voice Director path attached to the stage instance."""
    stage = VoiceoverDirectionStage()

    assert callable(stage._agent_chunk_plan)
