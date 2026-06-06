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
    _write_story_discovery_section(story_path, render_selected_topic_markdown(selected))
    return TopicSelectionResult(story_path=story_path, topic=selected)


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
    return (
        "# Discovery Result\n\n"
        "Use this selected topic as the episode seed. The Producer should expand it with research evidence, "
        "preserve uncertainty, and avoid unsupported claims.\n\n"
        f"## Selected Topic {topic.index}: {topic.title}\n\n"
        f"{topic.body.strip()}\n"
    )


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
