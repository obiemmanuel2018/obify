from __future__ import annotations

from dataclasses import dataclass, replace
from inspect import signature
from pathlib import Path

from obify.core.characters import write_developed_character_registry
from obify.core.project import load_project_config
from obify.core.settings import PlanningSettings, Settings
from obify.editorial.profiles import default_profile_registry, resolve_character_policy
from obify.planning.development import (
    StoryDevelopmentService,
    parse_story_file,
    render_developed_script,
)
from obify.planning.development.providers.factory import build_story_development_provider
from obify.planning.development.validation.normalizer import normalize_developed_script_budgets
from obify.planning.development.validation.validator import validate_developed_script
from obify.planning.development.models import DevelopedScript
from obify.planning.script import ScriptDocument, ScriptIssue, parse_script, parse_script_file
from obify.planning.script import validate_script as validate_script_document
from obify.research import load_research_dossier
from obify.services.projects import resolve_story_path, resolve_video_path


@dataclass(frozen=True)
class ScriptValidationResult:
    video_dir: Path
    script_path: Path
    document: ScriptDocument
    issues: tuple[ScriptIssue, ...]

    @property
    def errors(self) -> tuple[ScriptIssue, ...]:
        return tuple(issue for issue in self.issues if issue.level == "error")

    @property
    def ok(self) -> bool:
        return not self.errors


@dataclass(frozen=True)
class ScriptDevelopmentResult:
    story_path: Path
    output_path: Path
    request_title: str | None
    developed: DevelopedScript
    rendered: str
    document: ScriptDocument
    issues: tuple[ScriptIssue, ...]
    wrote: bool = False

    @property
    def errors(self) -> tuple[ScriptIssue, ...]:
        return tuple(issue for issue in self.issues if issue.level == "error")

    @property
    def ok(self) -> bool:
        return not self.errors


def validate_project_script(video_dir: Path, *, settings: Settings) -> ScriptValidationResult:
    video_dir = resolve_video_path(video_dir, settings)
    script_path = video_dir / "script.md"
    document = parse_script_file(script_path)
    issues = validate_script_document(document)
    return ScriptValidationResult(
        video_dir=video_dir,
        script_path=script_path,
        document=document,
        issues=issues,
    )


def develop_script(
    story_path: Path,
    *,
    settings: Settings,
    mode: str = "intelligent",
    output_path: Path | None = None,
    dry_run: bool = False,
) -> ScriptDevelopmentResult:
    story_path = resolve_story_path(story_path, settings)
    target = output_path or story_path.with_name("script.md")
    if not target.is_absolute():
        target = story_path.parent / target

    request = with_channel_context(parse_story_file(story_path))
    developed = _develop_story(request, settings.planning, mode=mode)
    developed = normalize_developed_script_budgets(developed, settings=settings.planning)
    developed = stamp_script_generator(developed, settings.planning)
    development_errors = validate_developed_script(developed, settings=settings.planning)
    if development_errors:
        raise ValueError("; ".join(development_errors))

    rendered = render_developed_script(developed)
    document = parse_script(rendered, path=target)
    issues = validate_script_document(document)
    errors = [issue for issue in issues if issue.level == "error"]
    if errors:
        messages = []
        for issue in errors:
            location = f"line {issue.line}: " if issue.line else ""
            messages.append(f"{location}{issue.message}")
        raise ValueError("generated script failed validation: " + "; ".join(messages))

    wrote = False
    if not dry_run:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered, encoding="utf-8")
        write_developed_character_registry(target.parent, developed)
        wrote = True

    return ScriptDevelopmentResult(
        story_path=story_path,
        output_path=target,
        request_title=request.title,
        developed=developed,
        rendered=rendered,
        document=document,
        issues=issues,
        wrote=wrote,
    )


def _develop_story(request, settings: PlanningSettings, *, mode: str) -> DevelopedScript:
    if mode == "intelligent":
        return _story_development_service(settings).develop(request)
    raise ValueError(f"unsupported script development mode: {mode}")


