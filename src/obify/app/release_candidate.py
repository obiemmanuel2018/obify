from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from obify.app.production import GenerationPolicyError, load_generation_policy, load_readiness_policy
from obify.app.projects import load_project_config
from obify.pipeline.context import PipelineContext
from obify.pipeline.persistence import load_state_from_plans
from obify.quality.acceptance import build_production_acceptance_matrix
from obify.quality.fixtures import PublishFixtureName, create_publish_profile_fixture
from obify.templates.library_v2 import TemplateLibraryLoadError, discover_template_library_paths, load_template_registry


ProductionMode = Literal["ffmpeg", "after_effects", "hybrid"]
ReleaseTarget = Literal["draft", "pilot", "publish"]


@dataclass(frozen=True)
class ReleaseCandidateOptions:
    """Operator-facing release candidate settings."""

    production_mode: ProductionMode = "hybrid"
    target_release_bar: ReleaseTarget = "publish"
    use_after_effects_renderer_shell: bool = False
    min_duration_sec: float = 360.0
    max_duration_sec: float = 600.0


def build_release_candidate_runbook(
    episode: Path,
    *,
    options: ReleaseCandidateOptions | None = None,
) -> dict[str, Any]:
    """Return the exact release-candidate command path for one real episode."""

    selected = options or ReleaseCandidateOptions()
    episode_arg = _quote_path(episode)
    matrix_flags = [f"--target-release-bar {selected.target_release_bar}"]
    if selected.use_after_effects_renderer_shell:
        matrix_flags.append("--use-ae-renderer-shell")
    return {
        "kind": "obify.v2.release_candidate_runbook",
        "episode": str(episode),
        "production_mode": selected.production_mode,
        "target_release_bar": selected.target_release_bar,
        "use_after_effects_renderer_shell": selected.use_after_effects_renderer_shell,
        "recommended_readiness": {
            "profile": selected.target_release_bar,
            "reason": "Release candidates should be checked against the same profile they claim to satisfy.",
        },
        "commands": (
            {
                "step": "run",
                "purpose": "Build the real episode with strict media/template gates.",
                "command": (
                    f"obify pilot run {episode_arg} "
                    f"--production-mode {selected.production_mode} "
                    "--require-media-ready --require-template-ready"
                ),
            },
            {
                "step": "inspect",
                "purpose": "Explain persisted plans, media decisions, quality status, and publish readiness.",
                "command": f"obify inspect {episode_arg}",
            },
            {
                "step": "proof",
                "purpose": "Confirm the rendered result is a real long-form proof video before creator review.",
                "command": (
                    f"obify proof video {episode_arg} "
                    f"--min-duration-sec {selected.min_duration_sec:g} "
                    f"--max-duration-sec {selected.max_duration_sec:g}"
                ),
            },
            {
                "step": "creator_review",
                "purpose": "Stop implementation and let the creator watch picture, voice, music, SFX, and pacing.",
                "command": "Open the final MP4 from the episode dist directory and review it manually.",
            },
            {
                "step": "approve",
                "purpose": "Record the human decision only after the creator review passes.",
                "command": (
                    f"obify approve {episode_arg} --decision approve_with_notes "
                    '--note "Release candidate reviewed and approved."'
                ),
            },
            {
                "step": "matrix",
                "purpose": "Run the release bar after approval so the final verdict includes human sign-off.",
                "command": f"obify acceptance matrix {episode_arg} {' '.join(matrix_flags)}",
            },
        ),
        "stop_conditions": (
            "Stop if provider generation fails or required credentials/media are missing.",
            "Stop if review has errors or warnings under the selected readiness profile.",
            "Stop if visual quality, template readiness, or media preflight is not ready.",
            "Stop if proof video duration, final output, or review artifacts fail validation.",
            "Stop if the creator requests any revision during manual review.",
            "Stop if the release bar status is failed.",
        ),
        "success_condition": (
            f"The {selected.target_release_bar} release bar passes after creator approval, "
            "and the final MP4 is ready for channel publishing review."
        ),
    }


