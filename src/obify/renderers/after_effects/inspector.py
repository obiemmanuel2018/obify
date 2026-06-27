"""After Effects project inspection bridge for binary .aep templates."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class AfterEffectsInspectionError(RuntimeError):
    """Raised when After Effects cannot inspect a project."""


@dataclass(frozen=True)
class AfterEffectsInspectionResult:
    project_path: Path
    script_path: Path
    output_path: Path
    data: dict[str, Any]
    stdout: str = ""
    stderr: str = ""


def inspect_after_effects_project(
    project_path: Path,
    *,
    output_dir: Path,
    app_path: Path | str | None = None,
    timeout_sec: int = 180,
) -> AfterEffectsInspectionResult:
    """Open a binary AE project through After Effects and export structure JSON."""

    project_path = project_path.resolve()
    if not project_path.exists():
        raise AfterEffectsInspectionError(f"AE project does not exist: {project_path}")
    app = resolve_after_effects_app(app_path)
    if app is None:
        raise AfterEffectsInspectionError(
            "After Effects app path is not configured. Set after_effects.app_exe or pass --ae-app."
        )
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    script_path = output_dir / "inspect-after-effects-template.jsx"
    output_path = output_dir / "after-effects-inspection.json"
    script_path.write_text(_inspection_jsx(project_path=project_path, output_path=output_path), encoding="utf-8")

    command = [str(app), "-r", str(script_path)]
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout_sec, check=False)
    except subprocess.TimeoutExpired as exc:
        raise AfterEffectsInspectionError(
            f"After Effects inspection timed out after {timeout_sec}s. Close AE dialogs and try again."
        ) from exc
    if not output_path.exists():
        message = (completed.stderr or completed.stdout or "").strip()
        detail = f" Details: {message}" if message else ""
        raise AfterEffectsInspectionError(f"After Effects did not write inspection JSON.{detail}")

    try:
        data = json.loads(output_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise AfterEffectsInspectionError(f"After Effects wrote invalid inspection JSON: {output_path}") from exc
    errors = data.get("errors")
    if isinstance(errors, list) and errors:
        raise AfterEffectsInspectionError("; ".join(str(error) for error in errors if error))
    return AfterEffectsInspectionResult(
        project_path=project_path,
        script_path=script_path,
        output_path=output_path,
        data=data,
        stdout=completed.stdout,
        stderr=completed.stderr,
    )


def resolve_after_effects_app(app_path: Path | str | None) -> Path | None:
    """Resolve an After Effects executable from a file path or install directory."""

    if app_path is None:
        return None
    path = Path(app_path).expanduser()
    candidates: list[Path]
    if path.is_dir():
        candidates = [
            path / "Support Files" / "AfterFX.com",
            path / "Support Files" / "AfterFX.exe",
            path / "AfterFX.com",
            path / "AfterFX.exe",
        ]
        for child in path.iterdir():
            if child.is_dir():
                candidates.extend(
                    [
                        child / "Support Files" / "AfterFX.com",
                        child / "Support Files" / "AfterFX.exe",
                    ]
                )
    else:
        candidates = [path]
    for candidate in candidates:
        if candidate.exists() and candidate.is_file():
            return candidate
    return None


def _inspection_jsx(*, project_path: Path, output_path: Path) -> str:
    project = _jsx_string(project_path)
    output = _jsx_string(output_path)
    return f"""
