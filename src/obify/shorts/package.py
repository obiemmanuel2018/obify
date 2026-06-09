from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from obify.core.manifest import load_manifest
from obify.shorts.manifest_builder import SHORTS_ROOT
from obify.shorts.models import ShortPackageResult, ShortsPackageResult
from obify.shorts.planner import load_shorts_plan


class ShortsPackageError(ValueError):
    pass


def package_shorts(
    video_dir: Path,
    *,
    selected: list[str] | None = None,
    force: bool = False,
) -> ShortsPackageResult:
    video_dir = Path(video_dir)
    plan = load_shorts_plan(video_dir)
    selected_ids = set(selected or [])
    candidates = [
        candidate
        for candidate in plan.candidates
        if candidate.selected and (not selected_ids or candidate.id in selected_ids)
    ]
    if not candidates:
        raise ShortsPackageError("no selected shorts to package")
    outputs: list[ShortPackageResult] = []
    for candidate in candidates:
        short_dir = video_dir / SHORTS_ROOT / candidate.id
        manifest_path = short_dir / "manifest.yaml"
        if not manifest_path.exists():
            raise ShortsPackageError(f"missing compiled short manifest: {manifest_path}")
        manifest = load_manifest(manifest_path)
        package_dir = short_dir / "publish"
        package_json = package_dir / "package.json"
        package_md = package_dir / "package.md"
        if (package_json.exists() or package_md.exists()) and not force:
            raise ShortsPackageError(f"short package already exists for {candidate.id}")
        payload = _package_payload(candidate, source_title=plan.source_title, manifest_slug=manifest.slug)
        _write_json(package_json, payload)
        _write_markdown(package_md, payload)
        outputs.append(
            ShortPackageResult(
                short_id=candidate.id,
                package_json_path=package_json,
                package_markdown_path=package_md,
            )
        )
    return ShortsPackageResult(video_dir=video_dir, packages=tuple(outputs))


def _package_payload(candidate: Any, *, source_title: str, manifest_slug: str) -> dict[str, Any]:
    title = candidate.title or candidate.hook
    title = title if len(title) <= 70 else f"{title[:67].rstrip()}..."
    hashtags = ["#Shorts", "#YouTubeShorts"]
    source_tag = _hashtag_from_title(source_title)
    if source_tag:
        hashtags.append(source_tag)
    return {
        "platform": "youtube_shorts",
        "short_id": candidate.id,
        "manifest_slug": manifest_slug,
        "source_episode_title": source_title,
        "source_scenes": list(candidate.source_scenes),
        "selected_title": title,
        "title_options": _title_options(candidate, title),
        "description": (
            f"{candidate.hook}\n\n"
            f"From: {source_title}\n"
            f"Source scenes: {', '.join(candidate.source_scenes)}"
        ),
        "hashtags": hashtags,
        "cut_notes": list(getattr(candidate, "cut_notes", ()) or ()),
        "ai": {
            "score": getattr(candidate, "ai_score", None),
            "reason": getattr(candidate, "ai_reason", None),
            "hook": getattr(candidate, "ai_hook", None),
            "start_adjustment_sec": getattr(candidate, "start_adjustment_sec", 0.0),
            "end_adjustment_sec": getattr(candidate, "end_adjustment_sec", 0.0),
        },
        "upload_checklist": [
            "Confirm the first second has a readable hook.",
            "Confirm captions do not sit under YouTube UI.",
            "Upload as vertical MP4 under 60 seconds.",
        ],
    }


def _title_options(candidate: Any, selected_title: str) -> list[str]:
    options = [
        str(title).strip()
        for title in getattr(candidate, "title_options", ()) or ()
        if str(title).strip()
    ]
    options.extend(
        [
            selected_title,
            f"{candidate.hook[:54].rstrip()} #Shorts" if len(candidate.hook) > 8 else selected_title,
            f"The moment everything changes | {candidate.id}",
        ]
    )
    deduped: list[str] = []
    for option in options:
        if option not in deduped:
            deduped.append(option)
    return deduped[:5]


def _hashtag_from_title(title: str) -> str | None:
    words = [part for part in "".join(ch if ch.isalnum() else " " for ch in title).split() if part]
    if not words:
        return None
    tag = "#" + "".join(word[:20] for word in words[:3])
    return tag if len(tag) > 1 else None


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _write_markdown(path: Path, package: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# YouTube Shorts Package",
        "",
        "## Title",
        "",
        str(package["selected_title"]),
        "",
        "## Title Options",
        "",
    ]
    lines.extend(f"- {title}" for title in package["title_options"])
    cut_notes = package.get("cut_notes") or []
    if cut_notes:
        lines.extend(["", "## Cut Notes", ""])
        lines.extend(f"- {note}" for note in cut_notes)
    lines.extend(
        [
            "",
            "## Description",
            "",
            str(package["description"]),
            "",
            "## Hashtags",
            "",
            " ".join(package["hashtags"]),
            "",
            "## Upload Checklist",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in package["upload_checklist"])
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