def build_release_candidate_fixture_dry_run(
    root: Path,
    *,
    fixture_name: PublishFixtureName = "publish-ready",
    options: ReleaseCandidateOptions | None = None,
) -> dict[str, Any]:
    """Create a deterministic fixture and evaluate the release-candidate verdict."""

    selected = options or ReleaseCandidateOptions()
    fixture = create_publish_profile_fixture(root, name=fixture_name)
    context = PipelineContext(project_root=fixture.path, episode_id=fixture.path.name)
    state = load_state_from_plans(context)
    runbook = build_release_candidate_runbook(fixture.path, options=selected)
    matrix = build_production_acceptance_matrix(
        context,
        state,
        use_after_effects_renderer_shell=selected.use_after_effects_renderer_shell,
    )
    matrix_path = context.cache.review_artifact("production-acceptance-matrix")
    context.manifests.write_json(matrix_path, matrix)
    release_bar = matrix["release_bars"][selected.target_release_bar]
    report = {
        "kind": "obify.v2.release_candidate_fixture_dry_run",
        "status": "passed" if release_bar["status"] == "passed" else "failed",
        "fixture": {
            "name": fixture.name,
            "path": str(fixture.path),
            "profile": fixture.profile,
            "expected_status": fixture.expected_status,
        },
        "production_mode": selected.production_mode,
        "target_release_bar": selected.target_release_bar,
        "use_after_effects_renderer_shell": selected.use_after_effects_renderer_shell,
        "runbook": runbook,
        "release_bar": release_bar,
        "matrix_report_path": context.project.relative_path(matrix_path),
        "next_action": (
            "Use this same release-candidate command path on a real channel episode."
            if release_bar["status"] == "passed"
            else "Fix the dry-run fixture or release-bar expectations before using a real channel episode."
        ),
    }
    report_path = context.cache.review_artifact("release-candidate-dry-run")
    context.manifests.write_json(report_path, report)
    report["report_path"] = context.project.relative_path(report_path)
    context.manifests.write_json(report_path, report)
    return report


def build_real_channel_candidate_selection(
    episode: Path,
    *,
    options: ReleaseCandidateOptions | None = None,
) -> dict[str, Any]:
    """Inspect a real episode and decide whether it is ready to request live-run approval."""

    selected = options or ReleaseCandidateOptions()
    episode = Path(episode)
    config = load_project_config(episode) if episode.exists() else None
    effective_config = config.effective_config if config is not None else {}
    v2_config = effective_config.get("v2") if isinstance(effective_config.get("v2"), dict) else {}
    title = _text_or_none(effective_config.get("title")) or episode.name
    prompt = (
        _text_or_none(v2_config.get("prompt"))
        or _text_or_none(effective_config.get("prompt"))
        or _story_text_or_none(episode)
    )
    readiness = _candidate_readiness(effective_config, v2_config)
    generation = _candidate_generation(effective_config)
    template_report = _candidate_template_report(episode)
    media_report = _candidate_media_report(episode, effective_config, v2_config, config.channel_dir if config else None)
    checks = (
        _candidate_check("episode_exists", "Episode directory exists", episode.exists(), True, str(episode)),
        _candidate_check(
            "episode_config",
            "Episode obify.yaml exists",
            (episode / "obify.yaml").exists(),
            True,
            "required for a real release candidate",
        ),
        _candidate_check("title", "Episode title is available", bool(title), True, title or "-"),
        _candidate_check("prompt", "Episode prompt or story text is available", bool(prompt), True, _short_text(prompt)),
        _candidate_check(
            "readiness_profile",
            "Readiness profile matches target release bar",
            readiness["profile"] == selected.target_release_bar,
            True,
            f"profile={readiness['profile']} target={selected.target_release_bar}",
        ),
        _candidate_check(
            "template_strategy",
            "Template strategy is explicit or fallback-safe",
            template_report["template_count"] > 0 or selected.production_mode == "ffmpeg",
            False,
            template_report["summary"],
        ),
        _candidate_check(
            "media_strategy",
            "Media reuse/generation strategy is visible",
            media_report["has_media_strategy"],
            False,
            media_report["summary"],
        ),
        _candidate_check(
            "voice_generation",
            "Voice generation policy is configured",
            generation["voice"].get("enabled") is True and generation["voice"]["voice_id"] is not None,
            False,
            generation["voice"]["summary"],
        ),
        _candidate_check(
            "image_generation",
            "Image generation policy is configured",
            generation["image"].get("enabled") is True and generation["image"]["model"] is not None,
            False,
            generation["image"]["summary"],
        ),
    )
    failed_required = tuple(check for check in checks if check["required"] and check["status"] != "passed")
    warnings = tuple(check for check in checks if not check["required"] and check["status"] != "passed")
    runbook = build_release_candidate_runbook(episode, options=selected)
    return {
        "kind": "obify.v2.real_channel_candidate_selection",
        "status": "selected" if not failed_required else "blocked",
        "ready_for_live_provider_approval": not failed_required,
        "episode": str(episode),
        "channel": str(config.channel_dir) if config is not None and config.channel_dir is not None else None,
        "production_mode": selected.production_mode,
        "target_release_bar": selected.target_release_bar,
        "use_after_effects_renderer_shell": selected.use_after_effects_renderer_shell,
        "title": title,
        "prompt": prompt,
        "readiness": readiness,
        "generation": generation,
        "templates": template_report,
        "media": media_report,
        "checks": checks,
        "failed_required_checks": failed_required,
        "warning_checks": warnings,
        "runbook": runbook,
        "next_action": (
            "Ask the creator to approve this candidate before running live providers."
            if not failed_required
            else "Fix the failed required selection check(s), then rerun candidate selection."
        ),
    }


