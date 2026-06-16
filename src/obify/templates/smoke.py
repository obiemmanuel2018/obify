from __future__ import annotations

import base64
import importlib.util
import json
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from obify.core.settings import Settings
from obify.templates.mapping import TemplateMapping, validate_template_mapping
from obify.templates.models import TemplatePackage


class TemplateSmokeError(RuntimeError):
    """Raised when a template smoke config or render cannot be produced."""


@dataclass(frozen=True)
class TemplateSmokeResult:
    config_path: Path
    output_path: Path
    report_path: Path
    status: str
    executed: bool
    passed: bool


def smoke_template_package(
    package: TemplatePackage,
    *,
    settings: Settings,
    execute: bool = False,
    force: bool = False,
) -> TemplateSmokeResult:
    del settings
    mapping_report = validate_template_mapping(package)
    if not mapping_report.ok or mapping_report.mapping is None:
        errors = "; ".join(issue.message for issue in mapping_report.errors)
        raise TemplateSmokeError(
            "template mapping is not valid"
            + (f": {errors}" if errors else ". Run `obify ae template map validate`.")
        )

    smoke_dir = package.root / "cache" / "smoke"
    smoke_dir.mkdir(parents=True, exist_ok=True)
    output_path = smoke_dir / "smoke-render.mp4"
    config_path = smoke_dir / "smoke-config.json"
    report_path = smoke_dir / "smoke-report.json"
    placeholder_image = smoke_dir / "placeholder.png"
    silent_audio = smoke_dir / "silent.wav"
    _write_placeholder_png(placeholder_image)
    _write_silent_wav(silent_audio)
    config = _smoke_config(
        package,
        mapping=mapping_report.mapping,
        output_path=output_path,
        placeholder_image=placeholder_image,
        silent_audio=silent_audio,
    )
    if force or not config_path.exists():
        _write_json(config_path, config)

    status = "prepared"
    passed = False
    errors: list[str] = []
    if execute:
        try:
            _execute_after_effects_automation(config_path)
            _verify_smoke_output(output_path)
            status = "passed"
            passed = True
        except Exception as exc:
            status = "failed"
            errors.append(str(exc))

    report = {
        "version": 1,
        "template_id": package.id,
        "status": status,
        "executed": execute,
        "passed": passed,
        "config_path": str(config_path),
        "output_path": str(output_path),
        "errors": errors,
    }
    _write_json(report_path, report)
    return TemplateSmokeResult(
        config_path=config_path,
        output_path=output_path,
        report_path=report_path,
        status=status,
        executed=execute,
        passed=passed,
    )


def smoke_passed(package: TemplatePackage) -> bool:
    report_path = package.root / "cache" / "smoke" / "smoke-report.json"
    if not report_path.exists():
        return False
    try:
        data = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return data.get("passed") is True


def assert_smoke_passed_if_required(package: TemplatePackage, *, settings: Settings) -> None:
    if not settings.after_effects.require_smoke_render:
        return
    if not smoke_passed(package):
        raise TemplateSmokeError(
            f"template {package.id!r} has not passed smoke rendering; "
            "run `obify ae template smoke <template> --execute`"
        )


def _smoke_config(
    package: TemplatePackage,
    *,
    mapping: TemplateMapping,
    output_path: Path,
    placeholder_image: Path,
    silent_audio: Path,
) -> dict[str, Any]:
    return {
        "version": 1,
        "renderer": "after_effects_smoke",
        "template": {
            "id": package.id,
            "root": str(package.root),
            "ae_project": str(package.ae_project_path),
            "entry_comp": package.manifest.entry_comp,
            "render_mode": package.manifest.render_mode,
        },
        "mapping": {
            "render_comp": mapping.render_comp,
            "render_comp_pattern": mapping.render_comp_pattern,
            "duration_behavior": mapping.duration_behavior,
        },
        "output": {
            "path": str(output_path),
            "width": 1920,
            "height": 1080,
            "framerate": 30,
            "duration_sec": 3.0,
        },
        "replacements": [
            {
                "slot_id": slot.slot_id,
                "kind": slot.kind,
                "comp": slot.comp,
                "layer": slot.layer,
                "layer_path": slot.layer_path,
                "value": _smoke_value(slot.kind, placeholder_image, silent_audio),
            }
            for slot in mapping.slots
        ],
    }


def _smoke_value(kind: str, placeholder_image: Path, silent_audio: Path) -> str:
    if kind == "text":
        return "OBIFY SMOKE TEST"
    if kind in {"image", "video"}:
        return str(placeholder_image)
    if kind == "audio":
        return str(silent_audio)
    if kind == "color":
        return "#ffffff"
    return ""


def _execute_after_effects_automation(config_path: Path) -> None:
    if importlib.util.find_spec("ae_automation") is None:
        raise TemplateSmokeError(
            "`after-effects-automation` is not installed. Install with "
            "`pip install -e .[after-effects]`."
        )
    from ae_automation import Client  # type: ignore[import-not-found]

    client = Client()
    client.startBot(str(config_path))


def _verify_smoke_output(output_path: Path) -> None:
    if not output_path.exists():
        raise TemplateSmokeError(f"smoke render output missing: {output_path}")
    if output_path.stat().st_size <= 0:
        raise TemplateSmokeError(f"smoke render output is empty: {output_path}")
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(output_path)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if result.returncode != 0:
        raise TemplateSmokeError(result.stderr.strip() or "ffprobe failed for smoke render")


def _write_placeholder_png(path: Path) -> None:
    if path.exists():
        return
    data = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
    )
    path.write_bytes(data)


def _write_silent_wav(path: Path) -> None:
    if path.exists():
        return
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(48000)
        wav.writeframes(b"\x00\x00" * 48000)


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
