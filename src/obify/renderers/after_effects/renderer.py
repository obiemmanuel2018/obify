from __future__ import annotations

import json

from obify.app.settings import Settings
from obify.renderers.after_effects.nexrender import NexrenderRunner, execute_nexrender_job
from obify.renderers.v2 import RenderJobRequest, RenderJobResult


class AfterEffectsV2Renderer:
    """After Effects renderer powered by Nexrender job handoff/execution."""

    renderer = "after_effects"

    def __init__(
        self,
        *,
        executable: bool = False,
        settings: Settings | None = None,
        nexrender_runner: NexrenderRunner | None = None,
        require_template_trust: bool = False,
    ) -> None:
        self.executable = executable
        self.settings = settings
        self.nexrender_runner = nexrender_runner
        self.require_template_trust = require_template_trust

    def render_job(self, request: RenderJobRequest) -> RenderJobResult:
        if self.executable:
            return execute_nexrender_job(
                request,
                settings=self.settings,
                runner=self.nexrender_runner,
                require_template_trust=self.require_template_trust,
            )
        output_path = request.output_path
        handoff_path = output_path.with_suffix(output_path.suffix + ".handoff.json")
        handoff_path.parent.mkdir(parents=True, exist_ok=True)
        handoff = {
            "renderer": self.renderer,
            "engine": "nexrender",
            "job_id": request.job.job_id,
            "scene_id": request.job.scene_id,
            "output_path": str(output_path),
            "duration_sec": request.job.duration_sec,
            "template_assignment_id": request.job.template_assignment_id,
            "template_id": request.job.metadata.get("template_id"),
            "template_renderer": request.job.metadata.get("template_renderer"),
            "template_scope": request.job.metadata.get("template_scope"),
            "template_slots": request.job.metadata.get("template_slots", ()),
            "template_routing_explanation": request.job.metadata.get(
                "template_routing_explanation"
            )
            or {},
            "input_asset_ids": request.job.input_asset_ids,
            "status": "unavailable",
            "execution_supported": False,
            "failure_code": "nexrender_execution_not_enabled",
            "failure_message": "Nexrender execution is not enabled; this handoff can be used by a Nexrender runner.",
        }
        handoff_path.write_text(json.dumps(handoff, indent=2, sort_keys=True, ensure_ascii=False), encoding="utf-8")
        return RenderJobResult(
            job_id=request.job.job_id,
            output_path=handoff_path,
            success=False,
            renderer=self.renderer,
            message="nexrender execution is not enabled; handoff manifest was written",
        )