def _story_development_service(settings: PlanningSettings):
    if "provider" not in signature(StoryDevelopmentService).parameters:
        return StoryDevelopmentService(settings)
    provider = build_story_development_provider(settings)
    return StoryDevelopmentService(settings, provider=provider)


def with_channel_context(request):
    try:
        project_config = load_project_config(request.path.parent)
    except (OSError, ValueError):
        return _with_cached_research_dossier(request)
    channel_name = _optional_str(project_config.channel_config.get("name"))
    opening = project_config.effective_config.get("opening")
    content_mode = _frontmatter_or_channel_content(
        request.frontmatter,
        project_config.effective_config,
        "content_mode",
        "mode",
        request.content_mode,
    )
    format_profile = _frontmatter_or_channel_content(
        request.frontmatter,
        project_config.effective_config,
        "format_profile",
        "default_format",
        request.format_profile,
    )
    default_profile_registry().content(content_mode)
    default_profile_registry().format(format_profile)
    character_policy = _frontmatter_or_channel_content(
        request.frontmatter,
        project_config.effective_config,
        "character_policy",
        "character_policy",
        request.character_policy or "",
    ) or None
    if character_policy:
        resolve_character_policy(replace(request, content_mode=content_mode, character_policy=character_policy))
    channel_metadata = _channel_operating_metadata(project_config.effective_config)
    return replace(
        request,
        channel_name=channel_name,
        channel_opening=opening if isinstance(opening, dict) else {},
        content_mode=content_mode,
        format_profile=format_profile,
        character_policy=character_policy,
        metadata={**request.metadata, **channel_metadata},
        research_dossier=_research_dossier_for_request(request),
    )


def _channel_operating_metadata(config: dict[str, object]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key in ("channel", "research", "presentation"):
        value = config.get(key)
        if isinstance(value, dict):
            result[key] = value
    discovery = config.get("discovery")
    research = config.get("research")
    research_discovery = research.get("discovery") if isinstance(research, dict) else None
    if isinstance(research_discovery, dict):
        result["discovery"] = research_discovery
    elif isinstance(discovery, dict):
        result["discovery"] = discovery
    return result


def _with_cached_research_dossier(request):
    dossier = _research_dossier_for_request(request)
    if dossier is request.research_dossier:
        return request
    return replace(request, research_dossier=dossier)


def _research_dossier_for_request(request):
    if isinstance(request.research_dossier, dict):
        return request.research_dossier
    path = request.path.parent / "cache" / "research" / "dossier.json"
    if not path.exists():
        return request.research_dossier
    return load_research_dossier(path).to_dict()


def _optional_str(value) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _frontmatter_or_channel_content(
    frontmatter: dict[str, object],
    config: dict[str, object],
    frontmatter_key: str,
    content_key: str,
    fallback: str,
) -> str:
    frontmatter_value = _optional_str(frontmatter.get(frontmatter_key))
    if frontmatter_value:
        return frontmatter_value
    content = config.get("content")
    if isinstance(content, dict):
        content_value = _optional_str(content.get(content_key))
        if content_value:
            return content_value
    return fallback


def stamp_script_generator(script: DevelopedScript, settings: PlanningSettings) -> DevelopedScript:
    generator = settings.model
    frontmatter = {
        **script.frontmatter,
        "development_provider": settings.provider,
        "development_model": settings.model_for_stage(""),
        "generated_by": generator,
    }
    return DevelopedScript(
        title=script.title,
        scenes=script.scenes,
        frontmatter=frontmatter,
        notes=script.notes,
        development_brief=script.development_brief,
        creative_treatment=script.creative_treatment,
        characters=script.characters,
        music_arcs=script.music_arcs,
        sfx_cues=script.sfx_cues,
        quality_check=script.quality_check,
    )
