from __future__ import annotations

import json
import re
from dataclasses import asdict
from dataclasses import dataclass
from pathlib import Path

from obify.research.models import ResearchDossier


@dataclass(frozen=True)
class DiscoveryTopic:
    index: int
    title: str
    body: str


@dataclass(frozen=True)
class TopicDiscoveryWriteResult:
    topics_path: Path
    topics_json_path: Path
    topics: tuple[DiscoveryTopic, ...]


@dataclass(frozen=True)
class TopicSelectionResult:
    story_path: Path
    research_path: Path
    topic: DiscoveryTopic


def write_topic_discovery(
    dossier: ResearchDossier,
    *,
    story_path: Path,
    max_topics: int,
) -> TopicDiscoveryWriteResult:
    topics = tuple(extract_discovery_topics(dossier.report, max_topics=max_topics))
    markdown = render_topic_discovery_markdown(dossier, topics=topics, max_topics=max_topics)
    cache_dir = story_path.parent / "cache" / "research"
    topics_path = cache_dir / "topics.md"
    topics_json_path = cache_dir / "topics.json"
    cache_dir.mkdir(parents=True, exist_ok=True)
    topics_path.write_text(markdown, encoding="utf-8")
    topics_json_path.write_text(
        json.dumps([asdict(topic) for topic in topics], indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return TopicDiscoveryWriteResult(
        topics_path=topics_path,
        topics_json_path=topics_json_path,
        topics=topics,
    )


def select_discovery_topic(story_path: Path, topic_number: int) -> TopicSelectionResult:
    topics_path = story_path.parent / "cache" / "research" / "topics.json"
    if not topics_path.exists():
        raise FileNotFoundError(
            f"topic shortlist not found: {topics_path}. Run 'obify discover topics' first."
        )
    data = json.loads(topics_path.read_text(encoding="utf-8"))
    topics = tuple(
        DiscoveryTopic(
            index=int(item["index"]),
            title=str(item["title"]),
            body=str(item["body"]),
        )
        for item in data
        if isinstance(item, dict)
    )
    selected = next((topic for topic in topics if topic.index == topic_number), None)
    if selected is None:
        raise IndexError(f"topic {topic_number} was not found in {topics_path}")
    research_path = story_path.parent / "research.md"
    _write_markdown_section(research_path, render_selected_topic_markdown(selected))
    return TopicSelectionResult(story_path=story_path, research_path=research_path, topic=selected)


def extract_discovery_topics(report: str, *, max_topics: int) -> tuple[DiscoveryTopic, ...]:
    text = report.strip()
    if not text:
        return ()

    heading_topics = _topics_from_headings(text, max_topics=max_topics)
    if heading_topics:
        return heading_topics
    numbered_topics = _topics_from_numbered_list(text, max_topics=max_topics)
    if numbered_topics:
        return numbered_topics
    return (DiscoveryTopic(index=1, title="Research shortlist", body=text),)


def render_topic_discovery_markdown(
    dossier: ResearchDossier,
    *,
    topics: tuple[DiscoveryTopic, ...],
    max_topics: int,
) -> str:
    lines = [
        "# Discovery Topics",
        "",
        f"Requested topics: {max_topics}",
        f"Research query: {dossier.request.query}",
        "",
    ]
    if topics:
        lines.extend(["## Topic Shortlist", ""])
        for topic in topics:
            lines.extend([f"### Topic {topic.index}: {topic.title}", "", topic.body.strip(), ""])
    else:
        lines.extend(["No topics were extracted from the research report.", ""])
    if dossier.sources:
        lines.extend(["## Source List", ""])
        for source in dossier.sources[:20]:
            publisher = f", {source.publisher}" if source.publisher else ""
            published = f", {source.published_at}" if source.published_at else ""
            lines.append(f"- [{source.id}] {source.title}{publisher}{published}: {source.url}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def render_selected_topic_markdown(topic: DiscoveryTopic) -> str:
    fields = _topic_fields(topic.body)
    lines = [
        "# Discovery Result",
        "",
        "Use this selected topic as the episode seed. The Producer should expand it with research evidence, preserve uncertainty, and avoid unsupported claims.",
        "",
        f"## Selected Topic {topic.index}: {_repair_text(topic.title)}",
        "",
    ]
    why = _clean_field(fields.get("why it matters"))
    if why:
        lines.extend(["### Why It Matters", "", why, ""])
    if not fields:
        notes = _clean_field(topic.body)
        if notes and notes != topic.title:
            lines.extend(["### Topic Notes", "", notes, ""])
    freshness = _clean_field(fields.get("freshness"))
    if freshness:
        lines.extend(["### Freshness", "", freshness, ""])
    evidence = _clean_field(fields.get("evidence"))
    if evidence:
        lines.extend(["### Evidence Seed", "", evidence, ""])
    uncertainty = _clean_field(fields.get("uncertainty"))
    if uncertainty:
        lines.extend(["### Uncertainty", "", uncertainty, ""])
    sources = _source_urls_from_topic(topic.body)
    if sources:
        lines.extend(["### Source URLs", ""])
        lines.extend(f"- {url}" for url in sources)
        lines.append("")
    lines.extend(
        [
            "### Next Step",
            "",
            "Run `obify research run episode-01` to verify, expand, and normalize the evidence before script development.",
            "",
        ]
    )
    return "\n".join(lines)


def _topic_fields(body: str) -> dict[str, str]:
    labels = (
        "why it matters",
        "freshness",
        "evidence",
        "visual potential",
        "uncertainty",
        "sources",
    )
    pattern = re.compile(
        r"(?ims)^\s*(Why it matters|Freshness|Evidence|Visual potential|Uncertainty|Sources)\s*:\s*(.*?)(?=^\s*(?:Why it matters|Freshness|Evidence|Visual potential|Uncertainty|Sources)\s*:|\Z)"
    )
    fields: dict[str, str] = {}
    for match in pattern.finditer(body):
        key = match.group(1).strip().lower()
        if key in labels:
            fields[key] = match.group(2).strip()
    return fields


def _clean_field(value: str | None) -> str | None:
    if not value:
        return None
    text = re.sub(r"(?m)^#{1,6}\s+", "", value)
    text = re.sub(r"\s+", " ", text).strip()
    text = _repair_text(text)
    if not text or _looks_like_page_chrome(text):
        return None
    return _trim_text(text, max_chars=520)


def _looks_like_page_chrome(text: str) -> bool:
    compact = re.sub(r"[^A-Za-z]", "", text)
    return (
        "NewsPoliticsTechFactCheckSports" in compact
        or "FacebookInstagramThreadsYouTube" in compact
        or len(text) > 1200
        and text.count(".") < 3
    )


def _trim_text(text: str, *, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    trimmed = text[:max_chars].rstrip()
    sentence = max(trimmed.rfind("."), trimmed.rfind("?"), trimmed.rfind("!"))
    if sentence >= 160:
        return trimmed[: sentence + 1]
    word = trimmed.rfind(" ")
    return trimmed[:word].rstrip() + "..." if word > 0 else trimmed + "..."


def _source_urls_from_topic(body: str) -> tuple[str, ...]:
    urls: list[str] = []
    for match in re.finditer(r"https?://[^\s<>\]\)]+", body):
        url = match.group(0).rstrip(".,;:)]}")
        if url:
            urls.append(url)
    return tuple(dict.fromkeys(urls))


def _repair_text(value: str) -> str:
    if not any(marker in value for marker in ("â", "Ã", "Â")):
        return value
    try:
        return value.encode("latin1").decode("utf-8")
    except UnicodeError:
        return value


def _topics_from_headings(text: str, *, max_topics: int) -> tuple[DiscoveryTopic, ...]:
    pattern = re.compile(r"(?im)^#{1,6}\s+(?:#{1,6}\s+)?Topic\s+(\d+)\s*:\s*(.+?)\s*$")
    matches = list(pattern.finditer(text))
    topics: list[DiscoveryTopic] = []
    for position, match in enumerate(matches):
        if len(topics) >= max_topics:
            break
        title = match.group(2).strip()
        if title.lower() == "research shortlist":
            continue
        start = match.end()
        end = matches[position + 1].start() if position + 1 < len(matches) else len(text)
        body = _strip_trailing_report_sections(text[start:end].strip())
        topics.append(
            DiscoveryTopic(
                index=int(match.group(1)),
                title=title,
                body=body,
            )
        )
    return tuple(topics)


def _strip_trailing_report_sections(body: str) -> str:
    return re.split(
        r"(?im)^#{1,6}\s+(?:Conclusion|References|Source List)\s*$",
        body,
        maxsplit=1,
    )[0].strip()


def _topics_from_numbered_list(text: str, *, max_topics: int) -> tuple[DiscoveryTopic, ...]:
    topics: list[DiscoveryTopic] = []
    for match in re.finditer(r"(?m)^\s*(\d+)[.)]\s+(?:\*\*)?(.+?)(?:\*\*)?\s*$", text):
        index = int(match.group(1))
        if len(topics) >= max_topics:
            break
        title = match.group(2).strip()
        if not title:
            continue
        topics.append(DiscoveryTopic(index=index, title=title, body=title))
    return tuple(topics)


def _write_markdown_section(path: Path, discovery_markdown: str) -> None:
    text = path.read_text(encoding="utf-8") if path.exists() else ""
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
    path.write_text(updated.lstrip(), encoding="utf-8")
