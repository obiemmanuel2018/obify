from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import yaml

from obify.planning.compiler import ManifestCompileError, parse_duration_hint
from obify.planning.models import PlannedAsset, ProductionPlan, load_plan_json


APPROVAL_FILENAME = "approved.json"


@dataclass(frozen=True)
class PlanIssue:
    level: str
    message: str
    scene_id: str | None = None


@dataclass(frozen=True)
class PlanInspection:
    plan: ProductionPlan
    plan_path: Path
    plan_hash: str
    asset_counts: dict[str, int]
    providers: dict[str, int]
    models: dict[str, int]
    total_duration_sec: float | None
    issues: tuple[PlanIssue, ...]
    approved: bool

    @property
    def ok(self) -> bool:
        return not any(issue.level == "error" for issue in self.issues)


@dataclass(frozen=True)
class PlanStatus:
    video_dir: Path
    script_exists: bool
    plan_exists: bool
    approved: bool
    manifest_exists: bool
    manifest_has_provenance: bool
    manifest_plan_hash: str | None
    current_plan_hash: str | None
    ok_for_generation: bool
    issues: tuple[PlanIssue, ...]


class PlanApprovalError(ValueError):
    pass


def inspect_plan(plan_path: Path) -> PlanInspection:
    plan_path = Path(plan_path)
    plan = load_plan_json(plan_path)
    plan_hash = hash_plan_file(plan_path)
    issues: list[PlanIssue] = []
    asset_counts = {"voiceover": 0, "still": 0, "motion": 0, "music": 0, "sfx": 0}
    providers: dict[str, int] = {}
    models: dict[str, int] = {}
    total_duration = 0.0
    has_any_duration = False

    for scene in plan.scenes:
        for asset in _scene_assets(scene):
            asset_counts[asset.kind] += 1
            if asset.provider:
                providers[asset.provider] = providers.get(asset.provider, 0) + 1
            if asset.model:
                models[asset.model] = models.get(asset.model, 0) + 1
        _inspect_scene(scene, issues)
        if scene.duration:
            try:
                total_duration += parse_duration_hint(scene.duration) or 0.0
                has_any_duration = True
            except ManifestCompileError:
                issues.append(
                    PlanIssue("error", f"unsupported duration hint: {scene.duration!r}", scene.id)
                )

    return PlanInspection(
        plan=plan,
        plan_path=plan_path,
        plan_hash=plan_hash,
        asset_counts=asset_counts,
        providers=providers,
        models=models,
        total_duration_sec=round(total_duration, 2) if has_any_duration else None,
        issues=tuple(issues),
        approved=is_plan_approved(plan_path),
    )


def approve_plan(plan_path: Path, approval_path: Path | None = None) -> dict:
    plan_path = Path(plan_path)
    plan = load_plan_json(plan_path)
    approval_path = approval_path or approval_file_for_plan(plan_path)
    payload = {
        "plan_hash": hash_plan_file(plan_path),
        "approved_at": datetime.now(timezone.utc).isoformat(),
        "title": plan.title,
        "slug": plan.slug,
        "scene_count": len(plan.scenes),
        "planner_mode": plan.metadata.get("planner_mode"),
    }
    approval_path.parent.mkdir(parents=True, exist_ok=True)
    approval_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return payload