(function () {{
    var projectPath = {project};
    var outputPath = {output};
    var result = {{
        projectPath: projectPath,
        compositions: [],
        missingFootage: [],
        errors: []
    }};

    function jsonEscape(value) {{
        if (value === null || value === undefined) {{
            return "";
        }}
        return String(value);
    }}

    function quoteJson(value) {{
        var text = String(value === null || value === undefined ? "" : value);
        var quote = String.fromCharCode(34);
        var slash = String.fromCharCode(92);
        text = text.split(slash).join(slash + slash);
        text = text.split(quote).join(slash + quote);
        text = text.split(String.fromCharCode(13)).join(slash + "r");
        text = text.split(String.fromCharCode(10)).join(slash + "n");
        text = text.split(String.fromCharCode(9)).join(slash + "t");
        return quote + text + quote;
    }}

    function toJson(value) {{
        var i;
        var parts = [];
        if (value === null || value === undefined) {{
            return "null";
        }}
        if (typeof value === "number" || typeof value === "boolean") {{
            return String(value);
        }}
        if (typeof value === "string") {{
            return quoteJson(value);
        }}
        if (value instanceof Array) {{
            for (i = 0; i < value.length; i++) {{
                parts.push(toJson(value[i]));
            }}
            return "[" + parts.join(",") + "]";
        }}
        if (typeof value === "object") {{
            for (var key in value) {{
                if (value.hasOwnProperty(key)) {{
                    parts.push(quoteJson(key) + ":" + toJson(value[key]));
                }}
            }}
            return "{{" + parts.join(",") + "}}";
        }}
        return quoteJson(value);
    }}

    function footageKind(source) {{
        try {{
            if (!source) {{
                return null;
            }}
            if (source instanceof CompItem) {{
                return "composition";
            }}
            if (source instanceof FootageItem) {{
                var fileName = "";
                try {{
                    fileName = source.file ? String(source.file.name).toLowerCase() : "";
                }} catch (ignoredFileName) {{}}
                if (fileName.match(/\\.(png|jpg|jpeg|webp|tif|tiff|gif|psd|ai)$/)) {{
                    return "image";
                }}
                if (fileName.match(/\\.(mp4|mov|avi|m4v|mkv|webm)$/)) {{
                    return "video";
                }}
                if (fileName.match(/\\.(wav|mp3|aiff|aif|m4a)$/)) {{
                    return "audio";
                }}
                if (source.hasVideo && !source.hasAudio) {{
                    return "image";
                }}
                if (source.hasVideo) {{
                    return "video";
                }}
                if (source.hasAudio) {{
                    return "audio";
                }}
            }}
        }} catch (ignoredKind) {{}}
        return null;
    }}

    function layerType(layer) {{
        try {{
            if (layer instanceof TextLayer) {{
                return "text";
            }}
        }} catch (ignoredTextLayer) {{}}
        try {{
            if (layer.source) {{
                var kind = footageKind(layer.source);
                if (kind) {{
                    return kind;
                }}
            }}
        }} catch (ignoredSource) {{}}
        try {{
            if (layer.hasAudio && !layer.hasVideo) {{
                return "audio";
            }}
        }} catch (ignoredAudio) {{}}
        return "unknown";
    }}

    function sourceText(layer) {{
        try {{
            var prop = layer.property("Source Text");
            if (prop) {{
                var value = prop.value;
                if (value && value.text !== undefined) {{
                    return String(value.text);
                }}
            }}
        }} catch (ignoredText) {{}}
        return null;
    }}

    function sourcePath(layer) {{
        try {{
            if (layer.source && layer.source.file) {{
                return String(layer.source.file.fsName);
            }}
        }} catch (ignoredPath) {{}}
        return null;
    }}

    function sourceName(layer) {{
        try {{
            if (layer.source) {{
                return String(layer.source.name);
            }}
        }} catch (ignoredName) {{}}
        return null;
    }}

    function writeOutput() {{
        var outFile = new File(outputPath);
        outFile.encoding = "UTF-8";
        outFile.open("w");
        outFile.write(toJson(result));
        outFile.close();
    }}

    app.beginSuppressDialogs();
    try {{
        app.open(new File(projectPath));
        var project = app.project;
        for (var i = 1; i <= project.numItems; i++) {{
            var item = project.item(i);
            if (item instanceof CompItem) {{
                var comp = {{
                    name: jsonEscape(item.name),
                    duration: item.duration,
                    frameRate: item.frameRate,
                    width: item.width,
                    height: item.height,
                    layers: []
                }};
                for (var j = 1; j <= item.numLayers; j++) {{
                    var layer = item.layer(j);
                    comp.layers.push({{
                        index: j,
                        name: jsonEscape(layer.name),
                        type: layerType(layer),
                        matchName: jsonEscape(layer.matchName),
                        sourceName: sourceName(layer),
                        sourcePath: sourcePath(layer),
                        text: sourceText(layer),
                        startTime: layer.startTime,
                        inPoint: layer.inPoint,
                        outPoint: layer.outPoint,
                        enabled: layer.enabled
                    }});
                }}
                result.compositions.push(comp);
            }} else if (item instanceof FootageItem) {{
                try {{
                    if (item.mainSource && item.mainSource.missingFootagePath) {{
                        result.missingFootage.push({{
                            name: jsonEscape(item.name),
                            path: String(item.mainSource.missingFootagePath)
                        }});
                    }}
                }} catch (ignoredMissing) {{}}
            }}
        }}
    }} catch (err) {{
        result.errors.push(String(err));
    }} finally {{
        try {{
            writeOutput();
        }} catch (writeErr) {{}}
        try {{
            app.endSuppressDialogs(false);
        }} catch (ignoredDialogs) {{}}
        try {{
            app.project.close(CloseOptions.DO_NOT_SAVE_CHANGES);
        }} catch (ignoredClose) {{}}
        try {{
            app.quit();
        }} catch (ignoredQuit) {{}}
    }}
}}());
""".strip() + "\n"


def _jsx_string(path: Path) -> str:
    value = path.as_posix()
    return json.dumps(value)
