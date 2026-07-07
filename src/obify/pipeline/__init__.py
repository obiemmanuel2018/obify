"""Composable v2 production pipeline."""

from obify.pipeline.context import PipelineContext
from obify.pipeline.orchestrator import PipelineOrchestrator, PipelineStage
from obify.pipeline.persistence import (
    PipelineRehydrationError,
    PipelineResumeSnapshot,
    PipelineStatePersistence,
    load_resume_snapshot,
    load_state_from_plans,
)
from obify.pipeline.presets import (
    ProductionModePolicy,
    ProductionPipelineOptions,
    build_production_orchestrator,
    build_production_stages,
    production_policy_for_options,
    production_stage_by_name,
    run_production_pipeline,
)
from obify.pipeline.progress import (
    CliProgressReporter,
    NullProgressReporter,
    PipelineProgressJournal,
    create_cli_progress_reporter,
)
from obify.pipeline.resume import (
    PipelineResumeDryRun,
    PipelineResumeRunResult,
    PipelineResumeStepResult,
    execute_resume_next_stage,
    execute_resume_until_stop,
    plan_resume_dry_run,
    resume_option_flags_for_stage,
)
from obify.pipeline.stage_cache import (
    stage_cache_enabled,
    stage_cache_fingerprint,
    stamp_stage_cache_metadata,
    try_reuse_cached_stage,
)
from obify.pipeline.state import PipelineState

__all__ = [
    "PipelineContext",
    "PipelineOrchestrator",
    "PipelineRehydrationError",
    "PipelineResumeDryRun",
    "PipelineResumeRunResult",
    "PipelineResumeStepResult",
    "PipelineResumeSnapshot",
    "PipelineStatePersistence",
    "PipelineStage",
    "PipelineState",
    "ProductionModePolicy",
    "ProductionPipelineOptions",
    "CliProgressReporter",
    "NullProgressReporter",
    "PipelineProgressJournal",
    "create_cli_progress_reporter",
    "build_production_orchestrator",
    "build_production_stages",
    "execute_resume_next_stage",
    "execute_resume_until_stop",
    "production_policy_for_options",
    "production_stage_by_name",
    "run_production_pipeline",
    "stage_cache_enabled",
    "stage_cache_fingerprint",
    "stamp_stage_cache_metadata",
    "load_resume_snapshot",
    "load_state_from_plans",
    "plan_resume_dry_run",
    "resume_option_flags_for_stage",
    "try_reuse_cached_stage",
]
