from __future__ import annotations

import json
from pathlib import Path

from obify.core.settings import Settings
from obify.generation.providers.base import ProgressCallback
from obify.planning.development.agents import RoleAgentProvider, run_role_agent
from obify.planning.development.agents.publisher.run import SPEC as PUBLISHER_SPEC
from obify.planning.development.pipeline.context import StageResult
from obify.publishing.context import episode_context, publisher_agent_context
from obify.publishing.files import read_json_mapping
from obify.publishing.models import PublishPlanResult
from obify.publishing.package import normalize_agent_package, package_markdown


def plan_publish_package(
    video_dir: Path,
    *,
    settings: Settings,
    provider: RoleAgentProvider,
    brief: str | None = None,
    force: bool = False,
    stream_callback: ProgressCallback | None = None,
) -> PublishPlanResult:
    video_dir = Path(video_dir)
    if not video_dir.exists():
        raise FileNotFoundError(f"episode folder not found: {video_dir}")
    publish_dir = video_dir / "publish"
    package_json_path = publish_dir / "youtube-package.json"
    package_markdown_path = publish_dir / "youtube-package.md"
    thumbnail_prompt_path = publish_dir / "thumbnail-prompt.md"
    if package_json_path.exists() and not force:
        package = read_json_mapping(package_json_path)
        return PublishPlanResult(
            video_dir=video_dir,
            package_json_path=package_json_path,
            package_markdown_path=package_markdown_path,
            thumbnail_prompt_path=thumbnail_prompt_path,
            package=package,
        )

    context = episode_context(video_dir)
    agent_context = publisher_agent_context(video_dir, context, brief=brief)
    artifact = run_role_agent(
        PUBLISHER_SPEC,
        agent_context,
        settings.planning,
        provider,
        fallback=lambda _context, _settings: StageResult(
            stage="publisher",
            summary="Publisher fallback is disabled.",
            data={},
        ),
        stream_callback=stream_callback,
        allow_fallback=False,
    )
    package = normalize_agent_package(
        artifact.data,
        video_dir=video_dir,
        context=context,
        brief=brief,
    )
    publish_dir.mkdir(parents=True, exist_ok=True)
    package_json_path.write_text(
        json.dumps(package, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    package_markdown_path.write_text(package_markdown(package), encoding="utf-8")
    thumbnail_prompt_path.write_text(package["thumbnail"]["prompt"] + "\n", encoding="utf-8")
    return PublishPlanResult(
        video_dir=video_dir,
        package_json_path=package_json_path,
        package_markdown_path=package_markdown_path,
        thumbnail_prompt_path=thumbnail_prompt_path,
        package=package,
    )
