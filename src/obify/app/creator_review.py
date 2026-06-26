from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def build_creator_review_actions(episode: Path, summary: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build creator-facing actions from the latest produce summary."""

    loaded_summary = summary if summary is not None else _read_produce_summary(episode)
    if loaded_summary is None:
        command = f"obify produce {_quote_cli_path(episode)}"
        return {
            "kind": "obify.v2.creator_review_actions",
            "status": "missing_summary",
            "episode": episode.name,
            "final_output_path": None,
            "unresolved_issue_count": 0,
            "enabled_action_count": 1,
            "actions": (
                _action(
                    "produce",
                    "Produce draft",
                    True,
                    command,
                    "No creator-review summary exists yet.",
                ),
            ),
            "next_action": f"Run {command} to create the first review draft.",
        }

    status = str(loaded_summary.get("status") or "unknown")
    final_output = loaded_summary.get("final_output_path")
    review = loaded_summary.get("review") if isinstance(loaded_summary.get("review"), dict) else {}
    auto_repair = loaded_summary.get("auto_repair") if isinstance(loaded_summary.get("auto_repair"), dict) else {}
    issues = tuple(_issue for _issue in loaded_summary.get("unresolved_issues", ()) if isinstance(_issue, dict))
    review_passed = review.get("status") == "passed"
    has_final = bool(final_output)
    categories = {str(issue.get("category") or "") for issue in issues}
    episode_arg = _quote_cli_path(episode)
    audio_mix_status = str(auto_repair.get("audio_mix_status") or "unknown")
    needs_visual = "visual" in categories
    needs_audio = "audio" in categories or audio_mix_status in {"failed", "skipped", "unknown"}
    needs_rerender = bool(categories.intersection({"render", "template", "timing"})) or status in {
        "incomplete",
        "needs_revision",
    }
    actions = (
        _action(
            "approve",
            "Approve final video",
            has_final and review_passed,
            f'obify review approve {episode_arg} --note "Approved after creator review."',
            "The final video exists and automated review passed."
            if has_final and review_passed
            else "Approval is available after a final video exists and automated review passes.",
        ),
        _action(
            "request_revision",
            "Request revision",
            has_final,
            f'obify review request-revision {episode_arg} --note "Describe what should change."',
            "Use this when the draft is technically complete but needs creative changes."
            if has_final
            else "Revision requests are available after a creator-review draft exists.",
        ),
        _action(
            "repair_visuals",
            "Retry visual repair",
            needs_visual,
            f"obify produce {episode_arg} --repair-attempts 3",
            "Unresolved visual findings were found."
            if needs_visual
            else "No unresolved visual issue was found in the latest summary.",
        ),
        _action(
            "remix_audio",
            "Remix audio",
            needs_audio,
            f"obify produce {episode_arg}",
            "Audio findings or an incomplete audio mix were found."
            if needs_audio
            else "No audio mix issue was found in the latest summary.",
        ),
        _action(
            "rerender",
            "Rerender draft",
            needs_rerender,
            f"obify produce {episode_arg}",
            "Render, template, timing, or incomplete-output findings were found."
            if needs_rerender
            else "Rerender is not the recommended next action for this summary.",
        ),
    )
    enabled_actions = tuple(action for action in actions if action["enabled"])
    return {
        "kind": "obify.v2.creator_review_actions",
        "status": status,
        "episode": str(loaded_summary.get("episode") or episode.name),
        "final_output_path": final_output,
        "unresolved_issue_count": int(loaded_summary.get("unresolved_issue_count") or len(issues)),
        "enabled_action_count": len(enabled_actions),
        "actions": actions,
        "next_action": _next_action(status, enabled_actions),
    }


def _read_produce_summary(episode: Path) -> dict[str, Any] | None:
    path = episode / "cache" / "reviews" / "produce-summary.json"
    if not path.exists():
        return None
    loaded = json.loads(path.read_text(encoding="utf-8"))
    return loaded if isinstance(loaded, dict) else None


def _action(action_id: str, label: str, enabled: bool, command: str, reason: str) -> dict[str, Any]:
    return {
        "id": action_id,
        "label": label,
        "enabled": enabled,
        "command": command,
        "reason": reason,
    }


def _next_action(status: str, enabled_actions: tuple[dict[str, Any], ...]) -> str:
    if not enabled_actions:
        return "Inspect the episode with obify inspect <episode> before deciding the next step."
    preferred_order = (
        "approve",
        "request_revision",
        "repair_visuals",
        "remix_audio",
        "rerender",
        "produce",
    )
    by_id = {str(action["id"]): action for action in enabled_actions}
    for action_id in preferred_order:
        action = by_id.get(action_id)
        if action is not None:
            if action_id == "approve":
                return "Watch the final video, then approve it or request revisions."
            if action_id == "request_revision" and status == "needs_creator_review":
                return "Watch the final video, then approve it or request revisions."
            return str(action["command"])
    return str(enabled_actions[0]["command"])


def _quote_cli_path(path: Path) -> str:
    text = str(path)
    if not text:
        return '""'
    if any(char.isspace() for char in text):
        return '"' + text.replace('"', '\\"') + '"'
    return text


def _as_int(value: object) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return 0
    return 0
