from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, cast

import yaml
from pydantic import BaseModel

from obify.core.manifest.agent import (
    ManifestAgentError,
    TokenUsage,
    call_typed_tool_agent,
    has_provider_api_key,
)
from obify.core.manifest.compiler import ManifestCompileError, compile_manifest
from obify.core.manifest.context import (
    ManifestContext,
    ManifestPromptPaths,
    build_manifest_context,
)
from obify.core.manifest.model import ManifestModel
from obify.core.manifest.prompts import (
    build_episode_analysis_system_prompt,
    build_episode_analysis_user_message,
    build_music_plan_system_prompt,
    build_music_plan_user_message,
    build_shot_plan_system_prompt,
    build_shot_plan_user_message,
)
from obify.core.manifest.repair import classify_audit_issues, classify_compile_error
from obify.core.manifest.schemas import EpisodeAnalysis, MusicPlan, ShotPlan
from obify.core.manifest.audit import ManifestAuditReport, audit_manifest
from obify.core.settings import Settings


StatusCallback = Callable[[str], None]


@dataclass(frozen=True)
class ManifestBuildResult:
    output_path: Path
    notes: list[str]


@dataclass(frozen=True)
class AssetCoverageReport:
    required_count: int
    used_count: int
    omitted_assets: list[str]

    @property
    def has_omissions(self) -> bool:
        return bool(self.omitted_assets)


@dataclass(frozen=True)
class ManifestReadinessReport:
    video_dir: Path
    voiceover_files: int
    voiceover_transcripts: int
    still_assets: int
    motion_assets: int
    music_assets: int
    brand_assets: int
    voiceover_prompt_found: bool
    music_prompt_found: bool
    channel_briefing_found: bool
    first_stage_tokens_est: int
    issues: list[str]

    @property
    def ready(self) -> bool:
        return not self.issues


class ManifestBuilderError(RuntimeError):
    pass


def generate_manifest(
    video_dir: Path,
    settings: Settings,
    *,
    output_name: str = "manifest.yaml",
    prompt_paths: ManifestPromptPaths | None = None,
    status_cb: StatusCallback | None = None,
) -> ManifestBuildResult:
    video_dir = Path(video_dir)
    _require_agent_key(settings)

    def emit(label: str) -> None:
        if status_cb is not None:
            status_cb(label)

    _ensure_transcripts(video_dir, status_cb=status_cb)
    emit("building manifest context")
    context = build_manifest_context(video_dir, prompt_paths=prompt_paths)
    episode_settings = _settings_for_manifest_stage(settings, "episode_analysis")
    shot_settings = _settings_for_manifest_stage(settings, "shot_plan")
    music_settings = _settings_for_manifest_stage(settings, "music_plan")

    emit("planning episode")
    try:
        analysis = _call_stage_with_optional_usage(
            generate_episode_analysis,
            context,
            episode_settings,
            status_cb=status_cb,
            usage_cb=lambda usage: _write_manifest_usage(video_dir, "episode_analysis", usage),
        )
    except ManifestAgentError as exc:
        raise _stage_error("episode_analysis_failed", exc) from exc
    analysis = canonicalize_episode_analysis_voiceovers(context, analysis)
    _write_stage_artifact(video_dir, "episode-analysis.json", analysis)
    _write_manifest_metadata(video_dir, {"episode_analysis": episode_settings.agent.model})

    emit("planning shots")
    try:
        shot_plan = _call_stage_with_optional_usage(
            generate_shot_plan,
            context,
            analysis,
            shot_settings,
            status_cb=status_cb,
            usage_cb=lambda usage: _write_manifest_usage(video_dir, "shot_plan", usage),
        )
        coverage_report = validate_shot_plan_asset_coverage(
            context,
            shot_plan,
            settings=settings,
        )
    except ManifestAgentError as exc:
        raise _stage_error("shot_plan_failed", exc) from exc
    _write_stage_artifact(video_dir, "shot-plan.json", shot_plan)
    _write_manifest_metadata(video_dir, {"shot_plan": shot_settings.agent.model})

    emit("planning music")
    try:
        music_plan = _call_stage_with_optional_usage(
            generate_music_plan,
            context,
            analysis,
            music_settings,
            status_cb=status_cb,
            usage_cb=lambda usage: _write_manifest_usage(video_dir, "music_plan", usage),
        )
    except ManifestAgentError as exc:
        raise _stage_error("music_plan_failed", exc) from exc
    _write_stage_artifact(video_dir, "music-plan.json", music_plan)
    _write_manifest_metadata(video_dir, {"music_plan": music_settings.agent.model})

    emit("compiling manifest")
    try:
        manifest = compile_manifest(context, analysis, shot_plan, music_plan)
    except ManifestCompileError as exc:
        repair = classify_compile_error(str(exc))
        raise _stage_error("compile_failed", exc, repair=repair.format()) from exc

    emit("auditing manifest")
    return _write_and_audit_manifest(
        video_dir=video_dir,
        output_name=output_name,
        manifest=manifest,
        model_label=_model_label_from_metadata(video_dir, output_name=output_name),
        prompt_hash=_stage_prompt_hash(context, analysis, shot_plan, music_plan),
        coverage_report=coverage_report,
    )


