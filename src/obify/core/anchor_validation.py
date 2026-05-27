from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from obify.core.assembler import _asset_root_for_manifest_base, _voiceover_path
from obify.core.duration import probe_duration_sec
from obify.core.manifest import load_manifest
from obify.core.sentence_timing import AnchorTimingReport, validate_visual_anchors
from obify.core.settings import Settings
from obify.core.transcription import Transcription, transcribe
from obify.generation.timing import load_voiceover_alignment_cache


@dataclass(frozen=True)
class SceneAnchorValidation:
    scene_id: str
    source: str
    scene_duration_sec: float
    report: AnchorTimingReport


@dataclass(frozen=True)
class ManifestAnchorValidation:
    ok: bool
    scenes: tuple[SceneAnchorValidation, ...]

    @property
    def checked_anchor_count(self) -> int:
        return sum(len(scene.report.clips) for scene in self.scenes)


def validate_manifest_anchors(
    manifest_path: Path,
    *,
    settings: Settings | None = None,
    status_cb=None,
) -> ManifestAnchorValidation:
    """Strictly validate voiceover-aligned visual anchors in a manifest.

    Every multi-visual scene is checked. Manual visual durations and sentence
    fallback are no longer accepted timing sources; every clip in a multi-clip
    scene must resolve against the measured voiceover alignment.
    """
    manifest = load_manifest(manifest_path)
    base = manifest_path.parent
    asset_root = _asset_root_for_manifest_base(base)
    voiceover_alignments = load_voiceover_alignment_cache(base)

    scenes: list[SceneAnchorValidation] = []
    for scene in manifest.scenes:
        raw_clips = scene.visuals
        needs_anchor_timing = len(raw_clips) > 1
        if not needs_anchor_timing:
            continue
        if scene.voiceover is None:
            report = validate_visual_anchors(
                raw_clips,
                transcription=Transcription(words=[]),
                scene_duration=0.0,
                scene_id=scene.id,
            )
            scenes.append(SceneAnchorValidation(scene.id, "missing_voiceover", 0.0, report))
            continue

        voiceover_path = _voiceover_path(scene.voiceover, base=base, asset_root=asset_root)
        scene_duration = probe_duration_sec(voiceover_path)
        transcription = voiceover_alignments.get(scene.id)
        source = "voiceover_alignment_cache"
        if transcription is None:
            source = "whisper_transcription"
            if status_cb:
                status_cb(f"transcribing {scene.id} for anchor validation")
            transcription = transcribe(
                voiceover_path,
                cache_dir=getattr(settings, "whisper_cache_dir", None) if settings else None,
            )
        report = validate_visual_anchors(
            raw_clips,
            transcription,
            scene_duration,
            scene_id=scene.id,
        )
        scenes.append(SceneAnchorValidation(scene.id, source, scene_duration, report))

    return ManifestAnchorValidation(
        ok=not any(not scene.report.ok for scene in scenes),
        scenes=tuple(scenes),
    )
