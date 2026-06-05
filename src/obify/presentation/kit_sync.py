from __future__ import annotations

import subprocess
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from obify.presentation.loader import load_catalog
from obify.presentation.profiles import load_format_profiles
from obify.renderers.remotion.registry_contract import load_remotion_registry_contract


class PresentationKitSyncError(ValueError):
    pass


@dataclass(frozen=True)
class PresentationKitSyncResult:
    checked_patterns: int
    catalog_changes: tuple[str, ...] = ()
    profile_changes: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    wrote_paths: tuple[Path, ...] = ()
    registry_exported: bool = False

    @property
    def changed(self) -> bool:
        return bool(self.catalog_changes or self.profile_changes)

    @property
    def ok(self) -> bool:
        return not self.warnings


@dataclass
class _SyncState:
    checked_patterns: int = 0
    catalog_changes: list[str] = field(default_factory=list)
    profile_changes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    wrote_paths: list[Path] = field(default_factory=list)


def sync_remotion_kits(
    *,
    write: bool = False,
    run_registry_export: bool = True,
    repo_root: Path | None = None,
    contract_path: Path | None = None,
    catalog_root: Path | None = None,
    profile_catalog_root: Path | None = None,
) -> PresentationKitSyncResult:
    """Align Obify presentation YAML with Remotion kit contract metadata."""

    repo_root = repo_root or _repo_root()
    if run_registry_export:
        _run_registry_export(repo_root)
    contract = load_remotion_registry_contract(contract_path)
    catalog_root = catalog_root or repo_root / "src" / "obify" / "presentation" / "catalogs"
    profile_catalog_root = (
        profile_catalog_root
        or repo_root / "src" / "obify" / "presentation" / "profile_catalogs"
    )
    state = _SyncState()
    for family_id, family in _families(contract):
        catalog_path = catalog_root / f"{family_id}.yaml"
        catalog_data = _load_yaml_mapping(catalog_path, optional=True)
        if catalog_data is None:
            state.warnings.append(
                f"Remotion family {family_id!r} has no Obify catalog at {catalog_path}"
            )
            continue
        catalog_changed = False
        for pattern_id, pattern in _patterns(family):
            state.checked_patterns += 1
            obify = pattern.get("obify")
            if not isinstance(obify, dict):
                continue
            pattern_sync = obify.get("pattern")
            if isinstance(pattern_sync, dict) and pattern_sync.get("enabled", True) is not False:
                if _sync_catalog_pattern(
                    catalog_data,
                    family_id=family_id,
                    pattern_id=pattern_id,
                    contract=pattern,
                    sync=pattern_sync,
                    write=write,
                    state=state,
                ):
                    catalog_changed = True
            _sync_profile_recommendations(
                profile_catalog_root,
                family_id=family_id,
                pattern_id=pattern_id,
                obify=obify,
                write=write,
                state=state,
            )
        if write and catalog_changed:
            _write_yaml(catalog_path, catalog_data)
            _validate_catalog(catalog_path)
            state.wrote_paths.append(catalog_path)
    return PresentationKitSyncResult(
        checked_patterns=state.checked_patterns,
        catalog_changes=tuple(state.catalog_changes),
        profile_changes=tuple(state.profile_changes),
        warnings=tuple(state.warnings),
        wrote_paths=tuple(dict.fromkeys(state.wrote_paths)),
        registry_exported=run_registry_export,
    )


def _run_registry_export(repo_root: Path) -> None:
    remotion_dir = repo_root / "remotion"
    if not remotion_dir.exists():
        raise PresentationKitSyncError(f"Remotion workspace not found: {remotion_dir}")
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if npm is None:
        raise PresentationKitSyncError("npm was not found on PATH")
    result = subprocess.run(
        [npm, "run", "registry:contract"],
        cwd=remotion_dir,
        check=False,
        text=True,
        capture_output=True,
    )
    if result.returncode != 0:
        output = "\n".join(part for part in (result.stdout, result.stderr) if part.strip())
        raise PresentationKitSyncError(
            "could not export Remotion registry contract"
            + (f":\n{output}" if output else "")
        )