def recompile_manifest_from_cache(
    video_dir: Path,
    *,
    output_name: str = "manifest.yaml",
    status_cb: StatusCallback | None = None,
) -> ManifestBuildResult:
    video_dir = Path(video_dir)

    def emit(label: str) -> None:
        if status_cb is not None:
            status_cb(label)

    emit("building manifest context")
    context = build_manifest_context(video_dir)
    emit("loading cached manifest plans")
    try:
        analysis = _load_stage_artifact(video_dir, "episode-analysis.json", EpisodeAnalysis)
        shot_plan = _load_stage_artifact(video_dir, "shot-plan.json", ShotPlan)
        music_plan = _load_stage_artifact(video_dir, "music-plan.json", MusicPlan)
    except ManifestBuilderError:
        raise
    coverage_report = validate_shot_plan_asset_coverage(
        context,
        cast(ShotPlan, shot_plan),
        settings=Settings(),
    )

    emit("compiling manifest")
    try:
        manifest = compile_manifest(context, analysis, shot_plan, music_plan)
    except ManifestCompileError as exc:
        repair = classify_compile_error(str(exc))
        raise _stage_error("compile_failed", exc, repair=repair.format()) from exc

    emit("auditing manifest")
    return _write_and_audit_manifest(
        video_dir=video_dir,
        output_name=output_name,
        manifest=manifest,
        model_label=_model_label_from_metadata(video_dir, output_name=output_name),
        prompt_hash=_stage_prompt_hash(context, analysis, shot_plan, music_plan),
        coverage_report=coverage_report,
    )


def repair_shot_plan_from_cache(
    video_dir: Path,
    settings: Settings,
    *,
    output_name: str = "manifest.yaml",
    prompt_paths: ManifestPromptPaths | None = None,
    status_cb: StatusCallback | None = None,
) -> ManifestBuildResult:
    video_dir = Path(video_dir)
    _require_agent_key(settings)

    def emit(label: str) -> None:
        if status_cb is not None:
            status_cb(label)

    emit("building manifest context")
    context = build_manifest_context(video_dir, prompt_paths=prompt_paths)
    shot_settings = _settings_for_manifest_stage(settings, "shot_plan")
    emit("loading cached episode analysis and music plan")
    analysis = cast(
        EpisodeAnalysis,
        _load_stage_artifact(video_dir, "episode-analysis.json", EpisodeAnalysis),
    )
    music_plan = cast(MusicPlan, _load_stage_artifact(video_dir, "music-plan.json", MusicPlan))

    emit("repairing shot plan")
    try:
        shot_plan = _call_stage_with_optional_usage(
            generate_shot_plan,
            context,
            analysis,
            shot_settings,
            status_cb=status_cb,
            usage_cb=lambda usage: _write_manifest_usage(video_dir, "shot_plan", usage),
        )
        coverage_report = validate_shot_plan_asset_coverage(
            context,
            shot_plan,
            settings=settings,
        )
    except ManifestAgentError as exc:
        raise _stage_error("shot_plan_failed", exc) from exc
    _write_stage_artifact(video_dir, "shot-plan.json", shot_plan)
    _write_manifest_metadata(video_dir, {"shot_plan": shot_settings.agent.model})

    emit("compiling manifest")
    try:
        manifest = compile_manifest(context, analysis, shot_plan, music_plan)
    except ManifestCompileError as exc:
        repair = classify_compile_error(str(exc))
        raise _stage_error("compile_failed", exc, repair=repair.format()) from exc

    emit("auditing manifest")
    return _write_and_audit_manifest(
        video_dir=video_dir,
        output_name=output_name,
        manifest=manifest,
        model_label=_model_label_from_metadata(video_dir, output_name=output_name),
        prompt_hash=_stage_prompt_hash(context, analysis, shot_plan, music_plan),
        coverage_report=coverage_report,
    )


