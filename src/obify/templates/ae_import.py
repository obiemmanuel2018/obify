from __future__ import annotations

import json
import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Literal
from xml.etree import ElementTree

import yaml

from obify.domain import TemplateSlot
from obify.renderers.after_effects.inspector import AfterEffectsInspectionError, inspect_after_effects_project
from obify.templates.abstraction import TemplateSpec
from obify.templates.library_v2 import register_template_spec


AEImportStatus = Literal["ready", "needs_permission", "needs_help"]


class AEImportError(ValueError):
    """Raised when a downloaded AE template cannot be imported safely."""


class _NoopTemporaryDirectory:
    def __enter__(self) -> str:
        return ""

    def __exit__(self, exc_type: object, exc: object, tb: object) -> bool:
        return False


@dataclass(frozen=True)
class AEImportOptions:
    source: Path
    channel_dir: Path
    template_id: str | None = None
    name: str | None = None
    tags: tuple[str, ...] = ()
    force: bool = False
    dry_run: bool = False
    confirm_use: bool = False
    ae_app_path: Path | None = None
    ae_inspect_timeout_sec: int = 180
    ae_inspector: Callable[[Path, Path], dict[str, Any]] | None = None


@dataclass(frozen=True)
class AEImportResult:
    status: AEImportStatus
    template_id: str
    name: str
    package_dir: Path
    library_path: Path
    ae_project: str | None
    entry_comp: str | None
    text_layer_count: int
    media_layer_count: int
    slot_count: int
    inspection_source: str
    warnings: tuple[str, ...]
    next_action: str
    written: bool

    def to_report(self) -> dict:
        return {
            "status": self.status,
            "template_id": self.template_id,
            "name": self.name,
            "package_dir": self.package_dir.as_posix(),
            "library_path": self.library_path.as_posix(),
            "ae_project": self.ae_project,
            "entry_comp": self.entry_comp,
            "text_layer_count": self.text_layer_count,
            "media_layer_count": self.media_layer_count,
            "slot_count": self.slot_count,
            "inspection_source": self.inspection_source,
            "warnings": self.warnings,
            "next_action": self.next_action,
            "written": self.written,
        }


@dataclass(frozen=True)
class _Layer:
    name: str
    kind: str | None
    source_name: str | None = None
    source_path: str | None = None
    enabled: bool = True
    start_sec: float | None = None
    end_sec: float | None = None


@dataclass(frozen=True)
class _Composition:
    name: str
    layers: tuple[_Layer, ...]
    duration_sec: float | None = None


@dataclass(frozen=True)
class _Inspection:
    compositions: tuple[_Composition, ...]
    source: str
    warnings: tuple[str, ...] = ()

    @property
    def layers(self) -> tuple[_Layer, ...]:
        return tuple(layer for comp in self.compositions for layer in comp.layers)


