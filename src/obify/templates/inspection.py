from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from obify.core.settings import Settings
from obify.templates.models import TemplatePackage


class TemplateInspectionError(RuntimeError):
    """Raised when AE project inspection cannot run or returns invalid output."""


@dataclass(frozen=True)
class TemplateInspectionResult:
    inspection_path: Path
    layer_index_path: Path
    dry_run: bool


def inspect_template_package(
    package: TemplatePackage,
    *,
    settings: Settings,
    dry_run: bool = False,
    force: bool = False,
) -> TemplateInspectionResult:
    cache_dir = package.root / "cache"
    inspection_path = cache_dir / "inspection.json"
    layer_index_path = cache_dir / "layer-index.json"
    if not force and inspection_path.exists() and layer_index_path.exists():
        cached_dry_run = _inspection_cache_is_dry_run(inspection_path)
        if dry_run or not cached_dry_run:
            return TemplateInspectionResult(
                inspection_path=inspection_path,
                layer_index_path=layer_index_path,
                dry_run=cached_dry_run,
            )

    cache_dir.mkdir(parents=True, exist_ok=True)
    if dry_run:
        inspection = _dry_run_inspection(package)
        layer_index = build_layer_index(inspection)
        _write_json(inspection_path, inspection)
        _write_json(layer_index_path, layer_index)
        return TemplateInspectionResult(
            inspection_path=inspection_path,
            layer_index_path=layer_index_path,
            dry_run=True,
        )

    ae_exe = _resolve_after_effects_exe(settings)
    script_path = cache_dir / "inspect-template.jsx"
    script_path.write_text(
        inspection_extendscript(
            project_path=package.ae_project_path,
            output_path=inspection_path,
            manifest_id=package.id,
        ),
        encoding="utf-8",
    )
    command = [ae_exe, "-r", str(script_path)]
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=300)
    except FileNotFoundError as exc:
        raise TemplateInspectionError(
            "After Effects executable was not found. Set after_effects.app_exe in settings "
            "or run `obify ae template inspect --dry-run`."
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise TemplateInspectionError("After Effects inspection timed out") from exc

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise TemplateInspectionError(
            "After Effects inspection failed"
            + (f": {detail}" if detail else ". Confirm AE is installed and scripting is enabled.")
        )
    if not inspection_path.exists():
        raise TemplateInspectionError(
            "After Effects did not write inspection.json. Confirm AE scripting is enabled."
        )

    try:
        inspection = json.loads(inspection_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise TemplateInspectionError(f"invalid inspection JSON: {inspection_path}") from exc
    _write_json(layer_index_path, build_layer_index(inspection))
    return TemplateInspectionResult(
        inspection_path=inspection_path,
        layer_index_path=layer_index_path,
        dry_run=False,
    )


def build_layer_index(inspection: dict[str, Any]) -> dict[str, Any]:
    comps = inspection.get("compositions") or []
    by_comp: dict[str, list[dict[str, Any]]] = {}
    text_layers: list[dict[str, Any]] = []
    media_layers: list[dict[str, Any]] = []
    precomp_layers: list[dict[str, Any]] = []
    expression_layers: list[dict[str, Any]] = []
    missing_footage: list[dict[str, Any]] = []

    for comp in comps:
        comp_name = str(comp.get("name") or "")
        layers = comp.get("layers") or []
        by_comp[comp_name] = []
        for layer in layers:
            entry = {
                "comp": comp_name,
                "index": layer.get("index"),
                "name": layer.get("name"),
                "type": layer.get("type"),
                "source": layer.get("source"),
            }
            by_comp[comp_name].append(entry)
            layer_type = layer.get("type")
            if layer_type == "text":
                text_layers.append(entry)
            elif layer_type in {"footage", "solid", "placeholder"}:
                media_layers.append(entry)
            elif layer_type == "precomp":
                precomp_layers.append(entry)
            if layer.get("has_expressions"):
                expression_layers.append(entry)
            if layer.get("missing_footage"):
                missing_footage.append(entry)

    return {
        "version": 1,
        "template_id": inspection.get("template_id"),
        "by_comp": by_comp,
        "text_layers": text_layers,
        "media_layers": media_layers,
        "precomp_layers": precomp_layers,
        "expression_layers": expression_layers,
        "missing_footage": missing_footage,
    }


def inspection_extendscript(
    *,
    project_path: Path,
    output_path: Path,
    manifest_id: str,
) -> str:
    project_json = json.dumps(str(project_path))
    output_json = json.dumps(str(output_path))
    manifest_json = json.dumps(manifest_id)
    return f"""// Generated by Obify. Inspect an After Effects project and write JSON.
(function () {{
  function esc(s) {{
    return String(s).replace(/\\\\/g, "\\\\\\\\").replace(/"/g, '\\\\"').replace(/\\r/g, "\\\\r").replace(/\\n/g, "\\\\n");
  }}
  function q(s) {{ return '"' + esc(s) + '"'; }}
  function layerType(layer) {{
    try {{
      if (layer.property("Source Text") !== null) return "text";
      if (layer.source && layer.source instanceof CompItem) return "precomp";
      if (layer.source && layer.source instanceof FootageItem) {{
        if (layer.source.mainSource && layer.source.mainSource.color) return "solid";
        return "footage";
      }}
    }} catch (e) {{}}
    return "unknown";
  }}
  function hasExpressions(prop) {{
    try {{
      if (prop.canSetExpression && prop.expressionEnabled) return true;
      if (prop.numProperties) {{
        for (var i = 1; i <= prop.numProperties; i++) {{
          if (hasExpressions(prop.property(i))) return true;
        }}
      }}
    }} catch (e) {{}}
    return false;
  }}
  function layerJson(layer) {{
    var source = "";
    var missing = false;
    try {{
      if (layer.source) {{
        source = layer.source.name;
        if (layer.source instanceof FootageItem && layer.source.footageMissing) missing = true;
      }}
    }} catch (e) {{}}
    return "{{" +
      "\\"index\\":" + layer.index + "," +
      "\\"name\\":" + q(layer.name) + "," +
      "\\"type\\":" + q(layerType(layer)) + "," +
      "\\"source\\":" + q(source) + "," +
      "\\"enabled\\":" + (layer.enabled ? "true" : "false") + "," +
      "\\"has_expressions\\":" + (hasExpressions(layer) ? "true" : "false") + "," +
      "\\"missing_footage\\":" + (missing ? "true" : "false") +
    "}}";
  }}
  function compJson(comp) {{
    var layers = [];
    for (var i = 1; i <= comp.numLayers; i++) layers.push(layerJson(comp.layer(i)));
    return "{{" +
      "\\"name\\":" + q(comp.name) + "," +
      "\\"width\\":" + comp.width + "," +
      "\\"height\\":" + comp.height + "," +
      "\\"duration_sec\\":" + comp.duration + "," +
      "\\"framerate\\":" + comp.frameRate + "," +
      "\\"layers\\":[" + layers.join(",") + "]" +
    "}}";
  }}
  var projectFile = new File({project_json});
  var outputFile = new File({output_json});
  app.open(projectFile);
  var comps = [];
  var missing = [];
  for (var i = 1; i <= app.project.numItems; i++) {{
    var item = app.project.item(i);
    if (item instanceof CompItem) comps.push(compJson(item));
    if (item instanceof FootageItem && item.footageMissing) missing.push(q(item.name));
  }}
  var payload = "{{" +
    "\\"version\\":1," +
    "\\"template_id\\":" + {manifest_json!r} + "," +
    "\\"project_path\\":" + q(projectFile.fsName) + "," +
    "\\"status\\":" + q("inspected") + "," +
    "\\"compositions\\":[" + comps.join(",") + "]," +
    "\\"missing_footage\\":[" + missing.join(",") + "]" +
  "}}";
  outputFile.parent.create();
  outputFile.open("w");
  outputFile.write(payload);
  outputFile.close();
}}());
"""


def _dry_run_inspection(package: TemplatePackage) -> dict[str, Any]:
    return {
        "version": 1,
        "template_id": package.id,
        "project_path": str(package.ae_project_path),
        "entry_comp": package.manifest.entry_comp,
        "status": "dry_run",
        "compositions": [],
        "declared_slots": [
            {
                "id": slot.id,
                "kind": slot.kind,
                "layer": slot.layer,
                "comp": slot.comp,
                "required": slot.required,
            }
            for slot in package.manifest.slots
        ],
        "missing_footage": [],
        "warnings": [
            "Dry run validated the template package only; no After Effects project was opened."
        ],
    }


def _resolve_after_effects_exe(settings: Settings) -> str:
    configured = settings.after_effects.app_exe
    if configured:
        path = Path(configured)
        if path.exists():
            return str(path)
        raise TemplateInspectionError(f"after_effects.app_exe does not exist: {configured}")
    discovered = shutil.which("AfterFX") or shutil.which("AfterFX.exe")
    if discovered:
        return discovered
    raise TemplateInspectionError(
        "After Effects executable was not found. Set after_effects.app_exe in settings "
        "or run `obify ae template inspect --dry-run`."
    )


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _inspection_cache_is_dry_run(path: Path) -> bool:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return data.get("status") == "dry_run"