def repair_music_plan_from_cache(
    video_dir: Path,
    settings: Settings,
    *,
    output_name: str = "manifest.yaml",
    prompt_paths: ManifestPromptPaths | None = None,
    status_cb: StatusCallback | None = None,
) -> ManifestBuildResult:
    video_dir = Path(video_dir)
    _require_agent_key(settings)

    def emit(label: str) -> None:
        if status_cb is not None:
            status_cb(label)

    emit("building manifest context")
    context = build_manifest_context(video_dir, prompt_paths=prompt_paths)
    music_settings = _settings_for_manifest_stage(settings, "music_plan")
    emit("loading cached episode analysis and shot plan")
    analysis = cast(
        EpisodeAnalysis,
        _load_stage_artifact(video_dir, "episode-analysis.json", EpisodeAnalysis),
    )
    shot_plan = cast(ShotPlan, _load_stage_artifact(video_dir, "shot-plan.json", ShotPlan))
    coverage_report = validate_shot_plan_asset_coverage(
        context,
        shot_plan,
        settings=settings,
    )

    emit("repairing music plan")
    try:
        music_plan = _call_stage_with_optional_usage(
            generate_music_plan,
            context,
            analysis,
            music_settings,
            status_cb=status_cb,
            usage_cb=lambda usage: _write_manifest_usage(video_dir, "music_plan", usage),
        )
    except ManifestAgentError as exc:
        raise _stage_error("music_plan_failed", exc) from exc
    _write_stage_artifact(video_dir, "music-plan.json", music_plan)
    _write_manifest_metadata(video_dir, {"music_plan": music_settings.agent.model})

    emit("compiling manifest")
    try:
        manifest = compile_manifest(context, analysis, shot_plan, music_plan)
    except ManifestCompileError as exc:
        repair = classify_compile_error(str(exc))
        raise _stage_error("compile_failed", exc, repair=repair.format()) from exc

    emit("auditing manifest")
    return _write_and_audit_manifest(
        video_dir=video_dir,
        output_name=output_name,
        manifest=manifest,
        model_label=_model_label_from_metadata(video_dir, output_name=output_name),
        prompt_hash=_stage_prompt_hash(context, analysis, shot_plan, music_plan),
        coverage_report=coverage_report,
    )


def generate_episode_analysis(
    context: ManifestContext,
    settings: Settings,
    *,
    status_cb: StatusCallback | None = None,
    usage_cb: Callable[[TokenUsage], None] | None = None,
) -> EpisodeAnalysis:
    result = call_typed_tool_agent(
        system_prompt=build_episode_analysis_system_prompt(),
        user_message=build_episode_analysis_user_message(context),
        tool_name="submit_episode_analysis",
        tool_description="Submit the episode scene analysis for staged manifest generation.",
        response_model=EpisodeAnalysis,
        settings=settings,
        status_cb=status_cb,
        usage_cb=usage_cb,
    )
    return cast(EpisodeAnalysis, result)


def canonicalize_episode_analysis_voiceovers(
    context: ManifestContext,
    analysis: EpisodeAnalysis,
) -> EpisodeAnalysis:
    scenes = []
    for scene in analysis.scenes:
        scenes.append(scene.model_copy(update={
            "voiceover": _canonical_voiceover_path(context, scene.voiceover),
        }))
    return analysis.model_copy(update={"scenes": scenes})


def _canonical_voiceover_path(context: ManifestContext, rel_path: str) -> str:
    cleaned = rel_path.strip().replace("\\", "/")
    if "/" in cleaned:
        return cleaned

    candidate = f"assets/voiceover/{cleaned}"
    if (context.video_dir / candidate).exists():
        return candidate

    matches = [
        voiceover.path
        for voiceover in context.voiceovers
        if Path(voiceover.path).name == cleaned
    ]
    if len(matches) == 1:
        return matches[0]
    return cleaned


