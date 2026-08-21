from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from obify.app.cli.main import cli
from obify.intelligence import (
    ChannelStrategyValidationError,
    MemoryVersionConflictError,
    build_channel_memory_projection,
    channel_memory_summary,
    load_channel_memory,
    projection_char_count,
    write_channel_memory_document,
)
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages import ChannelStrategyStage
from obify.storage import ChannelRef


def test_loads_all_manual_memory_documents_with_versioned_provenance(
    tmp_path: Path,
) -> None:
    channel, _ = _create_channel(tmp_path)
    _install_documented_examples(channel)

    memory = load_channel_memory(channel)

    assert memory is not None
    assert len(memory.topics) == 2
    assert len(memory.packaging_patterns) == 2
    assert len(memory.retention_lessons) == 2
    assert len(memory.audience_questions) == 2
    assert len(memory.source_provenance) == 5
    assert {source.document_version for source in memory.source_provenance} == {1}
    assert all(len(source.source_sha256) == 64 for source in memory.source_provenance)
    assert len(memory.memory_version) == 64


def test_projection_includes_only_active_topics_and_accepted_memory(tmp_path: Path) -> None:
    channel, _ = _create_channel(tmp_path)
    _install_documented_examples(channel)
    memory = load_channel_memory(channel)
    assert memory is not None

    projection = build_channel_memory_projection(memory)

    assert [item["topic_id"] for item in projection["topics"]] == ["hidden-fees"]
    assert [item["pattern_id"] for item in projection["packaging_patterns"]] == [
        "consequence-plus-mechanism"
    ]
    assert [item["lesson_id"] for item in projection["retention_lessons"]] == [
        "prove-opening-number"
    ]
    assert [item["question_id"] for item in projection["audience_questions"]] == [
        "emergency-cost-chain"
    ]


def test_projection_enforces_hard_character_limit(tmp_path: Path) -> None:
    channel, _ = _create_channel(tmp_path)
    _install_documented_examples(channel)
    memory = load_channel_memory(channel)
    assert memory is not None

    projection = build_channel_memory_projection(memory, max_chars=400)

    assert projection_char_count(projection) <= 400
    assert projection["truncated"] is True


def test_channel_memory_summary_contains_exact_projection(tmp_path: Path) -> None:
    channel, _ = _create_channel(tmp_path)
    _install_documented_examples(channel)
    memory = load_channel_memory(channel)
    assert memory is not None

    summary = channel_memory_summary(memory, max_chars=2_000)

    assert summary["projection_chars"] == projection_char_count(summary["projection"])
    assert summary["projection_chars"] <= 2_000
    assert summary["counts"]["accepted_packaging_patterns"] == 1
    assert summary["counts"]["accepted_retention_lessons"] == 1
    assert summary["counts"]["accepted_audience_questions"] == 1


def test_versioned_memory_write_archives_previous_document(tmp_path: Path) -> None:
    channel, _ = _create_channel(tmp_path)
    first_payload = {
        "patterns": [
            {
                "pattern_id": "specific-consequence",
                "statement": "Name one concrete consequence.",
                "status": "accepted",
            }
        ]
    }
    path = write_channel_memory_document(
        channel,
        "packaging_patterns",
        first_payload,
        expected_version=0,
    )
    second_payload = {
        "patterns": [
            {
                "pattern_id": "specific-consequence",
                "statement": "Name one concrete consequence and show its cause.",
                "status": "accepted",
            }
        ]
    }

    write_channel_memory_document(
        channel,
        "packaging_patterns",
        second_payload,
        expected_version=1,
    )

    current = yaml.safe_load(path.read_text(encoding="utf-8"))
    history = tuple((channel.strategy_dir / "history").glob("packaging-patterns.v1.*.yaml"))
    assert current["document_version"] == 2
    assert len(history) == 1
    archived = yaml.safe_load(history[0].read_text(encoding="utf-8"))
    assert archived["document_version"] == 1
    assert archived["patterns"][0]["statement"] == "Name one concrete consequence."

    with pytest.raises(MemoryVersionConflictError, match="not expected version 1"):
        write_channel_memory_document(
            channel,
            "packaging_patterns",
            second_payload,
            expected_version=1,
        )