def _sync_catalog_pattern(
    catalog: dict[str, Any],
    *,
    family_id: str,
    pattern_id: str,
    contract: dict[str, Any],
    sync: dict[str, Any],
    write: bool,
    state: _SyncState,
) -> bool:
    changed = False
    patterns = _list(catalog, "patterns")
    if not any(item.get("id") == pattern_id for item in patterns if isinstance(item, dict)):
        entry = _catalog_entry(pattern_id, contract=contract, sync=sync)
        message = f"catalog {family_id}: add pattern {pattern_id}"
        state.catalog_changes.append(message)
        if write:
            patterns.append(entry)
            changed = True
    families = _list(catalog, "template_families")
    family = next((item for item in families if isinstance(item, dict) and item.get("id") == family_id), None)
    if not isinstance(family, dict):
        state.warnings.append(f"catalog {family_id}: missing template family {family_id!r}")
        return changed
    family_patterns = family.setdefault("patterns", [])
    if not isinstance(family_patterns, list):
        state.warnings.append(f"catalog {family_id}: template family patterns must be a list")
        return changed
    if pattern_id not in family_patterns:
        message = f"catalog {family_id}: allow pattern {pattern_id}"
        state.catalog_changes.append(message)
        if write:
            family_patterns.append(pattern_id)
            changed = True
    return changed


def _sync_profile_recommendations(
    profile_catalog_root: Path,
    *,
    family_id: str,
    pattern_id: str,
    obify: dict[str, Any],
    write: bool,
    state: _SyncState,
) -> None:
    raw_profiles = obify.get("profiles", [])
    if raw_profiles is None:
        return
    if not isinstance(raw_profiles, list):
        state.warnings.append(f"Remotion pattern {family_id}.{pattern_id} obify.profiles must be a list")
        return
    loaded: dict[Path, dict[str, Any]] = {}
    changed_paths: set[Path] = set()
    for item in raw_profiles:
        if not isinstance(item, dict):
            state.warnings.append(f"Remotion pattern {family_id}.{pattern_id} profile recommendation must be an object")
            continue
        catalog_name = _text(item.get("catalog")) or family_id
        profile_id = _text(item.get("profile"))
        job_types = _string_list(item.get("jobTypes"))
        if profile_id is None or not job_types:
            state.warnings.append(
                f"Remotion pattern {family_id}.{pattern_id} profile recommendation needs profile and jobTypes"
            )
            continue
        path = profile_catalog_root / f"{catalog_name}.yaml"
        profile_data = loaded.get(path)
        if profile_data is None:
            profile_data = _load_yaml_mapping(path, optional=True)
            if profile_data is None:
                state.warnings.append(f"profile catalog {catalog_name!r} not found at {path}")
                continue
            loaded[path] = profile_data
        profile = _profile(profile_data, profile_id)
        if profile is None:
            state.warnings.append(f"profile catalog {catalog_name}: missing profile {profile_id!r}")
            continue
        allowed_jobs = profile.setdefault("allowed_jobs", [])
        if not isinstance(allowed_jobs, list):
            state.warnings.append(f"profile {profile_id}: allowed_jobs must be a list")
            continue
        preferred = profile.setdefault("preferred_patterns", {})
        if not isinstance(preferred, dict):
            state.warnings.append(f"profile {profile_id}: preferred_patterns must be a mapping")
            continue
        for job_type in job_types:
            if job_type not in allowed_jobs:
                message = f"profile {profile_id}: allow job {job_type}"
                state.profile_changes.append(message)
                if write:
                    allowed_jobs.append(job_type)
                    changed_paths.add(path)
            current = preferred.get(job_type)
            if current != pattern_id:
                message = f"profile {profile_id}: map {job_type} -> {pattern_id}"
                state.profile_changes.append(message)
                if write:
                    preferred[job_type] = pattern_id
                    changed_paths.add(path)
    if write:
        for path in sorted(changed_paths):
            _write_yaml(path, loaded[path])
            _validate_profiles(path)
            state.wrote_paths.append(path)