def generate_shot_plan(
    context: ManifestContext,
    analysis: EpisodeAnalysis,
    settings: Settings,
    *,
    status_cb: StatusCallback | None = None,
    usage_cb: Callable[[TokenUsage], None] | None = None,
) -> ShotPlan:
    result = call_typed_tool_agent(
        system_prompt=build_shot_plan_system_prompt(
            min_fit_score=settings.manifest.min_fit_score,
        ),
        user_message=build_shot_plan_user_message(context, analysis),
        tool_name="submit_shot_plan",
        tool_description="Submit exact visual choices for every analyzed scene.",
        response_model=ShotPlan,
        settings=settings,
        status_cb=status_cb,
        usage_cb=usage_cb,
    )
    return cast(ShotPlan, result)


def validate_shot_plan_asset_coverage(
    context: ManifestContext,
    shot_plan: ShotPlan,
    *,
    settings: Settings,
) -> AssetCoverageReport:
    mode = settings.manifest.asset_coverage
    if mode not in {"flexible", "require_all"}:
        raise ManifestAgentError(
            f"unsupported manifest.asset_coverage value {mode!r}; "
            "expected 'require_all' or 'flexible'"
        )

    required = {
        asset.path
        for asset in context.assets
        if asset.kind in {"stills", "motion"}
    }
    if not required:
        return AssetCoverageReport(required_count=0, used_count=0, omitted_assets=[])

    used = {
        _canonical_visual_asset_path(context, shot.asset_path)
        for scene in shot_plan.scenes
        for shot in scene.shots
    }
    missing = sorted(required - used)
    return AssetCoverageReport(
        required_count=len(required),
        used_count=len(required - set(missing)),
        omitted_assets=missing,
    )


def _canonical_visual_asset_path(context: ManifestContext, rel_path: str) -> str:
    cleaned = rel_path.strip().replace("\\", "/")
    if "/" in cleaned:
        return cleaned

    matches = [
        asset.path
        for asset in context.assets
        if asset.kind in {"stills", "motion"} and Path(asset.path).name == cleaned
    ]
    unique = sorted(set(matches))
    return unique[0] if len(unique) == 1 else cleaned


def generate_music_plan(
    context: ManifestContext,
    analysis: EpisodeAnalysis,
    settings: Settings,
    *,
    status_cb: StatusCallback | None = None,
    usage_cb: Callable[[TokenUsage], None] | None = None,
) -> MusicPlan:
    result = call_typed_tool_agent(
        system_prompt=build_music_plan_system_prompt(),
        user_message=build_music_plan_user_message(context, analysis),
        tool_name="submit_music_plan",
        tool_description="Submit music cue choices for the compiled manifest.",
        response_model=MusicPlan,
        settings=settings,
        status_cb=status_cb,
        usage_cb=usage_cb,
    )
    return cast(MusicPlan, result)


def dry_run_manifest(
    video_dir: Path,
    *,
    prompt_paths: ManifestPromptPaths | None = None,
) -> ManifestReadinessReport:
    video_dir = Path(video_dir)
    _ensure_transcripts(video_dir)
    context = build_manifest_context(video_dir, prompt_paths=prompt_paths)
    return build_readiness_report(context)


def build_readiness_report(context: ManifestContext) -> ManifestReadinessReport:
    counts: dict[str, int] = {
        "voiceover": 0,
        "stills": 0,
        "motion": 0,
        "music": 0,
        "brand": 0,
    }
    for asset in context.assets:
        counts[asset.kind] = counts.get(asset.kind, 0) + 1

    transcript_count = sum(1 for voiceover in context.voiceovers if voiceover.sentences)
    issues: list[str] = []
    if not context.voiceovers:
        issues.append("no voiceover mp3 files found")
    if context.voiceovers and transcript_count < len(context.voiceovers):
        issues.append(
            f"missing or empty Whisper transcripts for "
            f"{len(context.voiceovers) - transcript_count} voiceover file(s)"
        )
    if counts["stills"] + counts["motion"] == 0:
        issues.append("no visual assets found")
    if not context.voiceover_prompt:
        issues.append("voiceover prompt not found")

    first_stage_prompt = "\n\n".join([
        build_episode_analysis_system_prompt(),
        build_episode_analysis_user_message(context),
    ])
    return ManifestReadinessReport(
        video_dir=context.video_dir,
        voiceover_files=len(context.voiceovers),
        voiceover_transcripts=transcript_count,
        still_assets=counts["stills"],
        motion_assets=counts["motion"],
        music_assets=counts["music"],
        brand_assets=counts["brand"],
        voiceover_prompt_found=context.voiceover_prompt is not None,
        music_prompt_found=context.music_prompt is not None,
        channel_briefing_found=context.channel_briefing is not None,
        first_stage_tokens_est=_estimate_tokens(first_stage_prompt),
        issues=issues,
    )


