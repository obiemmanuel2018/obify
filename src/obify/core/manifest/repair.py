from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from obify.core.manifest.audit import ManifestAuditIssue


RepairStage = Literal["episode_analysis", "shot_plan", "music_plan", "compiler", "manual"]


@dataclass(frozen=True)
class RepairAction:
    stage: RepairStage
    reason: str

    def format(self) -> str:
        return f"recommended repair: {self.stage} - {self.reason}"


def classify_compile_error(message: str) -> RepairAction:
    text = message.lower()
    if "visual asset" in text or "shot" in text:
        return RepairAction("shot_plan", "shot planning produced invalid visual timing or assets")
    if "music asset" in text:
        return RepairAction("music_plan", "music planning selected an invalid music asset")
    if "voiceover asset" in text:
        return RepairAction("manual", "voiceover source files or context are missing")
    return RepairAction("compiler", "compiler could not translate valid plans into a manifest")


def classify_audit_issues(issues: list[ManifestAuditIssue]) -> RepairAction:
    errors = [issue.message for issue in issues if issue.level == "error"]
    text = "\n".join(errors).lower()
    if not errors:
        return RepairAction("manual", "audit produced no errors to classify")
    if "music cue" in text:
        return RepairAction("music_plan", "audit found invalid music cue output")
    if "visual durations total" in text:
        return RepairAction("compiler", "compiled visual durations do not match voiceover duration")
    if "visual" in text:
        return RepairAction("shot_plan", "audit found invalid visual output")
    if "voiceover" in text:
        return RepairAction("manual", "voiceover files or durations need attention")
    if "manifest validation failed" in text:
        return RepairAction("compiler", "compiled manifest failed final schema validation")
    return RepairAction("manual", "audit failure needs manual inspection")