def _catalog_entry(pattern_id: str, *, contract: dict[str, Any], sync: dict[str, Any]) -> dict[str, Any]:
    variants = _string_list(sync.get("variants")) or _string_list(contract.get("variants")) or ["default"]
    entry: dict[str, Any] = {
        "id": pattern_id,
        "variants": variants,
        "supported_asset_kinds": (
            _string_list(sync.get("supportedAssetKinds"))
            or _string_list(contract.get("supportedAssetKinds"))
            or ["still", "motion", "video"]
        ),
    }
    required_assets = _string_list(sync.get("requiredAssetKinds"))
    if required_assets:
        entry["required_asset_kinds"] = required_assets
    fallback = _text(sync.get("fallbackPattern"))
    if fallback:
        entry["fallback_pattern"] = fallback
    props = _catalog_props(contract=contract, sync=sync)
    if props:
        entry["props"] = props
    metadata = sync.get("metadata") if isinstance(sync.get("metadata"), dict) else {}
    entry["metadata"] = {
        "purpose": _text(metadata.get("purpose")) or _text(contract.get("purpose")) or contract.get("label", pattern_id),
        **{key: value for key, value in metadata.items() if key != "purpose"},
    }
    return entry


def _catalog_props(*, contract: dict[str, Any], sync: dict[str, Any]) -> dict[str, Any]:
    raw_props = sync.get("props")
    if isinstance(raw_props, dict):
        fields = raw_props.get("fields")
        if isinstance(fields, dict):
            return {
                "additional_properties": bool(raw_props.get("additionalProperties", False)),
                "fields": _normalized_prop_fields(fields),
            }
    fields: dict[str, dict[str, Any]] = {}
    for name in _string_list(contract.get("requiredProps")):
        fields[name] = {"type": "string", "required": True}
    for name in _string_list(contract.get("optionalProps")):
        fields.setdefault(name, {"type": "string"})
    if not fields:
        return {}
    return {"additional_properties": False, "fields": fields}


def _normalized_prop_fields(fields: dict[str, Any]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for name, raw in fields.items():
        if not isinstance(name, str) or not name.strip() or not isinstance(raw, dict):
            continue
        field_type = raw.get("type")
        if field_type not in {"string", "number_or_string", "string_list"}:
            field_type = "string"
        field: dict[str, Any] = {"type": field_type}
        if raw.get("required") is True:
            field["required"] = True
        description = _text(raw.get("description"))
        if description:
            field["description"] = description
        result[name.strip()] = field
    return result


def _families(contract: dict[str, Any]) -> tuple[tuple[str, dict[str, Any]], ...]:
    families = contract.get("families")
    if not isinstance(families, dict):
        return ()
    return tuple((key, value) for key, value in families.items() if isinstance(key, str) and isinstance(value, dict))


def _patterns(family: dict[str, Any]) -> tuple[tuple[str, dict[str, Any]], ...]:
    patterns = family.get("patterns")
    if not isinstance(patterns, dict):
        return ()
    return tuple((key, value) for key, value in patterns.items() if isinstance(key, str) and isinstance(value, dict))


def _catalog_has_pattern(catalog: dict[str, Any], pattern_id: str) -> bool:
    return any(item.get("id") == pattern_id for item in catalog.get("patterns", []) if isinstance(item, dict))


def _profile(catalog: dict[str, Any], profile_id: str) -> dict[str, Any] | None:
    return next(
        (
            item
            for item in catalog.get("profiles", [])
            if isinstance(item, dict) and item.get("id") == profile_id
        ),
        None,
    )


def _load_yaml_mapping(path: Path, *, optional: bool = False) -> dict[str, Any] | None:
    if optional and not path.exists():
        return None
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise PresentationKitSyncError(f"could not read YAML file: {path}") from exc
    except yaml.YAMLError as exc:
        raise PresentationKitSyncError(f"invalid YAML file: {path}") from exc
    if not isinstance(data, dict):
        raise PresentationKitSyncError(f"YAML file must be a mapping: {path}")
    return data


def _write_yaml(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=False),
        encoding="utf-8",
    )


def _validate_catalog(path: Path) -> None:
    load_catalog(path)


def _validate_profiles(path: Path) -> None:
    load_format_profiles(path)


def _list(data: dict[str, Any], key: str) -> list[Any]:
    value = data.setdefault(key, [])
    if not isinstance(value, list):
        raise PresentationKitSyncError(f"{key} must be a list")
    return value


def _text(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]