def write_live_provider_approval(
    episode: Path,
    *,
    options: ReleaseCandidateOptions | None = None,
    note: str,
    approved_by: str = "creator",
) -> Path:
    """Record creator approval to run live providers for a selected candidate."""

    if not note.strip():
        raise ValueError("A non-empty note is required for live provider approval.")
    selection = build_real_channel_candidate_selection(episode, options=options)
    if selection["status"] != "selected":
        failed = ", ".join(check["id"] for check in selection["failed_required_checks"])
        raise ValueError(f"Candidate is not selected for live provider approval: {failed or 'unknown'}")
    context = PipelineContext(project_root=Path(episode), episode_id=Path(episode).name)
    context.ensure_layout()
    run_command = next(item["command"] for item in selection["runbook"]["commands"] if item["step"] == "run")
    matrix_command = next(item["command"] for item in selection["runbook"]["commands"] if item["step"] == "matrix")
    payload = {
        "kind": "obify.v2.live_provider_approval",
        "decision": "approve_live_provider_run",
        "approved": True,
        "approval_scope": "live_provider_generation_and_render_execution",
        "not_publish_approval": True,
        "approved_by": approved_by.strip() or "creator",
        "note": note.strip(),
        "episode": selection["episode"],
        "channel": selection["channel"],
        "production_mode": selection["production_mode"],
        "target_release_bar": selection["target_release_bar"],
        "use_after_effects_renderer_shell": selection["use_after_effects_renderer_shell"],
        "candidate_status": selection["status"],
        "candidate_required_check_count": sum(1 for check in selection["checks"] if check["required"]),
        "candidate_warning_count": len(selection["warning_checks"]),
        "candidate_checks": selection["checks"],
        "planned_run_command": run_command,
        "planned_release_bar_command": matrix_command,
        "next_action": "Run the planned release-candidate command path. This approval does not approve final publishing.",
    }
    path = context.cache.review_artifact("live-provider-approval")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_json_dumps(payload), encoding="utf-8")
    return path


def _quote_path(path: Path) -> str:
    value = str(path)
    if any(char.isspace() for char in value):
        escaped = value.replace('"', '\\"')
        return f'"{escaped}"'
    return value


def _candidate_readiness(config: dict[str, Any], v2_config: dict[str, Any]) -> dict[str, Any]:
    readiness_config = dict(config)
    if "readiness" in v2_config:
        readiness_config["readiness"] = v2_config["readiness"]
    if "publish_readiness" in v2_config:
        readiness_config["publish_readiness"] = v2_config["publish_readiness"]
    if "readiness_profile" in v2_config:
        readiness_config["readiness_profile"] = v2_config["readiness_profile"]
    try:
        policy = load_readiness_policy(readiness_config)
    except GenerationPolicyError as exc:
        return {"profile": "invalid", "error": str(exc)}
    return {
        "profile": policy.profile,
        "require_media_ready": policy.require_media_ready,
        "require_template_ready": policy.require_template_ready,
        "require_real_media": policy.require_real_media,
        "require_real_voiceover": policy.require_real_voiceover,
        "require_visual_quality_review": policy.require_visual_quality_review,
        "enforce_quality_reviewer": policy.enforce_quality_reviewer,
    }


def _candidate_generation(config: dict[str, Any]) -> dict[str, Any]:
    try:
        policy = load_generation_policy(config)
    except GenerationPolicyError as exc:
        return {
            "status": "invalid",
            "error": str(exc),
            "image": {"enabled": False, "model": None, "summary": f"invalid: {exc}"},
            "voice": {"enabled": False, "model": None, "voice_id": None, "summary": f"invalid: {exc}"},
        }
    return {
        "status": "ready",
        "image": {
            "enabled": policy.image.enabled,
            "provider": policy.image.provider,
            "model": policy.image.model,
            "reference_model": policy.image.reference_model,
            "summary": f"enabled={str(policy.image.enabled).lower()} provider={policy.image.provider} model={policy.image.model or '-'}",
        },
        "voice": {
            "enabled": policy.voice.enabled,
            "provider": policy.voice.provider,
            "model": policy.voice.model,
            "voice_id": policy.voice.voice_id,
            "summary": (
                f"enabled={str(policy.voice.enabled).lower()} provider={policy.voice.provider} "
                f"model={policy.voice.model or '-'} voice={policy.voice.voice_id or '-'}"
            ),
        },
        "music": {"provider": policy.music.provider, "enabled": policy.music.enabled},
        "sfx": {"provider": policy.sfx.provider, "enabled": policy.sfx.enabled},
        "visual_quality": {
            "enabled": policy.visual_quality.enabled,
            "provider": policy.visual_quality.provider,
            "model": policy.visual_quality.model,
            "enforce": policy.visual_quality.enforce,
        },
    }


