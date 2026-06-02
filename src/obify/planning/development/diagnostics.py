from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from obify.core.settings import PlanningSettings


def write_diagnostic(cache_dir: Path, filename: str, payload: dict[str, Any]) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    (cache_dir / filename).write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def input_diagnostic(settings: PlanningSettings, agent_input: dict[str, Any]) -> dict[str, Any]:
    return {"settings": safe_settings(settings), "input": agent_input}


def raw_diagnostic(settings: PlanningSettings, attempts: list[dict[str, Any]]) -> dict[str, Any]:
    return {"settings": safe_settings(settings), "attempts": attempts}


def error_diagnostic(
    settings: PlanningSettings,
    attempts: list[dict[str, Any]],
    message: str,
) -> dict[str, Any]:
    return {"settings": safe_settings(settings), "error": message, "attempts": attempts}


def safe_settings(settings: PlanningSettings) -> dict[str, Any]:
    return {
        "provider": settings.provider,
        "model": settings.model_for_stage(""),
        "model_ref": settings.model,
        "api_key_env": settings.api_key_env,
        "temperature": settings.temperature,
        "max_tokens": settings.max_tokens,
        "models": dict(settings.development.models),
        "max_repair_attempts": settings.max_repair_attempts,
    }