def test_duplicate_manual_memory_ids_fail_channel_validation(tmp_path: Path) -> None:
    channel, _ = _create_channel(tmp_path)
    channel.strategy_dir.mkdir(parents=True, exist_ok=True)
    (channel.strategy_dir / "packaging-patterns.yaml").write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "document_version": 1,
                "patterns": [
                    {"pattern_id": "duplicate", "statement": "First"},
                    {"pattern_id": "duplicate", "statement": "Second"},
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    with pytest.raises(ChannelStrategyValidationError, match="duplicate pattern_id"):
        load_channel_memory(channel)


def test_stage_attaches_configured_bounded_memory_projection(tmp_path: Path) -> None:
    channel, episode = _create_channel(tmp_path)
    _install_documented_examples(channel)
    context = PipelineContext(
        project_root=episode,
        episode_id=episode.name,
        settings={"intelligence": {"projection": {"max_chars": 400}}},
    )

    result = ChannelStrategyStage().run(context, PipelineState())

    projection = result.artifacts["channel_memory_projection"]
    assert projection_char_count(projection) <= 400
    assert result.artifacts["channel_memory"].memory_version


def test_strategy_validate_command_reports_sources_and_counts(tmp_path: Path) -> None:
    channel, _ = _create_channel(tmp_path)
    _install_documented_examples(channel)
    content_root = channel.root.parents[1]

    result = CliRunner().invoke(
        cli,
        ["--content-root", str(content_root), "strategy", "validate", "demo"],
    )

    assert result.exit_code == 0, result.output
    assert "strategy valid: demo" in result.output
    assert "sources: 5" in result.output
    assert "topics=2 packaging=2 retention=2 questions=2" in result.output


def test_strategy_inspect_json_shows_exact_bounded_projection(tmp_path: Path) -> None:
    channel, _ = _create_channel(tmp_path)
    _install_documented_examples(channel)
    content_root = channel.root.parents[1]

    result = CliRunner().invoke(
        cli,
        [
            "--content-root",
            str(content_root),
            "strategy",
            "inspect",
            "demo",
            "--json",
            "--max-chars",
            "800",
        ],
    )

    assert result.exit_code == 0, result.output
    summary = json.loads(result.output)
    assert summary["valid"] is True
    assert summary["projection_chars"] <= 800
    assert summary["projection_chars"] == projection_char_count(summary["projection"])
    assert summary["counts"]["accepted_packaging_patterns"] == 1


def test_documented_manual_memory_examples_validate_together(tmp_path: Path) -> None:
    channel, _ = _create_channel(tmp_path)
    _install_documented_examples(channel)

    memory = load_channel_memory(channel)

    assert memory is not None
    assert memory.topics[0].status == "active"
    assert memory.packaging_patterns[0].status == "accepted"
    assert memory.retention_lessons[0].status == "accepted"
    assert memory.audience_questions[0].status == "accepted"


def _create_channel(tmp_path: Path) -> tuple[ChannelRef, Path]:
    channel_root = tmp_path / "content" / "channels" / "demo"
    episode = channel_root / "videos" / "episode-001"
    episode.mkdir(parents=True)
    channel = ChannelRef(root=channel_root, channel_id="demo")
    channel.strategy_dir.mkdir(parents=True)
    channel.default_strategy_path.write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "document_version": 1,
                "channel_id": "demo",
                "channel_promise": "Explain hidden household costs.",
                "target_audience": "Working adults",
                "content_pillars": ["Everyday economic traps"],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return channel, episode


def _install_documented_examples(channel: ChannelRef) -> None:
    examples = Path(__file__).parents[2] / "docs" / "examples" / "channel-memory"
    for source in examples.glob("*.yaml"):
        (channel.strategy_dir / source.name).write_text(
            source.read_text(encoding="utf-8"),
            encoding="utf-8",
        )
