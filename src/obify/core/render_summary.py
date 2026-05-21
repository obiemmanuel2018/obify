from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from obify.core.hashing import file_sha256
from obify.core.run_context import utc_now_iso


def default_render_summary_path(video_dir: Path) -> Path:
    return video_dir / "cache" / "render" / "summary.json"


class RenderSummaryError(ValueError):
    pass


def load_render_summary(video_dir: Path) -> dict[str, Any]:
    path = default_render_summary_path(video_dir)
    if not path.exists():
        raise RenderSummaryError(
            "render summary is missing; run `obify build` before QA, "
            "or pass --allow-stale-render"
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RenderSummaryError(f"render summary is invalid JSON: {path}") from exc
    if not isinstance(data, dict):
        raise RenderSummaryError(f"render summary must be a JSON object: {path}")
    return data


def assert_render_summary_current(video_dir: Path) -> dict[str, Any]:
    video_dir = Path(video_dir)
    manifest_path = video_dir / "manifest.yaml"
    summary = load_render_summary(video_dir)
    if not manifest_path.exists():
        raise RenderSummaryError(f"manifest.yaml is missing: {manifest_path}")
    current_manifest_hash = file_sha256(manifest_path)
    if summary.get("manifest_hash") != current_manifest_hash:
        raise RenderSummaryError(
            "render summary is stale; current manifest.yaml hash does not match "
            "the manifest hash used for the rendered output"
        )
    provenance = _manifest_provenance(manifest_path)
    manifest_plan_hash = provenance.get("plan_hash")
    if summary.get("plan_hash") != manifest_plan_hash:
        raise RenderSummaryError(
            "render summary plan hash does not match manifest provenance"
        )
    return summary


def production_metadata_from_render_summary(summary: dict[str, Any]) -> dict[str, Any]:
    return {
        "render_run_id": summary.get("run_id"),
        "renderer": summary.get("renderer"),
        "manifest_path": summary.get("manifest_path"),
        "manifest_hash": summary.get("manifest_hash"),
        "source_plan": summary.get("source_plan"),
        "plan_hash": summary.get("plan_hash"),
        "approved_at": summary.get("approved_at"),
        "compiled_at": summary.get("compiled_at"),
        "planner_mode": summary.get("planner_mode"),
        "rendered_output_path": summary.get("output_path"),
        "rendered_at": summary.get("rendered_at"),
        "cue_alignment": summary.get("cue_alignment"),
    }


def write_render_summary(
    video_dir: Path,
    *,
    manifest_path: Path,
    output_path: Path,
    run_id: str,
    renderer: str,
    output_size_bytes: int,
    output_duration_sec: float,
    render_time_sec: float,
    cue_alignment: dict[str, Any] | None = None,
) -> Path:
    path = default_render_summary_path(video_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    provenance = _manifest_provenance(manifest_path)
    payload = {
        "version": 1,
        "run_id": run_id,
        "rendered_at": utc_now_iso(),
        "renderer": renderer,
        "manifest_path": _relative_to_video(manifest_path, video_dir),
        "manifest_hash": file_sha256(manifest_path),
        "source_plan": provenance.get("source_plan"),
        "plan_hash": provenance.get("plan_hash"),
        "approved_at": provenance.get("approved_at"),
        "compiled_at": provenance.get("compiled_at"),
        "planner_mode": provenance.get("planner_mode"),
        "output_path": _relative_to_video(output_path, video_dir),
        "output_size_bytes": output_size_bytes,
        "output_duration_sec": output_duration_sec,
        "render_time_sec": round(render_time_sec, 3),
        "cue_alignment": cue_alignment,
    }
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _manifest_provenance(manifest_path: Path) -> dict[str, Any]:
    try:
        data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    except yaml.YAMLError:
        return {}
    if not isinstance(data, dict):
        return {}
    provenance = data.get("provenance")
    return provenance if isinstance(provenance, dict) else {}


def _relative_to_video(path: Path, video_dir: Path) -> str:
    try:
        return path.resolve().relative_to(video_dir.resolve()).as_posix()
    except ValueError:
        return str(path)
