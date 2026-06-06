from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from obify.research.models import ResearchDossier


@dataclass(frozen=True)
class DiscoveryWriteResult:
    discovery_path: Path
    story_path: Path | None = None
    wrote_story: bool = False


def write_discovery_result(
    dossier: ResearchDossier,
    *,
    story_path: Path,
    write_story: bool = False,
) -> DiscoveryWriteResult:
    discovery_markdown = render_discovery_markdown(dossier)
    discovery_path = story_path.parent / "cache" / "research" / "discovery.md"
    discovery_path.parent.mkdir(parents=True, exist_ok=True)
    discovery_path.write_text(discovery_markdown, encoding="utf-8")
    if write_story:
        _write_story_discovery_section(story_path, discovery_markdown)
    return DiscoveryWriteResult(
        discovery_path=discovery_path,
        story_path=story_path if write_story else None,
        wrote_story=write_story,
    )


def render_discovery_markdown(dossier: ResearchDossier) -> str:
    lines = [
        "# Discovery Result",
        "",
        "Use this research result as the episode seed. The Producer should select the strongest supported angle, "
        "preserve uncertainty, and avoid unsupported claims.",
        "",
        "## Research Query",
        "",
        dossier.request.query,
        "",
    ]
    if dossier.claims:
        lines.extend(["## Supported Evidence", ""])
        for claim in dossier.claims[:12]:
            source_ids = ", ".join(claim.source_ids) or "no source id"
            lines.append(f"- [{claim.id}] {claim.text} (sources: {source_ids}; status: {claim.status})")
        lines.append("")
    if dossier.open_questions:
        lines.extend(["## Open Questions", ""])
        lines.extend(f"- {question}" for question in dossier.open_questions[:10])
        lines.append("")
    if dossier.conflicts:
        lines.extend(["## Conflicts Or Uncertainty", ""])
        lines.extend(f"- [{conflict.id}] {conflict.summary}" for conflict in dossier.conflicts[:8])
        lines.append("")
    if dossier.sources:
        lines.extend(["## Source List", ""])
        for source in dossier.sources[:20]:
            published = f", {source.published_at}" if source.published_at else ""
            publisher = f", {source.publisher}" if source.publisher else ""
            lines.append(f"- [{source.id}] {source.title}{publisher}{published}: {source.url}")
        lines.append("")
    report = dossier.report.strip()
    if report:
        lines.extend(["## Research Report", "", report, ""])
    return "\n".join(lines).strip() + "\n"


def _write_story_discovery_section(story_path: Path, discovery_markdown: str) -> None:
    text = story_path.read_text(encoding="utf-8")
    section = discovery_markdown.strip()
    if re.search(r"(?m)^#\s+Discovery Result\s*$", text):
        updated = re.sub(
            r"(?ms)^#\s+Discovery Result\s*$.*?(?=^#\s+|\Z)",
            section + "\n\n",
            text,
            count=1,
        )
    else:
        updated = text.rstrip() + "\n\n" + section + "\n"
    story_path.write_text(updated, encoding="utf-8")