def approval_payload_for_plan(plan_path: Path, approval_path: Path | None = None) -> dict:
    plan_path = Path(plan_path)
    approval_path = approval_path or approval_file_for_plan(plan_path)
    if not approval_path.exists():
        raise PlanApprovalError(
            "plan is not approved; run `obify plan inspect` then `obify plan approve`, "
            "or pass --allow-unapproved"
        )
    try:
        payload = json.loads(approval_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise PlanApprovalError(f"approval marker is invalid JSON: {approval_path}") from exc
    current_hash = hash_plan_file(plan_path)
    if payload.get("plan_hash") != current_hash:
        raise PlanApprovalError(
            "plan approval is stale; run `obify plan inspect` then `obify plan approve` again"
        )
    return payload


def assert_plan_approved(plan_path: Path, approval_path: Path | None = None) -> None:
    approval_payload_for_plan(plan_path, approval_path=approval_path)


def provenance_for_approved_plan(
    plan_path: Path,
    *,
    source_plan: str,
    approval_path: Path | None = None,
) -> dict:
    payload = approval_payload_for_plan(plan_path, approval_path=approval_path)
    return {
        "source_plan": source_plan,
        "plan_hash": payload["plan_hash"],
        "approved_at": payload["approved_at"],
        "compiled_at": datetime.now(timezone.utc).isoformat(),
        "planner_mode": payload.get("planner_mode"),
    }


def inspect_plan_status(video_dir: Path) -> PlanStatus:
    video_dir = Path(video_dir)
    script_path = video_dir / "script.md"
    plan_path = video_dir / "cache" / "planning" / "plan.json"
    manifest_path = video_dir / "manifest.yaml"
    issues: list[PlanIssue] = []
    current_plan_hash = hash_plan_file(plan_path) if plan_path.exists() else None
    approved = plan_path.exists() and is_plan_approved(plan_path)
    manifest_hash: str | None = None
    manifest_has_provenance = False

    if not script_path.exists():
        issues.append(PlanIssue("warning", "script.md is missing"))
    if not plan_path.exists():
        issues.append(PlanIssue("error", "cache/planning/plan.json is missing"))
    elif not approved:
        issues.append(PlanIssue("error", "plan is not approved or approval is stale"))

    if not manifest_path.exists():
        issues.append(PlanIssue("error", "manifest.yaml is missing"))
    else:
        manifest_data = _load_manifest_yaml(manifest_path)
        provenance = manifest_data.get("provenance") if isinstance(manifest_data, dict) else None
        if isinstance(provenance, dict):
            manifest_has_provenance = True
            manifest_hash = provenance.get("plan_hash")
            if manifest_hash != current_plan_hash:
                issues.append(PlanIssue("error", "manifest was compiled from a stale plan"))
        else:
            issues.append(PlanIssue("error", "manifest.yaml has no planning provenance"))

    return PlanStatus(
        video_dir=video_dir,
        script_exists=script_path.exists(),
        plan_exists=plan_path.exists(),
        approved=approved,
        manifest_exists=manifest_path.exists(),
        manifest_has_provenance=manifest_has_provenance,
        manifest_plan_hash=manifest_hash,
        current_plan_hash=current_plan_hash,
        ok_for_generation=not any(issue.level == "error" for issue in issues),
        issues=tuple(issues),
    )


def assert_manifest_from_approved_plan(video_dir: Path) -> None:
    status = inspect_plan_status(video_dir)
    if status.ok_for_generation:
        return
    messages = "; ".join(issue.message for issue in status.issues if issue.level == "error")
    raise PlanApprovalError(
        f"manifest is not ready for generation/rendering: {messages}. "
        "Run `obify plan status`, then approve and compile the current plan, "
        "or pass --allow-unapproved-plan."
    )


def is_plan_approved(plan_path: Path, approval_path: Path | None = None) -> bool:
    plan_path = Path(plan_path)
    approval_path = approval_path or approval_file_for_plan(plan_path)
    if not approval_path.exists():
        return False
    try:
        payload = json.loads(approval_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return False
    return payload.get("plan_hash") == hash_plan_file(plan_path)


def approval_file_for_plan(plan_path: Path) -> Path:
    return Path(plan_path).parent / APPROVAL_FILENAME


def hash_plan_file(plan_path: Path) -> str:
    data = Path(plan_path).read_bytes()
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _load_manifest_yaml(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError:
        return {}
    return data if isinstance(data, dict) else {}


def _inspect_scene(scene, issues: list[PlanIssue]) -> None:
    if not scene.voiceover.text:
        issues.append(PlanIssue("error", "voiceover text is missing", scene.id))
    if scene.still is None and scene.motion is None:
        issues.append(PlanIssue("error", "scene has no visual direction", scene.id))
    if scene.motion and scene.still is None:
        issues.append(PlanIssue("error", "motion requires a still/source asset", scene.id))
    for asset in _scene_assets(scene):
        if asset.kind == "voiceover":
            continue
        if asset.kind in {"still", "motion", "music", "sfx"} and not asset.prompt:
            issues.append(PlanIssue("error", f"{asset.kind} prompt is missing", scene.id))


def _scene_assets(scene) -> tuple[PlannedAsset, ...]:
    assets = [scene.voiceover]
    for asset in (scene.still, scene.motion, scene.music, scene.sfx):
        if asset is not None:
            assets.append(asset)
    return tuple(assets)
