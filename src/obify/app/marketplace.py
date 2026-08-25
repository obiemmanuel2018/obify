"""Idempotent registration of the bundled Obify plugin in Codex."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class MarketplaceError(ValueError):
    """Raised when an existing Codex marketplace cannot be safely preserved."""


def default_marketplace_path(home: Path | None = None) -> Path:
    return (home or Path.home()) / ".agents" / "plugins" / "marketplace.json"


def register_bundled_plugin(
    *, marketplace_path: Path,
    plugin_path: Path,
    display_name: str = "Personal",
) -> dict[str, Any]:
    """Merge the local Obify plugin entry without changing unrelated plugins."""

    payload = _load_marketplace(marketplace_path, display_name)
    plugins = payload["plugins"]
    entry = _plugin_entry(plugin_path)
    matching = [index for index, item in enumerate(plugins) if item.get("name") == "obify"]
    if len(matching) > 1:
        raise MarketplaceError("Codex marketplace has multiple Obify entries; resolve them before installing.")
    if matching:
        plugins[matching[0]] = entry
    else:
        plugins.append(entry)
    marketplace_path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_json(marketplace_path, payload)
    return payload


def _load_marketplace(path: Path, display_name: str) -> dict[str, Any]:
    if not path.exists():
        return {"name": "personal", "interface": {"displayName": display_name}, "plugins": []}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MarketplaceError("Codex marketplace settings could not be read safely.") from exc
    if not isinstance(value, dict) or value.get("name") != "personal":
        raise MarketplaceError("Obify only merges into Codex's personal marketplace.")
    if not isinstance(value.get("plugins"), list):
        raise MarketplaceError("Codex marketplace plugins must be a list.")
    if not isinstance(value.get("interface"), dict):
        value["interface"] = {"displayName": display_name}
    return value


def _plugin_entry(plugin_path: Path) -> dict[str, Any]:
    return {
        "name": "obify",
        "source": {"source": "local", "path": str(plugin_path.resolve())},
        "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
        "category": "Productivity",
    }


def _atomic_write_json(path: Path, value: dict[str, Any]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)