def _ensure_transcripts(
    video_dir: Path,
    *,
    status_cb: StatusCallback | None = None,
) -> None:
    from obify.core.transcription import transcribe

    voiceover_dirs = [video_dir / "assets" / "voiceover"]
    if video_dir.parent.name == "videos":
        voiceover_dirs.append(video_dir.parent.parent / "assets" / "voiceover")
    mp3s = [
        mp3
        for voiceover_dir in voiceover_dirs
        if voiceover_dir.exists()
        for mp3 in sorted(voiceover_dir.glob("*.mp3"))
    ]
    cache_dir = video_dir / "cache" / "whisper"
    for index, mp3 in enumerate(mp3s, start=1):
        if status_cb is not None:
            status_cb(f"transcribing {mp3.name} ({index}/{len(mp3s)})")
        try:
            transcribe(mp3, cache_dir=cache_dir)
        except ImportError as exc:
            raise ManifestBuilderError(
                f"transcription requires the openai-whisper package: {exc}"
            ) from exc
        except Exception as exc:
            raise ManifestBuilderError(f"transcription failed for {mp3.name}: {exc}") from exc


def _require_agent_key(settings: Settings) -> None:
    missing = [
        stage
        for stage in ("episode_analysis", "shot_plan", "music_plan")
        if not has_provider_api_key(_manifest_stage_model(settings, stage), settings)
    ]
    if missing:
        raise ManifestBuilderError(
            "manifest agent requires provider API keys in the configured "
            f"agent.api_key_env variables for: {', '.join(missing)}"
        )


def _settings_for_manifest_stage(settings: Settings, stage: str) -> Settings:
    model = _manifest_stage_model(settings, stage)
    return replace(
        settings,
        agent=replace(settings.agent, model=model),
    )


def _manifest_stage_model(settings: Settings, stage: str) -> str:
    models = settings.manifest.models
    if stage == "episode_analysis" and models.episode_analysis:
        return models.episode_analysis
    if stage == "shot_plan" and models.shot_plan:
        return models.shot_plan
    if stage == "music_plan" and models.music_plan:
        return models.music_plan
    return settings.agent.model


def _call_stage_with_optional_usage(fn, *args, status_cb, usage_cb):
    try:
        return fn(*args, status_cb=status_cb, usage_cb=usage_cb)
    except TypeError as exc:
        if "usage_cb" not in str(exc):
            raise
        return fn(*args, status_cb=status_cb)


def _dump_manifest_yaml(model_obj: ManifestModel) -> str:
    payload = model_obj.model_dump(mode="json", exclude_none=True)
    _compact_music_payload(payload)
    return yaml.safe_dump(
        payload,
        sort_keys=False,
        allow_unicode=True,
    )


def _compact_music_payload(payload: dict[str, Any]) -> None:
    audio = payload.get("audio")
    if not isinstance(audio, dict):
        return
    music = audio.get("music")
    if not isinstance(music, list):
        return

    compact_music: list[dict[str, Any]] = []
    for cue in music:
        if not isinstance(cue, dict):
            compact_music.append(cue)
            continue
        compact_music.append({
            "path": cue.get("path"),
            "volume_db": cue.get("volume_db"),
            "start_sec": cue.get("start_sec", 0.0),
            "duration_sec": cue.get("duration_sec"),
            "loop": cue.get("loop", False),
        })
    audio["music"] = compact_music


