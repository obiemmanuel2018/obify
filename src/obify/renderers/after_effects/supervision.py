from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

FailureCode = Literal[
    "missing_fonts",
    "missing_footage",
    "expression_error",
    "plugin_missing",
    "comp_not_found",
    "render_output_not_written",
    "ae_process_did_not_start",
    "scripting_disabled",
    "unsupported_template_feature",
    "unknown",
]

RepairAction = Literal[
    "relink_footage",
    "substitute_fonts",
    "regenerate_media",
    "shorten_text",
    "switch_render_mode",
    "fallback_to_ffmpeg",
    "manual_template_fix",
    "install_dependency",
    "enable_scripting",
]


@dataclass(frozen=True)
class RenderFailure:
    code: FailureCode
    message: str
    evidence: str
    repair_actions: tuple[RepairAction, ...]
    automatic_actions: tuple[RepairAction, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "evidence": self.evidence,
            "repair_actions": list(self.repair_actions),
            "automatic_actions": list(self.automatic_actions),
        }


@dataclass(frozen=True)
class RepairAttempt:
    action: RepairAction
    status: Literal["applied", "skipped", "recommended"]
    reason: str
    details: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "status": self.status,
            "reason": self.reason,
            "details": self.details or {},
        }


def classify_after_effects_failure(
    error: BaseException | str,
    *,
    render_mode: str | None = None,
    output_expected: bool = False,
) -> list[RenderFailure]:
    text = _failure_text(error)
    lowered = text.lower()
    failures: list[RenderFailure] = []

    if _matches(lowered, "missing font", "font missing", "unable to activate font", "font family"):
        failures.append(
            RenderFailure(
                "missing_fonts",
                "After Effects reported missing fonts.",
                text,
                ("substitute_fonts", "manual_template_fix"),
                ("substitute_fonts",),
            )
        )
    if _matches(lowered, "missing footage", "file is missing", "footage missing", "could not find footage"):
        failures.append(
            RenderFailure(
                "missing_footage",
                "After Effects could not find one or more footage assets.",
                text,
                ("relink_footage", "regenerate_media", "manual_template_fix"),
                ("relink_footage",),
            )
        )
    if _matches(lowered, "expression error", "expression disabled", "error in expression"):
        failures.append(
            RenderFailure(
                "expression_error",
                "The template contains an expression error.",
                text,
                ("manual_template_fix", "switch_render_mode", "fallback_to_ffmpeg"),
            )
        )
    if _matches(lowered, "missing effect", "effect missing", "plugin missing", "third party plugin", "unlicensed plugin"):
        failures.append(
            RenderFailure(
                "plugin_missing",
                "The template requires a missing or unavailable After Effects plugin.",
                text,
                ("install_dependency", "switch_render_mode", "fallback_to_ffmpeg"),
            )
        )
    if _matches(lowered, "comp not found", "composition not found", "no comp named", "render comp"):
        failures.append(
            RenderFailure(
                "comp_not_found",
                "The configured render composition was not found.",
                text,
                ("manual_template_fix", "switch_render_mode"),
            )
        )
    if output_expected or _matches(lowered, "output was not written", "did not write", "no output module"):
        failures.append(
            RenderFailure(
                "render_output_not_written",
                "After Effects finished without writing the expected output file.",
                text,
                ("switch_render_mode", "fallback_to_ffmpeg", "manual_template_fix"),
                ("fallback_to_ffmpeg",) if render_mode in {"hybrid", "overlay"} else (),
            )
        )
    if _matches(lowered, "afterfx.exe", "aerender", "process did not start", "not found on path", "winerror 2"):
        failures.append(
            RenderFailure(
                "ae_process_did_not_start",
                "The After Effects process did not start.",
                text,
                ("install_dependency", "switch_render_mode", "fallback_to_ffmpeg"),
            )
        )
    if _matches(lowered, "scripting disabled", "allow scripts to write files", "script file could not be run"):
        failures.append(
            RenderFailure(
                "scripting_disabled",
                "After Effects scripting or file/network access appears to be disabled.",
                text,
                ("enable_scripting", "manual_template_fix"),
            )
        )
    if _matches(lowered, "unsupported", "cannot set", "read-only property", "template feature"):
        failures.append(
            RenderFailure(
                "unsupported_template_feature",
                "The template uses a feature Obify cannot automate safely yet.",
                text,
                ("manual_template_fix", "switch_render_mode", "fallback_to_ffmpeg"),
            )
        )

    if not failures:
        failures.append(
            RenderFailure(
                "unknown",
                "After Effects failed with an unclassified error.",
                text,
                ("manual_template_fix", "switch_render_mode", "fallback_to_ffmpeg"),
            )
        )
    return _dedupe_failures(failures)


def recommended_repair_attempts(
    failures: list[RenderFailure],
    *,
    render_mode: str | None,
    can_fallback: bool,
) -> list[RepairAttempt]:
    attempts: list[RepairAttempt] = []
    for failure in failures:
        for action in failure.repair_actions:
            status: Literal["applied", "skipped", "recommended"] = "recommended"
            reason = _repair_reason(action)
            if action == "fallback_to_ffmpeg":
                if can_fallback and render_mode in {"hybrid", "overlay"}:
                    status = "applied"
                    reason = f"AE {render_mode} pass failed; using FFmpeg/base pass as configured fallback."
                else:
                    status = "skipped"
                    reason = "FFmpeg fallback is not enabled for this render mode."
            attempts.append(
                RepairAttempt(
                    action=action,
                    status=status,
                    reason=reason,
                    details={"failure_code": failure.code, "render_mode": render_mode},
                )
            )
    return _dedupe_attempts(attempts)


def failures_to_dict(failures: list[RenderFailure]) -> list[dict[str, Any]]:
    return [failure.to_dict() for failure in failures]


def attempts_to_dict(attempts: list[RepairAttempt]) -> list[dict[str, Any]]:
    return [attempt.to_dict() for attempt in attempts]


def _failure_text(error: BaseException | str) -> str:
    if isinstance(error, BaseException):
        return str(error) or error.__class__.__name__
    return str(error)


def _matches(value: str, *patterns: str) -> bool:
    return any(re.search(re.escape(pattern), value, flags=re.IGNORECASE) for pattern in patterns)


def _dedupe_failures(failures: list[RenderFailure]) -> list[RenderFailure]:
    seen: set[str] = set()
    deduped: list[RenderFailure] = []
    for failure in failures:
        if failure.code in seen:
            continue
        seen.add(failure.code)
        deduped.append(failure)
    return deduped


def _dedupe_attempts(attempts: list[RepairAttempt]) -> list[RepairAttempt]:
    seen: set[tuple[str, str]] = set()
    deduped: list[RepairAttempt] = []
    for attempt in attempts:
        key = (attempt.action, attempt.status)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(attempt)
    return deduped


def _repair_reason(action: RepairAction) -> str:
    return {
        "relink_footage": "Relink missing footage to generated Obify media paths.",
        "substitute_fonts": "Substitute unavailable fonts with configured or template-safe fallback fonts.",
        "regenerate_media": "Regenerate media at the dimensions required by the template slot.",
        "shorten_text": "Shorten text to fit template limits before rendering again.",
        "switch_render_mode": "Switch to hybrid or overlay mode when full-template rendering is unsafe.",
        "fallback_to_ffmpeg": "Use the FFmpeg/base render for the failed AE pass when configured.",
        "manual_template_fix": "Review the template mapping or After Effects project manually.",
        "install_dependency": "Install or configure the missing After Effects binary, plugin, or dependency.",
        "enable_scripting": "Enable After Effects scripting and file/network access preferences.",
    }[action]