def _candidate_template_report(episode: Path) -> dict[str, Any]:
    paths = discover_template_library_paths(episode)
    try:
        registry = load_template_registry(paths)
    except TemplateLibraryLoadError as exc:
        return {
            "status": "invalid",
            "template_count": 0,
            "library_paths": tuple(str(path) for path in paths),
            "summary": f"template library invalid: {exc}",
            "templates": (),
        }
    templates = tuple(
        {
            "template_id": template.template_id,
            "renderer": template.renderer,
            "role": template.role,
            "tags": template.tags,
        }
        for template in registry.templates
    )
    return {
        "status": "ready" if templates else "fallback",
        "template_count": len(templates),
        "library_paths": tuple(str(path) for path in paths),
        "summary": f"{len(templates)} template(s) from {len(paths)} librar(ies)" if templates else "no template library; FFmpeg fallback templates will be used",
        "templates": templates,
    }


def _candidate_media_report(
    episode: Path,
    config: dict[str, Any],
    v2_config: dict[str, Any],
    channel_dir: Path | None,
) -> dict[str, Any]:
    visual_sources = _configured_value(config, v2_config, "visual_sources", "media_sources")
    explicit_count = _entry_count(visual_sources)
    approved_count = _entry_count(config.get("approved_media"))
    inherit = _inherit_media(config)
    scan = _media_library_scan(config)
    episode_media_count = _media_file_count(episode)
    channel_media_count = _media_file_count(channel_dir) if channel_dir is not None else 0
    has_strategy = bool(explicit_count or approved_count or inherit or scan or episode_media_count or channel_media_count)
    return {
        "has_media_strategy": has_strategy,
        "explicit_source_count": explicit_count,
        "approved_media_count": approved_count,
        "inherit_channel_existing_assets": inherit,
        "media_library_scan": scan,
        "episode_media_file_count": episode_media_count,
        "channel_media_file_count": channel_media_count,
        "summary": (
            f"explicit={explicit_count} approved={approved_count} inherit={str(inherit).lower()} "
            f"scan={str(scan).lower()} episode_files={episode_media_count} channel_files={channel_media_count}"
        ),
    }


def _candidate_check(id: str, label: str, passed: bool, required: bool, detail: str) -> dict[str, Any]:
    return {
        "id": id,
        "label": label,
        "required": required,
        "passed": passed,
        "status": "passed" if passed else "failed",
        "detail": detail,
    }


def _configured_value(config: dict[str, Any], v2_config: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in v2_config:
            return v2_config[key]
    for key in keys:
        if key in config:
            return config[key]
    return None


def _entry_count(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, dict):
        return len(value)
    if isinstance(value, (list, tuple)):
        return len(value)
    return 1


def _inherit_media(config: dict[str, Any]) -> bool:
    inputs = config.get("inputs")
    return isinstance(inputs, dict) and inputs.get("inherit_channel_existing_assets") is True


def _media_library_scan(config: dict[str, Any]) -> bool:
    media_library = config.get("media_library")
    return isinstance(media_library, dict) and media_library.get("scan") is True


def _media_file_count(root: Path | None) -> int:
    if root is None or not root.exists():
        return 0
    media_roots = (
        root / "assets" / "stills",
        root / "assets" / "video",
        root / "assets" / "music",
        root / "assets" / "sfx",
        root / "media",
    )
    suffixes = {".png", ".jpg", ".jpeg", ".webp", ".mp4", ".mov", ".mp3", ".wav", ".m4a"}
    return sum(
        1
        for media_root in media_roots
        if media_root.exists()
        for path in media_root.rglob("*")
        if path.is_file() and path.suffix.lower() in suffixes
    )


def _story_text_or_none(episode: Path) -> str | None:
    path = episode / "story.md"
    if not path.exists():
        return None
    return _text_or_none(path.read_text(encoding="utf-8"))


def _text_or_none(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _short_text(value: str | None) -> str:
    if not value:
        return "-"
    normalized = " ".join(value.split())
    return normalized[:97] + "..." if len(normalized) > 100 else normalized


def _json_dumps(payload: dict[str, Any]) -> str:
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
