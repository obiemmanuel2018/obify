"""Deterministic character-reference binding proof."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from obify.pipeline.state import PipelineState
from obify.quality.binding_continuity_proof import build_binding_continuity_proof


def build_continuity_proof_report(
    state: PipelineState, *, project_root: Path | None = None
) -> dict[str, Any]:
    """Build the active binding-only continuity delivery proof."""

    return build_binding_continuity_proof(state, project_root=project_root)