def _stage_error(
    stage: str,
    exc: Exception,
    *,
    repair: str | None = None,
) -> ManifestBuilderError:
    message = f"{stage}: {exc}"
    if repair:
        message = f"{message}\n{repair}"
    return ManifestBuilderError(message)


def _write_stage_artifact(video_dir: Path, filename: str, model_obj: BaseModel) -> Path:
    artifact_dir = video_dir / "cache" / "manifest"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    path = artifact_dir / filename
    payload = model_obj.model_dump(mode="json", exclude_none=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return path


def _write_manifest_metadata(video_dir: Path, stage_models: dict[str, str]) -> Path:
    artifact_dir = video_dir / "cache" / "manifest"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    path = artifact_dir / "metadata.json"
    payload = _read_manifest_metadata(video_dir)
    models = payload.get("models")
    if not isinstance(models, dict):
        models = {}
    models.update(stage_models)
    payload["models"] = models
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return path


def _write_manifest_usage(video_dir: Path, stage: str, usage: TokenUsage) -> Path:
    artifact_dir = video_dir / "cache" / "manifest"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    path = artifact_dir / "metadata.json"
    payload = _read_manifest_metadata(video_dir)
    usage_payload = payload.get("usage")
    if not isinstance(usage_payload, dict):
        usage_payload = {}
    usage_payload[stage] = {
        key: value
        for key, value in {
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "total_tokens": usage.total_tokens,
        }.items()
        if value is not None
    }
    payload["usage"] = usage_payload
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return path


def _read_manifest_metadata(video_dir: Path) -> dict[str, Any]:
    path = video_dir / "cache" / "manifest" / "metadata.json"
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, OSError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _model_label_from_metadata(video_dir: Path, *, output_name: str) -> str:
    metadata = _read_manifest_metadata(video_dir)
    models = metadata.get("models")
    if isinstance(models, dict):
        labels = [
            str(models[key])
            for key in ("episode_analysis", "shot_plan", "music_plan")
            if models.get(key)
        ]
        if labels:
            return "; ".join(
                f"{key}={models[key]}"
                for key in ("episode_analysis", "shot_plan", "music_plan")
                if models.get(key)
            )

    existing = _read_existing_manifest_model(video_dir / output_name)
    return existing or "unknown"


def _read_existing_manifest_model(path: Path) -> str | None:
    if not path.exists():
        return None
    try:
        for line in path.read_text(encoding="utf-8").splitlines()[:20]:
            if line.startswith("# model:"):
                model = line.split(":", 1)[1].strip()
                return None if model == "cache-recompile" else model
    except OSError:
        return None
    return None


def _load_stage_artifact(
    video_dir: Path,
    filename: str,
    model_type: type[BaseModel],
) -> BaseModel:
    path = video_dir / "cache" / "manifest" / filename
    if not path.exists():
        raise ManifestBuilderError(f"cache_missing: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise ManifestBuilderError(f"cache_invalid: could not read {path}: {exc}") from exc
    try:
        return model_type.model_validate(payload)
    except Exception as exc:
        raise ManifestBuilderError(f"cache_invalid: {path}: {exc}") from exc


def _write_and_audit_manifest(
    *,
    video_dir: Path,
    output_name: str,
    manifest: ManifestModel,
    model_label: str,
    prompt_hash: str,
    coverage_report: AssetCoverageReport | None = None,
) -> ManifestBuildResult:
    output_path = video_dir / output_name
    yaml_body = _dump_manifest_yaml(manifest)
    output_path.write_text(yaml_body, encoding="utf-8")

    audit_status, audit_report = _run_audit(output_path)
    provenance = _build_provenance_header(
        model=model_label,
        audit_status=audit_status,
        prompt_hash=prompt_hash,
        coverage_report=coverage_report,
        usage=_usage_from_metadata(video_dir),
    )
    output_path.write_text(provenance + yaml_body, encoding="utf-8")

    if audit_report is not None and not audit_report.ok:
        errors = [issue.message for issue in audit_report.issues if issue.level == "error"]
        listing = "\n".join(f"- {message}" for message in errors[:10])
        repair = classify_audit_issues(audit_report.issues)
        raise ManifestBuilderError(
            f"audit_failed: manifest passed schema validation but failed audit. "
            f"The generated file was kept at {output_path} for inspection.\n"
            f"{listing}\n{repair.format()}"
        )

    notes = [f"wrote generated manifest: {output_path.name}"]
    if coverage_report is not None and coverage_report.has_omissions:
        notes.append(
            f"visual asset coverage: {coverage_report.used_count}/"
            f"{coverage_report.required_count} episode-local visual assets used"
        )
        listing = ", ".join(coverage_report.omitted_assets[:10])
        extra = len(coverage_report.omitted_assets) - 10
        if extra > 0:
            listing = f"{listing}, ... and {extra} more"
        notes.append(f"omitted visual assets: {listing}")
    if audit_report is not None:
        notes.extend(
            f"audit warning: {issue.message}"
            for issue in audit_report.issues
            if issue.level == "warning"
        )
    if audit_status == "skipped":
        notes.append("audit was skipped (audit machinery unavailable)")
    return ManifestBuildResult(output_path=output_path, notes=notes)


def _run_audit(output_path: Path) -> tuple[str, ManifestAuditReport | None]:
    try:
        report = audit_manifest(output_path)
    except Exception:
        return "skipped", None
    if not report.ok:
        return "fail", report
    return ("pass-with-warnings" if report.issues else "pass"), report


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _stage_prompt_hash(
    context: ManifestContext,
    analysis: EpisodeAnalysis,
    shot_plan: ShotPlan,
    music_plan: MusicPlan,
) -> str:
    payload = "\n".join([
        build_episode_analysis_user_message(context),
        analysis.model_dump_json(),
        shot_plan.model_dump_json(),
        music_plan.model_dump_json(),
    ])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _build_provenance_header(
    *,
    model: str,
    audit_status: str,
    prompt_hash: str,
    coverage_report: AssetCoverageReport | None = None,
    usage: dict[str, dict[str, int]] | None = None,
) -> str:
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines = [
        "# obify-generated: true",
        f"# generated_at: {generated_at}",
        "# generator: obify manifest staged-builder",
        *_model_provenance_lines(model),
        *_usage_provenance_lines(usage),
        f"# prompt_hash: sha256:{prompt_hash}",
        f"# audit_status: {audit_status}",
    ]
    if coverage_report is not None:
        lines.append(
            "# visual_asset_coverage: "
            f"{coverage_report.used_count}/{coverage_report.required_count}"
        )
        if coverage_report.omitted_assets:
            lines.append("# omitted_visual_assets:")
            for asset_path in coverage_report.omitted_assets:
                lines.append(f"# - {asset_path}")
    lines.extend(["", ""])
    return "\n".join(lines)


def _usage_from_metadata(video_dir: Path) -> dict[str, dict[str, int]] | None:
    usage = _read_manifest_metadata(video_dir).get("usage")
    if not isinstance(usage, dict):
        return None
    cleaned: dict[str, dict[str, int]] = {}
    for stage in ("episode_analysis", "shot_plan", "music_plan"):
        raw = usage.get(stage)
        if not isinstance(raw, dict):
            continue
        values = {
            key: value
            for key in ("input_tokens", "output_tokens", "total_tokens")
            if isinstance((value := raw.get(key)), int)
        }
        if values:
            cleaned[stage] = values
    return cleaned or None


def _usage_provenance_lines(usage: dict[str, dict[str, int]] | None) -> list[str]:
    if not usage:
        return []
    total_tokens = 0
    for stage in ("episode_analysis", "shot_plan", "music_plan"):
        values = usage.get(stage)
        if not values:
            continue
        if "total_tokens" in values:
            total_tokens += values["total_tokens"]
    return [f"# total_tokens: {total_tokens}"]


def _model_provenance_lines(model: str) -> list[str]:
    stage_prefixes = ("episode_analysis=", "shot_plan=", "music_plan=")
    if not any(prefix in model for prefix in stage_prefixes):
        return [f"# models:", f"# - all_stages: {model}"]

    stage_models: dict[str, str] = {}
    for part in model.split(";"):
        key, sep, value = part.strip().partition("=")
        if sep and key and value:
            stage_models[key] = value

    lines = ["# models:"]
    for key in ("episode_analysis", "shot_plan", "music_plan"):
        value = stage_models.get(key)
        if value:
            lines.append(f"# - {key}: {value}")
    return lines
