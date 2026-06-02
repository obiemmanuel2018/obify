from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from obify.core.hashing import file_sha256


STAGE_DAG_VERSION = 1


@dataclass(frozen=True)
class StageSpec:
    id: str
    outputs: tuple[str, ...]
    dependencies: tuple[str, ...] = ()
    command: str | None = None
    description: str | None = None


@dataclass(frozen=True)
class StageFile:
    path: str
    exists: bool
    sha256: str | None = None
    modified_at: str | None = None
    modified_ns: int | None = None


@dataclass(frozen=True)
class StageStatus:
    id: str
    exists: bool
    stale: bool
    ready: bool
    outputs: tuple[StageFile, ...]
    dependencies: tuple[StageFile, ...]
    missing_outputs: tuple[str, ...] = ()
    missing_dependencies: tuple[str, ...] = ()
    stale_dependencies: tuple[str, ...] = ()
    command: str | None = None
    description: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class StageDagReport:
    video_dir: Path
    ok: bool
    created_at: str
    stages: tuple[StageStatus, ...]
    next_command: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": STAGE_DAG_VERSION,
            "created_at": self.created_at,
            "video_dir": str(self.video_dir),
            "ok": self.ok,
            "next_command": self.next_command,
            "stages": [stage.to_dict() for stage in self.stages],
        }


STAGE_SPECS: tuple[StageSpec, ...] = (
    StageSpec(
        id="research.raw",
        outputs=("cache/research/raw.json",),
        dependencies=("story.md",),
        command="obify research run {video}",
        description="Provider-specific research output.",
    ),
    StageSpec(
        id="research.dossier",
        outputs=("cache/research/dossier.json",),
        dependencies=("cache/research/raw.json",),
        command="obify research run {video}",
        description="Normalized topic-neutral research contract.",
    ),
    StageSpec(
        id="editorial.brief",
        outputs=("cache/development/01-producer.json",),
        dependencies=("story.md", "cache/research/dossier.json"),
        command="obify script develop-stage {video} producer",
        description="Producer brief and production direction.",
    ),
    StageSpec(
        id="editorial.map",
        outputs=("cache/development/02-story-editor.json",),
        dependencies=("cache/development/01-producer.json",),
        command="obify script develop-stage {video} story_editor",
        description="Locked editorial map for downstream agents.",
    ),
    StageSpec(
        id="script.scenes",
        outputs=("cache/development/03-scene-writer.json",),
        dependencies=("cache/development/02-story-editor.json",),
        command="obify script develop-stage {video} scene_writer",
        description="Scene narration and source provenance.",
    ),
    StageSpec(
        id="editorial.verification",
        outputs=("cache/editorial/verification.json",),
        dependencies=("cache/development/03-scene-writer.json", "cache/research/dossier.json"),
        command="obify script develop-stage {video} presentation_director",
        description="Deterministic source and claim verification.",
    ),
    StageSpec(
        id="presentation.intent",
        outputs=("cache/development/04-presentation-director.json",),
        dependencies=("cache/editorial/verification.json",),
        command="obify script develop-stage {video} presentation_director",
        description="Semantic presentation intent from the agent chain.",
    ),
    StageSpec(
        id="media.plan",
        outputs=("cache/media/resolution.json",),
        dependencies=("cache/research/dossier.json", "cache/development/04-presentation-director.json"),
        command="obify script develop-stage {video} visual_director",
        description="Media approvals and production-ready asset decisions.",
    ),
    StageSpec(
        id="audio.plan",
        outputs=("cache/development/06-sound-music-designer.json",),
        dependencies=("cache/development/03-scene-writer.json",),
        command="obify script develop-stage {video} sound_music_designer",
        description="Music, ambience, and SFX plan.",
    ),
    StageSpec(
        id="script.md",
        outputs=("script.md",),
        dependencies=(
            "cache/development/03-scene-writer.json",
            "cache/development/04-presentation-director.json",
            "cache/development/05-visual-director.json",
            "cache/development/06-sound-music-designer.json",
        ),
        command="obify script develop {video}",
        description="Human-reviewable developed script.",
    ),
    StageSpec(
        id="plan.json",
        outputs=("cache/planning/plan.json",),
        dependencies=("script.md",),
        command="obify plan {video}",
        description="Production plan generated from script.md.",
    ),
    StageSpec(
        id="manifest.yaml",
        outputs=("manifest.yaml",),
        dependencies=("cache/planning/plan.json",),
        command="obify manifest compile {video} --force",
        description="Execution manifest for generation and render.",
    ),
    StageSpec(
        id="presentation.plan",
        outputs=("cache/presentation/plan.json",),
        dependencies=("manifest.yaml", "cache/development/04-presentation-director.json"),
        command="obify presentation prepare {video}",
        description="Renderer-facing presentation plan.",
    ),
    StageSpec(
        id="timeline.json",
        outputs=("cache/timeline/timeline.json",),
        dependencies=("manifest.yaml", "cache/presentation/plan.json"),
        command="obify timeline export {video} --format json",
        description="Compiled edit timeline.",
    ),
    StageSpec(
        id="render",
        outputs=("cache/render/summary.json",),
        dependencies=("manifest.yaml", "cache/presentation/plan.json", "cache/timeline/timeline.json"),
        command="obify build {video}",
        description="Rendered output summary and provenance.",
    ),
    StageSpec(
        id="publishability.report",
        outputs=("cache/qa/publishability.json",),
        dependencies=(
            "cache/render/summary.json",
            "cache/qa/report.json",
            "cache/editorial/verification.json",
            "cache/media/resolution.json",
            "cache/presentation/plan.json",
            "cache/timeline/timeline.json",
        ),
        command="obify production status {video}",
        description="Final publishability gate.",
    ),
)