def import_after_effects_template(options: AEImportOptions) -> AEImportResult:
    source = options.source.resolve()
    if not source.exists():
        raise AEImportError(f"template source does not exist: {source}")
    if not options.channel_dir.exists():
        raise AEImportError(f"channel does not exist: {options.channel_dir}")

    with tempfile.TemporaryDirectory(prefix="obify-ae-import-") as temp:
        template_id = _slug(options.template_id or source.stem)
        name = options.name or _title_from_slug(template_id)
        package_dir = options.channel_dir / "templates" / "vendor" / template_id
        library_path = options.channel_dir / "templates" / "template.library.yaml"

        if package_dir.exists() and any(package_dir.iterdir()) and not options.force and not options.dry_run:
            raise AEImportError(f"template package already exists: {package_dir}. Use --force to replace it.")

        work_dir = package_dir / "original"
        if not options.dry_run:
            if package_dir.exists() and options.force:
                shutil.rmtree(package_dir)
            _ensure_import_space(source, package_dir)
            inspection_work_dir = Path(temp) / "source"
            inspection_work_dir.mkdir(parents=True, exist_ok=True)
            _materialize_inspection_source(source, inspection_work_dir)
        elif source.is_file():
            inspection_work_dir = Path(temp) / "source"
            inspection_work_dir.mkdir(parents=True, exist_ok=True)
            _materialize_inspection_source(source, inspection_work_dir)
        else:
            inspection_work_dir = source

        inspection_projects = _find_ae_projects(inspection_work_dir)
        if not inspection_projects:
            raise AEImportError("no .aep or .aepx project file was found in the template.")

        inspection_project = _select_ae_project(inspection_projects, template_id=template_id)
        inspection_dir = package_dir / "inspection" if not options.dry_run else Path(temp) / "inspection"
        inspection = _inspect_project(
            inspection_project,
            output_dir=inspection_dir,
            ae_app_path=options.ae_app_path,
            timeout_sec=options.ae_inspect_timeout_sec,
            inspector=options.ae_inspector,
            ignore_missing_footage=not options.dry_run,
        )
        if not options.dry_run:
            work_dir.mkdir(parents=True, exist_ok=True)
            _materialize_source(source, work_dir)
            ae_project = _final_project_path(
                work_dir=work_dir,
                inspection_work_dir=inspection_work_dir,
                inspection_project=inspection_project,
                template_id=template_id,
            )
        else:
            ae_project = inspection_project
        entry_comp = _select_entry_comp(inspection, ae_project=inspection_project)
        slots = _slots_from_inspection(inspection, entry_comp=entry_comp)
        warnings = _warnings_for_import(ae_project=inspection_project, inspection=inspection, slots=slots)
        status = _status_for_import(slots=slots, confirm_use=options.confirm_use)
        supports_scene = status == "ready"

        if not options.dry_run:
            _write_manifest(
                package_dir,
                template_id=template_id,
                name=name,
                ae_project=_relative(package_dir, ae_project),
                entry_comp=entry_comp,
                confirm_use=options.confirm_use,
                source=source,
                slots=slots,
            )
            if slots:
                _write_mapping(package_dir, template_id=template_id, render_comp=entry_comp, slots=slots)
            _write_footage_relink_script(package_dir)
            _write_package_readme(package_dir, result_status=status)
            spec = TemplateSpec(
                template_id=template_id,
                name=name,
                renderer="after_effects",
                slots=tuple(
                    TemplateSlot(
                        slot_id=slot["slot_id"],
                        kind=slot["kind"],
                        label=slot.get("label"),
                        required=True,
                        metadata=_slot_metadata(slot),
                    )
                    for slot in slots
                    if slot["kind"] in {"text", "image", "video", "audio", "color"}
                ),
                tags=_tags(options.tags, status=status),
                supports_scene=supports_scene,
                supports_episode=False,
                metadata={
                    "package_path": _relative(options.channel_dir / "templates", package_dir),
                    "import_status": status,
                    "import_source": source.as_posix(),
                    "entry_comp": entry_comp,
                    "slot_timings": _slot_timings(slots),
                    "composition_hints": _composition_hints(slots),
                    "requires_permission": status == "needs_permission",
                    "requires_help": status == "needs_help",
                    "role": _role_from_tags(options.tags),
                },
            )
            register_template_spec(library_path, spec)
            report = AEImportResult(
                status=status,
                template_id=template_id,
                name=name,
                package_dir=package_dir,
                library_path=library_path,
                ae_project=_relative(package_dir, ae_project),
                entry_comp=entry_comp,
                text_layer_count=sum(1 for slot in slots if slot["kind"] == "text"),
                media_layer_count=sum(1 for slot in slots if slot["kind"] in {"image", "video"}),
                slot_count=len(slots),
                inspection_source=inspection.source,
                warnings=tuple(warnings),
                next_action=_next_action(status, template_id=template_id),
                written=True,
            )
            (package_dir / "import-report.json").write_text(
                json.dumps(report.to_report(), indent=2, sort_keys=True, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            return report

        return AEImportResult(
            status=status,
            template_id=template_id,
            name=name,
            package_dir=package_dir,
            library_path=library_path,
            ae_project=ae_project.as_posix(),
            entry_comp=entry_comp,
            text_layer_count=sum(1 for slot in slots if slot["kind"] == "text"),
            media_layer_count=sum(1 for slot in slots if slot["kind"] in {"image", "video"}),
            slot_count=len(slots),
            inspection_source=inspection.source,
            warnings=tuple(warnings),
            next_action=_next_action(status, template_id=template_id),
            written=False,
        )


def approve_imported_after_effects_template(*, channel_dir: Path, template_id: str) -> AEImportResult:
    template_id = _slug(template_id)
    package_dir = channel_dir / "templates" / "vendor" / template_id
    manifest_path = package_dir / "template.obify.yaml"
    mapping_path = package_dir / "template.mapping.yaml"
    if not manifest_path.exists():
        raise AEImportError(f"imported template package is missing: {package_dir}")
    raw = yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise AEImportError(f"invalid template manifest: {manifest_path}")
    trust = raw.get("trust") if isinstance(raw.get("trust"), dict) else {}
    raw["trust"] = {**trust, "reviewed": True, "license_confirmed": True}
    manifest_path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")

    slots = _mapping_slots(mapping_path)
    if not slots:
        raise AEImportError("template still needs help: no usable template.mapping.yaml slots were found.")

    library_path = channel_dir / "templates" / "template.library.yaml"
    spec = TemplateSpec(
        template_id=template_id,
        name=str(raw.get("name") or _title_from_slug(template_id)),
        renderer="after_effects",
        slots=tuple(
            TemplateSlot(
                slot_id=slot["slot_id"],
                kind=slot["kind"],
                label=slot.get("label"),
                required=True,
                metadata=_slot_metadata(slot),
            )
            for slot in slots
            if slot["kind"] in {"text", "image", "video", "audio", "color"}
        ),
        tags=("after-effects", "imported", "ready"),
        supports_scene=True,
        supports_episode=False,
        metadata={
            "package_path": _relative(channel_dir / "templates", package_dir),
            "import_status": "ready",
            "requires_permission": False,
            "requires_help": False,
            "entry_comp": raw.get("entry_comp"),
            "slot_timings": _slot_timings(slots),
            "composition_hints": _composition_hints(slots),
        },
    )
    register_template_spec(library_path, spec)
    result = AEImportResult(
        status="ready",
        template_id=template_id,
        name=spec.name,
        package_dir=package_dir,
        library_path=library_path,
        ae_project=raw.get("ae_project"),
        entry_comp=raw.get("entry_comp"),
        text_layer_count=sum(1 for slot in slots if slot["kind"] == "text"),
        media_layer_count=sum(1 for slot in slots if slot["kind"] in {"image", "video"}),
        slot_count=len(slots),
        inspection_source="approved_mapping",
        warnings=(),
        next_action=f"Run: obify produce <episode> --production-mode hybrid",
        written=True,
    )
    (package_dir / "import-report.json").write_text(
        json.dumps(result.to_report(), indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return result


def _materialize_source(source: Path, destination: Path) -> None:
    if source.is_dir():
        _copy_directory_contents(source, destination)
        return
    if source.suffix.lower() != ".zip":
        raise AEImportError("template source must be a .zip file or extracted folder")
    _extract_zip_safely(source, destination)


def _ensure_import_space(source: Path, destination: Path) -> None:
    required = _source_uncompressed_size(source)
    if required <= 0:
        return
    target_root = _nearest_existing_parent(destination)
    free = shutil.disk_usage(target_root).free
    required_with_buffer = int(required * 1.1)
    if free < required_with_buffer:
        raise AEImportError(
            "not enough free disk space to import this template. "
            f"Need about {_format_bytes(required_with_buffer)} on {target_root.anchor or target_root}, "
            f"but only {_format_bytes(free)} is available. "
            "Free space or move the Obify content root/templates folder to a larger drive."
        )


def _source_uncompressed_size(source: Path) -> int:
    if source.is_dir():
        return sum(path.stat().st_size for path in source.rglob("*") if path.is_file())
    if source.suffix.lower() != ".zip":
        return source.stat().st_size
    with zipfile.ZipFile(source) as archive:
        return sum(info.file_size for info in archive.infolist() if not info.is_dir())


def _nearest_existing_parent(path: Path) -> Path:
    current = path.resolve()
    for candidate in (current, *current.parents):
        if candidate.exists():
            return candidate
    return path.resolve().anchor and Path(path.resolve().anchor) or Path.cwd()


def _format_bytes(value: int) -> str:
    amount = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if amount < 1024 or unit == "TB":
            return f"{amount:.1f} {unit}" if unit != "B" else f"{int(amount)} B"
        amount /= 1024
    return f"{amount:.1f} TB"


def _materialize_inspection_source(source: Path, destination: Path) -> None:
    if source.is_dir():
        _copy_ae_project_files(source, destination)
        return
    if source.suffix.lower() != ".zip":
        raise AEImportError("template source must be a .zip file or extracted folder")
    _extract_zip_ae_projects_safely(source, destination)


def _copy_directory_contents(source: Path, destination: Path) -> None:
    for item in source.iterdir():
        target = destination / item.name
        if item.is_dir():
            shutil.copytree(item, target, dirs_exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)


def _copy_ae_project_files(source: Path, destination: Path) -> None:
    for item in source.rglob("*"):
        if item.is_file() and item.suffix.lower() in {".aep", ".aepx"}:
            target = destination / item.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)


def _extract_zip_safely(source: Path, destination: Path) -> None:
    destination = destination.resolve()
    with zipfile.ZipFile(source) as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            target = (destination / info.filename).resolve()
            if destination not in target.parents and target != destination:
                raise AEImportError(f"unsafe zip member path: {info.filename}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)


def _extract_zip_ae_projects_safely(source: Path, destination: Path) -> None:
    destination = destination.resolve()
    found = False
    with zipfile.ZipFile(source) as archive:
        for info in archive.infolist():
            if info.is_dir() or Path(info.filename).suffix.lower() not in {".aep", ".aepx"}:
                continue
            target = (destination / info.filename).resolve()
            if destination not in target.parents and target != destination:
                raise AEImportError(f"unsafe zip member path: {info.filename}")
            found = True
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
    if not found:
        raise AEImportError("no .aep or .aepx project file was found in the template.")


def _find_ae_projects(root: Path) -> tuple[Path, ...]:
    return tuple(
        sorted(
            (
                path
                for suffix in ("*.aepx", "*.aep")
                for path in root.rglob(suffix)
                if path.is_file()
            ),
            key=lambda path: (0 if path.suffix.lower() == ".aepx" else 1, len(path.parts), path.name.lower()),
        )
    )


def _final_project_path(*, work_dir: Path, inspection_work_dir: Path, inspection_project: Path, template_id: str) -> Path:
    try:
        relative = inspection_project.resolve().relative_to(inspection_work_dir.resolve())
        candidate = work_dir / relative
        if candidate.exists():
            return candidate
    except ValueError:
        pass
    candidates = _find_ae_projects(work_dir)
    if not candidates:
        raise AEImportError("full template import did not contain the inspected .aep/.aepx project.")
    return _select_ae_project(candidates, template_id=template_id)


def _select_ae_project(candidates: tuple[Path, ...], *, template_id: str) -> Path:
    words = set(_tokens(template_id)) | {"main", "render", "final", "project", "template"}

    def score(path: Path) -> tuple[int, int, str]:
        text = " ".join(part.lower() for part in path.parts)
        hits = sum(1 for word in words if word in text)
        aepx_bonus = 5 if path.suffix.lower() == ".aepx" else 0
        return (hits + aepx_bonus, -len(path.parts), path.name.lower())

    return max(candidates, key=score)


def _inspect_project(
    path: Path,
    *,
    output_dir: Path,
    ae_app_path: Path | None,
    timeout_sec: int,
    inspector: Callable[[Path, Path], dict[str, Any]] | None,
    ignore_missing_footage: bool,
) -> _Inspection:
    if path.suffix.lower() != ".aepx":
        if inspector is not None:
            try:
                data = inspector(path, output_dir)
                _write_inspection_json(output_dir, data)
                return _inspection_from_ae_json(
                    data,
                    source="after_effects_script",
                    include_missing_footage_warning=not ignore_missing_footage,
                )
            except Exception as exc:  # pragma: no cover - defensive plugin boundary
                return _Inspection(
                    compositions=(),
                    source="binary_aep",
                    warnings=(f"After Effects inspection failed: {exc}",),
                )
        if ae_app_path is None:
            return _Inspection(
                compositions=(),
                source="binary_aep",
                warnings=("After Effects app path is not configured, so binary .aep layer inspection was skipped.",),
            )
        try:
            result = inspect_after_effects_project(
                path,
                output_dir=output_dir,
                app_path=ae_app_path,
                timeout_sec=timeout_sec,
            )
        except AfterEffectsInspectionError as exc:
            return _Inspection(compositions=(), source="binary_aep", warnings=(str(exc),))
        return _inspection_from_ae_json(
            result.data,
            source="after_effects_script",
            include_missing_footage_warning=not ignore_missing_footage,
        )
    try:
        root = ElementTree.fromstring(path.read_text(encoding="utf-8", errors="ignore"))
    except ElementTree.ParseError:
        return _inspect_aepx_by_regex(path)
    comps: list[_Composition] = []
    for element in root.iter():
        tag = _tag_name(element)
        if "comp" not in tag and "composition" not in tag:
            continue
        comp_name = _attr(element, "name", "Name", "displayName")
        if not comp_name:
            continue
        layers = tuple(_layer_from_element(child) for child in element.iter() if _is_layer_element(child))
        layers = tuple(layer for layer in layers if layer is not None)
        if layers:
            comps.append(_Composition(name=comp_name, layers=layers, duration_sec=_float_attr(element, "duration")))
    if comps:
        return _Inspection(compositions=tuple(comps), source="aepx_xml")
    return _inspect_aepx_by_regex(path)


def _write_inspection_json(output_dir: Path, data: dict[str, Any]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "after-effects-inspection.json").write_text(
        json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _inspection_from_ae_json(
    data: dict[str, Any],
    *,
    source: str,
    include_missing_footage_warning: bool,
) -> _Inspection:
    raw_comps = data.get("compositions")
    if not isinstance(raw_comps, list):
        return _Inspection(compositions=(), source=source, warnings=("After Effects inspection JSON has no compositions.",))
    comps: list[_Composition] = []
    for raw_comp in raw_comps:
        if not isinstance(raw_comp, dict):
            continue
        comp_name = str(raw_comp.get("name") or "").strip()
        if not comp_name:
            continue
        raw_layers = raw_comp.get("layers")
        if not isinstance(raw_layers, list):
            raw_layers = []
        layers = tuple(
            layer
            for layer in (_layer_from_ae_json(item) for item in raw_layers if isinstance(item, dict))
            if layer is not None
        )
        comps.append(
            _Composition(
                name=comp_name,
                layers=layers,
                duration_sec=_float_value(raw_comp.get("duration")),
            )
        )
    warnings: list[str] = []
    missing = data.get("missingFootage")
    if include_missing_footage_warning and isinstance(missing, list) and missing:
        warnings.append(f"After Effects reported {len(missing)} missing footage item(s).")
    return _Inspection(compositions=tuple(comps), source=source, warnings=tuple(warnings))


def _layer_from_ae_json(raw: dict[str, Any]) -> _Layer | None:
    name = str(raw.get("name") or "").strip()
    if not name:
        return None
    raw_kind = str(raw.get("type") or "").strip().lower()
    kind = raw_kind if raw_kind in {"text", "image", "video", "audio", "color", "composition"} else None
    if kind is None:
        layer_type = " ".join(
            str(raw.get(key) or "")
            for key in ("type", "matchName", "sourceName", "sourcePath", "text")
            if raw.get(key) is not None
        )
        kind = _classify_layer(name, layer_type)
    return _Layer(
        name=name,
        kind=kind,
        source_name=_string_or_none(raw.get("sourceName")),
        source_path=_string_or_none(raw.get("sourcePath")),
        enabled=raw.get("enabled") is not False,
        start_sec=_first_float(raw, "inPoint", "startTime", "start_sec", "start"),
        end_sec=_first_float(raw, "outPoint", "endTime", "end_sec", "end"),
    )


def _inspect_aepx_by_regex(path: Path) -> _Inspection:
    text = path.read_text(encoding="utf-8", errors="ignore")
    comp_names = tuple(dict.fromkeys(re.findall(r'(?:composition|comp)[^"\']{0,24}["\']([^"\']+)["\']', text, re.I)))
    layer_names = tuple(dict.fromkeys(re.findall(r'(?:layer|name)[^"\']{0,24}["\']([^"\']+)["\']', text, re.I)))
    layers = tuple(_Layer(name=name, kind=_classify_layer(name, None)) for name in layer_names if name.strip())
    if not comp_names and layers:
        comp_names = (path.stem,)
    return _Inspection(
        compositions=tuple(_Composition(name=name, layers=layers) for name in comp_names[:1]),
        source="aepx_regex",
    )


def _is_layer_element(element: ElementTree.Element) -> bool:
    return "layer" in _tag_name(element)


def _layer_from_element(element: ElementTree.Element) -> _Layer | None:
    name = _attr(element, "name", "Name", "displayName", "layerName")
    if not name:
        return None
    layer_type = _attr(element, "type", "Type", "matchName", "layerType")
    return _Layer(
        name=name,
        kind=_classify_layer(name, layer_type),
        source_name=_attr(element, "sourceName", "source", "source_name"),
        source_path=_attr(element, "sourcePath", "source_path", "file"),
        enabled=True,
        start_sec=_float_attr(element, "inPoint") or _float_attr(element, "startTime"),
        end_sec=_float_attr(element, "outPoint") or _float_attr(element, "endTime"),
    )


def _select_entry_comp(inspection: _Inspection, *, ae_project: Path) -> str:
    if not inspection.compositions:
        return ae_project.stem
    keywords = ("render", "main", "final", "output", "comp")

    def score(comp: _Composition) -> tuple[int, int, str]:
        text = comp.name.lower()
        hits = sum(1 for keyword in keywords if keyword in text)
        return (hits, len(comp.layers), comp.name)

    return max(inspection.compositions, key=score).name


def _slots_from_inspection(inspection: _Inspection, *, entry_comp: str) -> list[dict]:
    deep_media_slots = _deep_media_slots(inspection, entry_comp=entry_comp)
    if deep_media_slots:
        text_slots = _text_slots_for_entry_comp(inspection, entry_comp=entry_comp)
        return _dedupe_slots([*text_slots, *deep_media_slots])

    comp = next((item for item in inspection.compositions if item.name == entry_comp), None)
    layers = comp.layers if comp is not None else inspection.layers
    slots: list[dict] = []
    counts: dict[str, int] = {}
    for layer in layers:
        if layer.kind not in {"text", "image", "video", "audio", "color"}:
            continue
        counts[layer.kind] = counts.get(layer.kind, 0) + 1
        slot_id = _slot_id(layer.name, kind=layer.kind, index=counts[layer.kind])
        slots.append(
            {
                "slot_id": slot_id,
                "kind": layer.kind,
                "label": layer.name,
                "comp": entry_comp,
                "layer": layer.name,
                "required": True,
                **({"start_sec": layer.start_sec} if layer.start_sec is not None else {}),
                **({"end_sec": layer.end_sec} if layer.end_sec is not None else {}),
            }
        )
    return _dedupe_slots(slots)


def _deep_media_slots(inspection: _Inspection, *, entry_comp: str) -> list[dict]:
    comps = {comp.name: comp for comp in inspection.compositions}
    entry = comps.get(entry_comp)
    if entry is None:
        return []
    reachable = _reachable_comps(entry, comps)
    candidates: list[tuple[int, str, _Layer]] = []
    for comp_name in reachable:
        comp = comps.get(comp_name)
        if comp is None or comp.name == entry_comp:
            continue
        score = _media_comp_score(comp)
        if score <= 0:
            continue
        layer = _primary_media_layer(comp)
        if layer is None:
            continue
        candidates.append((score, comp.name, layer))
    if not candidates:
        return []
    media_module_candidates = [
        item
        for item in candidates
        if re.fullmatch(r"main[_\s-]*media[_\s-]*\d+", item[1], flags=re.IGNORECASE)
        or re.fullmatch(r"media[_\s-]*\d+(?:[._-]\d+)?", item[1], flags=re.IGNORECASE)
    ]
    if media_module_candidates:
        candidates = media_module_candidates
    candidates.sort(key=lambda item: (_natural_prefix(item[1]), _natural_index(item[1]), -item[0], item[1]))
    counts: dict[str, int] = {}
    slots: list[dict] = []
    for score, comp_name, layer in candidates:
        counts["image"] = counts.get("image", 0) + 1
        slot_id = _slot_id(comp_name, kind="image", index=counts["image"])
        slots.append(
            {
                "slot_id": slot_id,
                "kind": "image",
                "label": comp_name,
                "comp": comp_name,
                "layer": layer.name,
                "required": True,
                "mapping_confidence": min(0.99, max(0.5, score / 100.0)),
                "placeholder_role": "nested_media",
                "source_name": layer.source_name,
                "source_path": layer.source_path,
                **({"start_sec": layer.start_sec} if layer.start_sec is not None else {}),
                **({"end_sec": layer.end_sec} if layer.end_sec is not None else {}),
            }
        )
    return slots


def _text_slots_for_entry_comp(inspection: _Inspection, *, entry_comp: str) -> list[dict]:
    comp = next((item for item in inspection.compositions if item.name == entry_comp), None)
    if comp is None:
        return []
    slots: list[dict] = []
    count = 0
    for layer in comp.layers:
        if layer.kind != "text" or _is_control_layer_name(layer.name):
            continue
        count += 1
        slots.append(
            {
                "slot_id": _slot_id(layer.name, kind="text", index=count),
                "kind": "text",
                "label": layer.name,
                "comp": entry_comp,
                "layer": layer.name,
                "required": True,
                **({"start_sec": layer.start_sec} if layer.start_sec is not None else {}),
                **({"end_sec": layer.end_sec} if layer.end_sec is not None else {}),
            }
        )
    return slots


def _reachable_comps(entry: _Composition, comps: dict[str, _Composition]) -> tuple[str, ...]:
    result: list[str] = []
    seen: set[str] = set()

    def visit(comp: _Composition) -> None:
        for layer in comp.layers:
            if not layer.enabled or layer.kind != "composition":
                continue
            source = layer.source_name or layer.name
            if not source or source in seen or source not in comps:
                continue
            seen.add(source)
            result.append(source)
            visit(comps[source])

    visit(entry)
    return tuple(result)


def _media_comp_score(comp: _Composition) -> int:
    text = comp.name.lower()
    score = 0
    if re.search(r"\b(main\s*)?media[_\s-]*\d+\b", text):
        score += 80
    if re.search(r"\b(scene|slide|photo|image|video|media)[_\s-]*\d+\b", text):
        score += 25
    if any(word in text for word in ("replace", "placeholder", "drop", "footage")):
        score += 25
    if _primary_media_layer(comp) is not None:
        score += 20
    if _is_control_layer_name(comp.name):
        score -= 80
    return score


def _primary_media_layer(comp: _Composition) -> _Layer | None:
    media = tuple(
        layer
        for layer in comp.layers
        if layer.enabled and layer.kind in {"image", "video"} and not _is_control_layer_name(layer.name)
    )
    if not media:
        return None
    return max(media, key=lambda layer: (_duration(layer), _media_layer_name_score(layer)))


def _media_layer_name_score(layer: _Layer) -> int:
    text = f"{layer.name} {layer.source_name or ''} {layer.source_path or ''}".lower()
    score = 0
    if any(ext in text for ext in (".mp4", ".mov", ".avi", ".png", ".jpg", ".jpeg", ".webp")):
        score += 20
    if any(word in text for word in ("placeholder", "replace", "media", "footage", "photo", "image", "video")):
        score += 15
    return score


def _duration(layer: _Layer) -> float:
    if layer.start_sec is None or layer.end_sec is None:
        return 0.0
    return max(0.0, layer.end_sec - layer.start_sec)


def _is_control_layer_name(name: str) -> bool:
    text = _slug(name)
    control_tokens = {
        "adjustment",
        "black",
        "black-in",
        "black-out",
        "bg",
        "cc",
        "control",
        "controls",
        "fade",
        "frame",
        "leak",
        "mask",
        "null",
        "solid",
        "transition",
    }
    if text in control_tokens:
        return True
    return any(
        text.startswith(f"{token}-") or text.endswith(f"-{token}")
        for token in control_tokens
        if token not in {"black", "bg", "cc"}
    )


def _natural_prefix(value: str) -> str:
    return re.sub(r"\d+", "", value).lower()


def _natural_index(value: str) -> int:
    match = re.search(r"(\d+)(?!.*\d)", value)
    return int(match.group(1)) if match else 0


def _classify_layer(name: str, layer_type: str | None) -> str | None:
    text = f"{name} {layer_type or ''}".lower()
    if "composition" in text or "compitem" in text:
        return "composition"
    if "text" in text or "title" in text or "subtitle" in text or "caption" in text or "date" in text:
        return "text"
    if any(word in text for word in ("video", "footage", "clip")):
        return "video"
    if any(word in text for word in ("image", "photo", "picture", "media", "placeholder", "replace", "drop", "logo")):
        return "image"
    if any(word in text for word in ("audio", "music", "sfx", "sound")):
        return "audio"
    if "color" in text or "colour" in text:
        return "color"
    return None


def _write_manifest(
    package_dir: Path,
    *,
    template_id: str,
    name: str,
    ae_project: str,
    entry_comp: str,
    confirm_use: bool,
    source: Path,
    slots: list[dict],
) -> None:
    data = {
        "version": 1,
        "id": template_id,
        "name": name,
        "ae_project": ae_project,
        "entry_comp": entry_comp,
        "render_mode": "after_effects",
        "nexrender": {"output_ext": "mp4"},
        "slots": [
            {
                "id": slot["slot_id"],
                "kind": slot["kind"],
                "label": slot["label"],
                "required": slot["required"],
                **({"metadata": _slot_metadata(slot)} if _slot_metadata(slot) else {}),
            }
            for slot in slots
        ],
        "trust": {
            "reviewed": confirm_use,
            "license_confirmed": confirm_use,
            "source": source.as_posix(),
            "user_supplied": True,
        },
    }
    (package_dir / "template.obify.yaml").write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def _write_mapping(package_dir: Path, *, template_id: str, render_comp: str, slots: list[dict]) -> None:
    data = {
        "version": 1,
        "template_id": template_id,
        "render_comp": render_comp,
        "render_modes": ["after_effects", "hybrid"],
        "slots": [
            {
                "slot_id": slot["slot_id"],
                "kind": slot["kind"],
                "comp": slot["comp"],
                "layer": slot["layer"],
                "required": slot["required"],
            }
            for slot in slots
        ],
    }
    (package_dir / "template.mapping.yaml").write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def _slot_metadata(slot: dict) -> dict[str, Any]:
    metadata: dict[str, Any] = {}
    for key in ("comp", "layer", "start_sec", "end_sec"):
        if slot.get(key) is not None:
            metadata[key] = slot[key]
    return metadata


def _slot_timings(slots: list[dict]) -> dict[str, dict[str, float]]:
    timings: dict[str, dict[str, float]] = {}
    for slot in slots:
        slot_id = str(slot.get("slot_id") or "").strip()
        if not slot_id:
            continue
        start_sec = _float_value(slot.get("start_sec"))
        end_sec = _float_value(slot.get("end_sec"))
        if start_sec is None and end_sec is None:
            continue
        item: dict[str, float] = {}
        if start_sec is not None:
            item["start_sec"] = start_sec
        if end_sec is not None:
            item["end_sec"] = end_sec
        timings[slot_id] = item
    return timings


def _write_package_readme(package_dir: Path, *, result_status: AEImportStatus) -> None:
    (package_dir / "README.md").write_text(
        "\n".join(
            (
                "# Imported After Effects Template",
                "",
                f"Status: `{result_status}`",
                "",
                "Obify generated this package from a downloaded After Effects template.",
                "",
                "Normal users should use `obify templates import-ae` and `obify templates approve` instead of editing these files.",
            )
        )
        + "\n",
        encoding="utf-8",
    )


def _write_footage_relink_script(package_dir: Path) -> None:
    scripts_dir = package_dir / "scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    (scripts_dir / "obify-relink-footage.jsx").write_text(
        r"""(function () {
    var packageRoot = NX.get("packageRoot");
    if (!packageRoot) {
        nexrender.log("obify footage relink skipped: packageRoot missing");
        return;
    }

    function lower(value) {
        return String(value || "").toLowerCase();
    }

    function extension(value) {
        var text = lower(value);
        var index = text.lastIndexOf(".");
        return index >= 0 ? text.substring(index + 1) : "";
    }

    function canImport(file) {
        var supported = {
            "aif": true,
            "aiff": true,
            "ai": true,
            "avi": true,
            "jpeg": true,
            "jpg": true,
            "m4a": true,
            "mov": true,
            "mp3": true,
            "mp4": true,
            "mpeg": true,
            "mpg": true,
            "png": true,
            "psd": true,
            "wav": true,
            "webp": true
        };
        return supported[extension(file.name)] === true;
    }

    function isSampleMediaPath(value) {
        var text = lower(value).replace(/\\/g, "/");
        return text.indexOf("/videos/") >= 0 || text.indexOf("/sample/") >= 0 || text.indexOf("/samples/") >= 0;
    }

    function addFiles(folder, byName) {
        var entries = folder.getFiles();
        for (var i = 0; i < entries.length; i += 1) {
            var entry = entries[i];
            if (entry instanceof Folder) {
                addFiles(entry, byName);
            } else if (entry instanceof File && canImport(entry)) {
                byName[lower(entry.name)] = entry.fsName;
            }
        }
    }

    var root = new Folder(packageRoot);
    if (!root.exists) {
        nexrender.log("obify footage relink skipped: package root does not exist: " + packageRoot);
        return;
    }

    var filesByName = {};
    addFiles(root, filesByName);

    var relinked = 0;
    var unresolved = 0;
    for (var i = 1; i <= app.project.numItems; i += 1) {
        var item = app.project.item(i);
        if (!(item instanceof FootageItem) || !item.file) {
            continue;
        }
        if (item.file.exists) {
            continue;
        }
        if (isSampleMediaPath(item.file.fsName) || isSampleMediaPath(item.file.fullName)) {
            unresolved += 1;
            continue;
        }

        var replacement = filesByName[lower(item.file.name)] || filesByName[lower(item.name)];
        if (!replacement) {
            unresolved += 1;
            continue;
        }

        try {
            item.replace(new File(replacement));
            relinked += 1;
        } catch (error) {
            unresolved += 1;
            nexrender.log("obify footage relink skipped item: " + item.name + " (" + error.toString() + ")");
        }
    }

    nexrender.log("obify footage relink: relinked=" + relinked + " unresolved=" + unresolved);
})();""",
        encoding="utf-8",
    )


def _mapping_slots(mapping_path: Path) -> list[dict]:
    if not mapping_path.exists():
        return []
    raw = yaml.safe_load(mapping_path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        return []
    slots = raw.get("slots")
    if not isinstance(slots, list):
        return []
    return [slot for slot in slots if isinstance(slot, dict) and slot.get("slot_id") and slot.get("kind")]


def _warnings_for_import(*, ae_project: Path, inspection: _Inspection, slots: list[dict]) -> list[str]:
    warnings: list[str] = list(inspection.warnings)
    if ae_project.suffix.lower() == ".aep" and inspection.source == "binary_aep":
        warnings.append("Binary .aep project imported; exact layer inspection requires an After Effects inspection pass.")
    if not inspection.compositions:
        warnings.append("No composition/layer data could be inspected automatically.")
    if not slots:
        warnings.append("No fillable text/image/video slots were detected.")
    return warnings


def _status_for_import(*, slots: list[dict], confirm_use: bool) -> AEImportStatus:
    if not slots:
        return "needs_help"
    return "ready" if confirm_use else "needs_permission"


def _next_action(status: AEImportStatus, *, template_id: str) -> str:
    if status == "ready":
        return "Run: obify produce <episode> --production-mode hybrid"
    if status == "needs_permission":
        return f"Run: obify templates approve {template_id} --channel <channel-id> --confirm-use"
    return "Use another template or wait for AE inspection/mapping support for this package."


def _tags(tags: tuple[str, ...], *, status: AEImportStatus) -> tuple[str, ...]:
    return tuple(dict.fromkeys(("after-effects", "imported", status, *tags)))


def _role_from_tags(tags: tuple[str, ...]) -> str:
    for tag in tags:
        if tag in {"opener", "lower-third", "timeline", "quote-card", "photo-card", "map", "chapter-card", "outro"}:
            return tag
    return "photo-card"


def _composition_hints(slots: list[dict]) -> tuple[str, ...]:
    if not slots:
        return ("template imported but needs slot mapping before visual generation",)
    hints = ["generate visuals that fit the detected After Effects placeholder slots"]
    if any(slot["kind"] == "text" for slot in slots):
        hints.append("avoid readable text in generated images because template text layers will carry copy")
    if any(slot["kind"] in {"image", "video"} for slot in slots):
        hints.append("keep important subjects away from likely title/lower-third overlays")
    return tuple(hints)


def _dedupe_slots(slots: list[dict]) -> list[dict]:
    seen: dict[str, int] = {}
    deduped: list[dict] = []
    for slot in slots:
        slot_id = slot["slot_id"]
        count = seen.get(slot_id, 0)
        seen[slot_id] = count + 1
        if count:
            slot = {**slot, "slot_id": f"{slot_id}_{count + 1:02d}"}
        deduped.append(slot)
    return deduped


def _slot_id(name: str, *, kind: str, index: int) -> str:
    cleaned = _slug(name)
    if cleaned in {"text", "title", "subtitle", "caption", "date", "logo"}:
        return cleaned if index == 1 else f"{cleaned}_{index:02d}"
    prefix = {"image": "image", "video": "video", "audio": "audio", "color": "color", "text": "text"}.get(kind, "slot")
    return f"{prefix}_{index:02d}" if cleaned == "layer" or len(cleaned) < 3 else cleaned


def _slug(value: str) -> str:
    normalized = re.sub(r"[^A-Za-z0-9]+", "-", value.strip().lower()).strip("-")
    return normalized or "template"


def _title_from_slug(value: str) -> str:
    return " ".join(part for part in value.replace("_", "-").split("-") if part).title() or value


def _relative(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _tokens(value: str) -> tuple[str, ...]:
    return tuple(token for token in re.split(r"[^a-z0-9]+", value.lower()) if token)


def _tag_name(element: ElementTree.Element) -> str:
    return element.tag.rsplit("}", 1)[-1].lower()


def _attr(element: ElementTree.Element, *names: str) -> str | None:
    for name in names:
        value = element.attrib.get(name)
        if value and value.strip():
            return value.strip()
    return None


def _float_attr(element: ElementTree.Element, name: str) -> float | None:
    value = element.attrib.get(name)
    return _float_value(value)


def _float_value(value: object) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _first_float(data: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        value = _float_value(data.get(key))
        if value is not None:
            return value
    return None


def _string_or_none(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None
