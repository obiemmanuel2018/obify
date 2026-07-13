from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from obify.generation.providers.fal.metadata import safe_response_metadata


def remote_output_sidecar_path(output_path: Path, *, kind: str) -> Path:
    return output_path.with_name(f"{output_path.name}.fal-{kind}.json")


def remote_output_record(
    *,
    kind: str,
    model: str,
    inputs: dict[str, Any],
    output_url: str,
    response: object,
) -> dict[str, Any]:
    safe_inputs = json_safe(inputs)
    return {
        "schema_version": 1,
        "provider": "fal",
        "kind": kind,
        "status": "remote_output_ready",
        "model": model,
        "inputs": safe_inputs,
        "output_url": output_url,
        "response": safe_response_metadata(response),
        **safe_inputs,
    }


def write_remote_output_record(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2, sort_keys=True), encoding="utf-8")


def read_matching_remote_output_record(
    path: Path,
    *,
    kind: str,
    model: str,
    inputs: dict[str, Any],
) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict):
        return None
    output_url = raw.get("output_url")
    if not isinstance(output_url, str) or not output_url.startswith(("http://", "https://")):
        return None
    if raw.get("provider") != "fal" or raw.get("kind") != kind:
        return None
    if raw.get("model") != model:
        return None
    if _record_inputs(raw) != json_safe(inputs):
        return None
    return raw


def json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _record_inputs(record: dict[str, Any]) -> dict[str, Any]:
    inputs = record.get("inputs")
    if isinstance(inputs, dict):
        return inputs
    return {
        key: record[key]
        for key in (
            "duration_sec",
            "generation_arguments",
            "image_path",
            "image_size_bytes",
            "image_mtime_ns",
            "negative_prompt",
            "prompt",
            "reference_images",
        )
        if key in record
    }
