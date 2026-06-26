from __future__ import annotations

from dataclasses import dataclass

from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState
from obify.quality.template_readiness import build_template_readiness_report


class TemplateReadinessError(ValueError):
    """Raised when template readiness is enforced and not ready."""

    def __init__(self, report: dict):
        readiness = report.get("readiness", {}) if isinstance(report.get("readiness"), dict) else {}
        status = str(readiness.get("status") or "unknown")
        actions = tuple(str(action) for action in readiness.get("actions") or ())
        detail = f"template readiness gate failed: {status}"
        if actions:
            detail = f"{detail}; required action: {'; '.join(actions)}"
        super().__init__(detail)
        self.report = report
        self.status = status
        self.actions = actions


@dataclass(frozen=True)
class TemplateReadinessStage:
    """Persist and optionally enforce the reusable template readiness contract."""

    enforce: bool = False
    name: str = "template_readiness"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        report = build_template_readiness_report(state)
        path = context.cache.plan_artifact("template-readiness")
        context.manifests.write_json(path, report)
        readiness = report.get("readiness", {}) if isinstance(report.get("readiness"), dict) else {}
        if self.enforce and readiness.get("status") != "ready":
            raise TemplateReadinessError(report)
        return state.with_artifact(
            "template_readiness",
            {
                "path": context.project.relative_path(path),
                "status": str(readiness.get("status") or "unknown"),
                "action_count": int(readiness.get("action_count") or 0),
            },
        )
