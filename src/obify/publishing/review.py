from __future__ import annotations

import json
from pathlib import Path

from obify.publishing.files import load_publish_plan
from obify.publishing.models import PublishPackageResult, PublishReviewResult
from obify.publishing.package import package_markdown, publish_issues


def review_publish_package(video_dir: Path, *, force: bool = False) -> PublishReviewResult:
    video_dir = Path(video_dir)
    plan_result = load_publish_plan(video_dir)
    package = plan_result.package
    review_path = video_dir / "publish" / "youtube-review.md"
    if review_path.exists() and not force:
        return PublishReviewResult(video_dir=video_dir, review_path=review_path, issues=())

    issues = publish_issues(package, video_dir)
    lines = ["# YouTube Publish Review", ""]
    if issues:
        lines.append("## Fix Before Upload")
        lines.append("")
        lines.extend(f"- {issue}" for issue in issues)
    else:
        lines.append("No blocking packaging issues found.")
    lines.append("")
    lines.append("## Checked")
    lines.append("")
    lines.extend(
        [
            "- selected title exists",
            "- description exists",
            "- thumbnail prompt exists",
            "- tags and hashtags exist",
            "- upload checklist exists",
        ]
    )
    review_path.parent.mkdir(parents=True, exist_ok=True)
    review_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return PublishReviewResult(video_dir=video_dir, review_path=review_path, issues=tuple(issues))


def package_publish_assets(video_dir: Path, *, force: bool = False) -> PublishPackageResult:
    video_dir = Path(video_dir)
    plan_result = load_publish_plan(video_dir)
    final_json_path = video_dir / "publish" / "youtube-final.json"
    final_markdown_path = video_dir / "publish" / "youtube-final.md"
    if (final_json_path.exists() or final_markdown_path.exists()) and not force:
        raise FileExistsError("final publish package already exists; pass --force to overwrite")
    final_json_path.parent.mkdir(parents=True, exist_ok=True)
    final_json_path.write_text(
        json.dumps(plan_result.package, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    final_markdown_path.write_text(package_markdown(plan_result.package), encoding="utf-8")
    return PublishPackageResult(
        video_dir=video_dir,
        final_json_path=final_json_path,
        final_markdown_path=final_markdown_path,
    )
