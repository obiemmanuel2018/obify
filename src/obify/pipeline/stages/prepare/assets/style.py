"""Apply the current channel visual style to persisted visual asset requests."""

from __future__ import annotations

from dataclasses import replace

from obify.domain import AssetPlan
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.stages.prepare.visuals.prompts import build_style_lock, compile_visual_language


VISUAL_STYLE_LOCK_VERSION = 5


def with_current_visual_style_locks(
    context: PipelineContext, plan: AssetPlan
) -> tuple[AssetPlan, bool]:
    """Refresh visual-request style metadata when resuming an older episode plan.

    Visual requests are intentionally inspectable and persistent.  That must not let
    an old request bypass a later channel-style correction at the paid-generation
    boundary.
    """
    lock = build_style_lock(compile_visual_language(context.settings))
    changed = False
    requests = []
    for request in plan.requests:
        if request.metadata.get("stage") != "visual":
            requests.append(request)
            continue
        metadata = {
            **request.metadata,
            "visual_style_lock": lock,
            "visual_style_lock_version": VISUAL_STYLE_LOCK_VERSION,
        }
        if metadata == request.metadata:
            requests.append(request)
            continue
        changed = True
        requests.append(replace(request, metadata=metadata))
    if not changed:
        return plan, False
    return replace(plan, requests=tuple(requests)), True
