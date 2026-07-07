from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from obify.domain import EditorialBeat, EditorialPlan, ResearchClaim, ResearchDossier, SceneBeat, ScenePlan, ScriptPlan, ScriptSegment
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState
from obify.research.source_alignment import align_claims_to_focus


_MIN_AUTO_REPAIR_SCORE = 10


@dataclass(frozen=True)
class SourceGroundingRepairStage:
    """Repair weak research handoffs before creator-visible plan quality."""

    name: str = "source_grounding_repair"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.research is None:
            return state.with_artifact("source_grounding_repair", {"status": "skipped", "reason": "no_research"})

        repair = _RepairSession(state.research)
        updated = state
        if state.editorial is not None:
            updated = updated.with_editorial(repair.editorial(state.editorial))
        if state.script is not None:
            updated = updated.with_script(repair.script(state.script))
        if state.scenes:
            updated = updated.with_scenes(tuple(repair.scene(scene) for scene in state.scenes))

        report = repair.report()
        context.manifests.write_json(context.cache.plan_artifact("source-grounding-repair"), report)
        return updated.with_artifact("source_grounding_repair", report)


class _RepairSession:
    def __init__(self, research: ResearchDossier) -> None:
        self.research = research
        self.claims_by_id = {claim.claim_id: claim for claim in research.claims}
        self.repaired = 0
        self.removed = 0
        self.aligned = 0
        self.inferred = 0
        self.items: list[dict[str, Any]] = []

    def editorial(self, editorial: EditorialPlan) -> EditorialPlan:
        beats = tuple(
            replace(
                beat,
                metadata=self._metadata(
                    beat.metadata,
                    artifact_id=beat.beat_id,
                    stage="editorial",
                    focus=_focus(
                        beat.summary,
                        beat.purpose,
                        beat.metadata.get("visual_anchor"),
                        beat.metadata.get("lower_third"),
                        beat.metadata.get("title_card"),
                        beat.metadata.get("viewer_question"),
                        beat.metadata.get("tension"),
                        beat.metadata.get("transition_hook"),
                    ),
                ),
            )
            for beat in editorial.beats
        )
        return replace(editorial, beats=beats)

    def script(self, script: ScriptPlan) -> ScriptPlan:
        segments = tuple(
            replace(
                segment,
                metadata=self._metadata(
                    segment.metadata,
                    artifact_id=segment.segment_id,
                    stage="script",
                    focus=_focus(
                        segment.text,
                        segment.metadata.get("visual_anchor"),
                        segment.metadata.get("lower_third"),
                        segment.metadata.get("title_card"),
                        segment.metadata.get("viewer_question"),
                        segment.metadata.get("tension"),
                        segment.metadata.get("transition_hook"),
                    ),
                ),
            )
            for segment in script.segments
        )
        return replace(script, segments=segments)

    def scene(self, scene: ScenePlan) -> ScenePlan:
        metadata = self._metadata(
            scene.metadata,
            artifact_id=scene.scene_id,
            stage="scene",
            focus=_focus(scene.title, scene.narration, scene.metadata.get("visual_anchor"), scene.metadata.get("lower_third")),
        )
        beats: list[SceneBeat] = []
        for beat in scene.beats:
            beat_metadata = self._metadata(
                beat.metadata,
                artifact_id=beat.beat_id,
                stage="scene_beat",
                focus=_focus(beat.purpose, beat.description, beat.metadata.get("visual_anchor"), beat.metadata.get("lower_third")),
            )
            if not _string_tuple(beat_metadata.get("claim_ids")) and _string_tuple(metadata.get("claim_ids")):
                beat_metadata = {
                    **beat_metadata,
                    "claim_ids": _string_tuple(metadata.get("claim_ids")),
                    "source_ids": _string_tuple(metadata.get("source_ids")),
                    "source_alignment": {
                        "status": "inherited_from_scene",
                        "claim_ids": _string_tuple(metadata.get("claim_ids")),
                        "source_ids": _string_tuple(metadata.get("source_ids")),
                    },
                }
            beats.append(replace(beat, metadata=beat_metadata))
        return replace(scene, metadata=metadata, beats=beats)

    def report(self) -> dict[str, Any]:
        status = "repaired" if self.items else "clean"
        return {
            "status": status,
            "aligned": self.aligned,
            "inferred": self.inferred,
            "repaired": self.repaired,
            "removed": self.removed,
            "items": tuple(self.items),
        }

    def _metadata(self, metadata: dict[str, Any], *, artifact_id: str, stage: str, focus: str) -> dict[str, Any]:
        before_claim_ids = _string_tuple(metadata.get("claim_ids"))
        before_source_ids = _string_tuple(metadata.get("source_ids"))
        previous_alignment = metadata.get("source_alignment") if isinstance(metadata.get("source_alignment"), dict) else {}
        previous_status = str(previous_alignment.get("status") or "")
        previous_score = int(previous_alignment.get("score") or 0)
        previous_low_confidence_repair = previous_status in {"repaired", "inferred"} and previous_score < _MIN_AUTO_REPAIR_SCORE
        if previous_low_confidence_repair:
            before_claim_ids = ()
            before_source_ids = ()
        alignment = align_claims_to_focus(
            self.research,
            focus,
            claim_ids=before_claim_ids,
            source_ids=before_source_ids,
        )
        updated = dict(metadata)
        confident = alignment.status in {"aligned", "partially_aligned"} or _confident_enough_for_auto_repair(
            self.claims_by_id,
            alignment.claim_ids,
            alignment.score,
        )
        if alignment.status in {"aligned", "partially_aligned", "repaired", "inferred"} and confident:
            updated["claim_ids"] = alignment.claim_ids
            updated["source_ids"] = alignment.source_ids
            if not _string_tuple(updated.get("source_notes")):
                updated["source_notes"] = _source_notes_for_claims(self.claims_by_id, alignment.claim_ids)
        else:
            updated.pop("claim_ids", None)
            updated.pop("source_ids", None)
            if previous_low_confidence_repair:
                updated.pop("source_notes", None)

        after_claim_ids = _string_tuple(updated.get("claim_ids"))
        after_source_ids = _string_tuple(updated.get("source_ids"))
        original_claim_ids = _string_tuple(metadata.get("claim_ids"))
        original_source_ids = _string_tuple(metadata.get("source_ids"))
        changed = original_claim_ids != after_claim_ids or original_source_ids != after_source_ids
        if changed or alignment.status in {"partially_aligned", "repaired", "inferred", "unmatched", "missing"}:
            alignment_metadata = dict(alignment.metadata)
            if alignment.claim_ids and not confident:
                alignment_metadata["status"] = "removed_low_confidence_repair"
            updated["source_alignment"] = alignment_metadata
        if changed:
            self._record(
                stage=stage,
                artifact_id=artifact_id,
                status=alignment.status,
                before_claim_ids=before_claim_ids,
                after_claim_ids=after_claim_ids,
                before_source_ids=before_source_ids,
                after_source_ids=after_source_ids,
            )
        elif alignment.status == "aligned":
            self.aligned += 1
        return {key: value for key, value in updated.items() if value not in (None, (), "")}

    def _record(
        self,
        *,
        stage: str,
        artifact_id: str,
        status: str,
        before_claim_ids: tuple[str, ...],
        after_claim_ids: tuple[str, ...],
        before_source_ids: tuple[str, ...],
        after_source_ids: tuple[str, ...],
    ) -> None:
        if after_claim_ids and status == "inferred":
            self.inferred += 1
        elif after_claim_ids:
            self.repaired += 1
        else:
            self.removed += 1
        self.items.append(
            {
                "stage": stage,
                "artifact_id": artifact_id,
                "status": status,
                "before_claim_ids": before_claim_ids,
                "after_claim_ids": after_claim_ids,
                "before_source_ids": before_source_ids,
                "after_source_ids": after_source_ids,
            }
        )


def _source_notes_for_claims(claims_by_id: dict[str, ResearchClaim], claim_ids: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(claims_by_id[claim_id].text for claim_id in claim_ids if claim_id in claims_by_id)


def _confident_enough_for_auto_repair(
    claims_by_id: dict[str, ResearchClaim],
    claim_ids: tuple[str, ...],
    score: int,
) -> bool:
    if not claim_ids:
        return False
    selected_claims = tuple(claims_by_id[claim_id] for claim_id in claim_ids if claim_id in claims_by_id)
    if not selected_claims:
        return False
    if all(len(str(claim.text or "").split()) <= 8 for claim in selected_claims):
        return score >= 4
    return score >= _MIN_AUTO_REPAIR_SCORE


def _focus(*values: object) -> str:
    return " ".join(str(value or "") for value in values)


def _string_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()
