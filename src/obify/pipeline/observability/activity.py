from __future__ import annotations

from pathlib import Path

from obify.pipeline.contracts.context import PipelineContext
from obify.progress import progress_event


def emit_stage_activity(
    context: PipelineContext,
    *,
    stage: str,
    action: str,
    subject: str,
    progress: str | None = None,
    detail: str | None = None,
    status: str | None = None,
    prefix: str | None = None,
    metadata: dict[str, object] | None = None,
) -> None:
    """Emit a concise structured progress activity for the fixed progress UI."""

    if context.progress is None:
        return
    label = prefix or stage.replace("_", " ").title()
    message = f"{label} {action}: {subject}"
    if progress:
        message += f" ({progress})"
    if detail:
        message += f" - {detail}"
    context.progress.emit(
        progress_event(
            "stage_message",
            message,
            stage=stage,
            metadata={
                "stage": stage,
                "action": action,
                "subject": subject,
                **({"progress": progress} if progress else {}),
                **({"detail": detail} if detail else {}),
                **({"status": status} if status else {}),
                **(metadata or {}),
            },
        )
    )


def emit_file_written(context: PipelineContext, *, stage: str, kind: str, path: Path) -> None:
    if context.progress is None:
        return
    relative_path = context.project.relative_path(path)
    context.progress.emit(
        progress_event(
            "file_written",
            f"Wrote {kind}: {relative_path}",
            stage=stage,
            metadata={"kind": kind, "path": relative_path},
        )
    )