def default_stage_report_path(video_dir: Path) -> Path:
    return Path(video_dir) / "cache" / "stages" / "status.json"


def inspect_stage_dag(video_dir: Path) -> StageDagReport:
    root = Path(video_dir)
    statuses: list[StageStatus] = []
    invalid_outputs: set[str] = set()
    for spec in STAGE_SPECS:
        status = _stage_status(root, spec, invalid_outputs)
        statuses.append(status)
        if not status.ready:
            invalid_outputs.update(spec.outputs)
    statuses_tuple = tuple(statuses)
    ok = all(stage.ready for stage in statuses_tuple)
    next_command = next((stage.command for stage in statuses_tuple if not stage.ready), None)
    return StageDagReport(
        video_dir=root,
        ok=ok,
        created_at=datetime.now(timezone.utc).isoformat(),
        stages=statuses_tuple,
        next_command=next_command,
    )


def write_stage_dag_report(report: StageDagReport, path: Path | None = None) -> Path:
    target = path or default_stage_report_path(report.video_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(
        json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(target)
    return target


def _stage_status(root: Path, spec: StageSpec, invalid_outputs: set[str]) -> StageStatus:
    outputs = tuple(_stage_file(root, path) for path in spec.outputs)
    dependencies = tuple(_stage_file(root, path) for path in spec.dependencies)
    missing_outputs = tuple(item.path for item in outputs if not item.exists)
    missing_dependencies = tuple(item.path for item in dependencies if not item.exists)
    stale_dependencies = _stale_dependencies(outputs, dependencies, invalid_outputs)
    exists = not missing_outputs
    stale = bool(stale_dependencies)
    ready = exists and not stale
    command = spec.command.format(video=root) if spec.command else None
    return StageStatus(
        id=spec.id,
        exists=exists,
        stale=stale,
        ready=ready,
        outputs=outputs,
        dependencies=dependencies,
        missing_outputs=missing_outputs,
        missing_dependencies=missing_dependencies,
        stale_dependencies=stale_dependencies,
        command=command,
        description=spec.description,
    )


def _stage_file(root: Path, relative_path: str) -> StageFile:
    path = root / relative_path
    if not path.exists() or not path.is_file():
        return StageFile(path=relative_path, exists=False)
    stat = path.stat()
    return StageFile(
        path=relative_path,
        exists=True,
        sha256=file_sha256(path),
        modified_at=datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
        modified_ns=stat.st_mtime_ns,
    )


def _stale_dependencies(
    outputs: tuple[StageFile, ...],
    dependencies: tuple[StageFile, ...],
    invalid_outputs: set[str],
) -> tuple[str, ...]:
    stale = [
        item.path
        for item in dependencies
        if item.path in invalid_outputs
    ]
    existing_outputs = [item for item in outputs if item.exists and item.modified_ns is not None]
    if not existing_outputs:
        return tuple(dict.fromkeys(stale))
    oldest_output_ns = min(item.modified_ns for item in existing_outputs if item.modified_ns is not None)
    stale.extend(
        item.path
        for item in dependencies
        if item.exists and item.modified_ns is not None and item.modified_ns > oldest_output_ns
    )
    return tuple(dict.fromkeys(stale))
