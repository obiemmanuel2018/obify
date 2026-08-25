from __future__ import annotations

import json
from pathlib import Path

import base64

import pytest

from obify.app import settings
from obify.app.installer import InstallError, activate_staged_runtime
from obify.app.marketplace import MarketplaceError, register_bundled_plugin
from obify.app.runtime import RuntimeLayout, RuntimeLayoutError, UnsupportedRuntimeError, default_runtime_layout
from obify.app.updates import UpdateError, _parse_manifest, _verify_manifest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def test_marketplace_merge_preserves_existing_plugins(tmp_path: Path) -> None:
    marketplace = tmp_path / "marketplace.json"
    marketplace.write_text(
        json.dumps(
            {
                "name": "personal",
                "interface": {"displayName": "Mine"},
                "plugins": [{"name": "other", "source": {"source": "local", "path": "C:/other"}}],
            }
        ),
        encoding="utf-8",
    )

    first = register_bundled_plugin(marketplace_path=marketplace, plugin_path=tmp_path / "plugin")
    second = register_bundled_plugin(marketplace_path=marketplace, plugin_path=tmp_path / "replacement")

    assert first["interface"]["displayName"] == "Mine"
    assert [item["name"] for item in second["plugins"]] == ["other", "obify"]
    assert second["plugins"][1]["source"]["path"].endswith("replacement")


def test_marketplace_rejects_non_personal_catalog(tmp_path: Path) -> None:
    marketplace = tmp_path / "marketplace.json"
    marketplace.write_text('{"name": "team", "plugins": []}', encoding="utf-8")

    with pytest.raises(MarketplaceError, match="personal marketplace"):
        register_bundled_plugin(marketplace_path=marketplace, plugin_path=tmp_path / "plugin")


def test_activation_registers_plugin_and_preserves_previous_runtime(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("obify.app.installer.sys.platform", "win32")
    layout = RuntimeLayout(tmp_path / "Obify")
    old = layout.current_dir / "bin"
    old.mkdir(parents=True)
    (old / "obify-mcp.exe").write_bytes(b"old")
    staged = tmp_path / "staged"
    (staged / "bin").mkdir(parents=True)
    (staged / "bin" / "obify.exe").write_bytes(b"new")
    (staged / "bin" / "obify-mcp.exe").write_bytes(b"new")
    (staged / "runtime-manifest.json").write_text("{}", encoding="utf-8")
    plugin = tmp_path / "plugin"
    (plugin / ".codex-plugin").mkdir(parents=True)
    (plugin / ".codex-plugin" / "plugin.json").write_text("{}", encoding="utf-8")
    (plugin / ".mcp.json").write_text('{"mcpServers":{"obify":{"command":"obify-mcp"}}}', encoding="utf-8")

    activate_staged_runtime(
        layout=layout,
        version="0.1.0",
        staged_runtime=staged,
        bundled_plugin=plugin,
        readiness_check=lambda _current: True,
        marketplace_path=tmp_path / "marketplace.json",
    )

    assert (layout.root / "previous" / "bin" / "obify-mcp.exe").read_bytes() == b"old"
    assert layout.launcher_path("obify-mcp").exists()
    config = json.loads((layout.plugin_dir / ".mcp.json").read_text(encoding="utf-8"))
    assert config["mcpServers"]["obify"]["command"] == str(layout.launcher_path("obify-mcp"))


def test_activation_rolls_back_when_readiness_fails(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("obify.app.installer.sys.platform", "win32")
    layout = RuntimeLayout(tmp_path / "Obify")
    old = layout.current_dir / "bin"
    old.mkdir(parents=True)
    (old / "obify-mcp.exe").write_bytes(b"old")
    staged = tmp_path / "staged"
    (staged / "bin").mkdir(parents=True)
    for name in ("obify.exe", "obify-mcp.exe"):
        (staged / "bin" / name).write_bytes(b"new")
    (staged / "runtime-manifest.json").write_text("{}", encoding="utf-8")
    plugin = tmp_path / "plugin"
    (plugin / ".codex-plugin").mkdir(parents=True)
    (plugin / ".codex-plugin" / "plugin.json").write_text("{}", encoding="utf-8")
    (plugin / ".mcp.json").write_text('{"mcpServers":{"obify":{}}}', encoding="utf-8")

    with pytest.raises(InstallError, match="previous runtime was restored"):
        activate_staged_runtime(
            layout=layout,
            version="0.1.0",
            staged_runtime=staged,
            bundled_plugin=plugin,
            readiness_check=lambda _current: False,
            marketplace_path=tmp_path / "marketplace.json",
        )

    assert (layout.current_dir / "bin" / "obify-mcp.exe").read_bytes() == b"old"


def test_runtime_rejects_traversal_version(tmp_path: Path) -> None:
    with pytest.raises(RuntimeLayoutError):
        RuntimeLayout(tmp_path).version_dir("../outside")


def test_private_beta_rejects_non_windows_runtime(monkeypatch) -> None:
    monkeypatch.setattr("obify.app.runtime.sys.platform", "darwin")

    with pytest.raises(UnsupportedRuntimeError, match="Windows x64 only"):
        default_runtime_layout()


def test_vault_provider_key_wins_over_legacy_yaml(tmp_path: Path, monkeypatch) -> None:
    class FakeStore:
        def get(self, name: str) -> str | None:
            return "vault-key" if name == "provider.fal" else None

    monkeypatch.setattr(settings, "CredentialStore", FakeStore)
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text("providers:\n  fal:\n    api_key: legacy-key\n", encoding="utf-8")

    assert settings.load_settings(settings_path).providers.fal.api_key == "vault-key"


def test_signed_update_manifest_requires_matching_signature() -> None:
    manifest = json.dumps(
        {
            "version": "0.1.0",
            "platform": "windows-x64",
            "artifact": {
                "name": "Obify-Setup.exe",
                "browser_download_url": "https://example.invalid/Obify-Setup.exe",
                "sha256": "a" * 64,
            },
        }
    ).encode()
    key = Ed25519PrivateKey.generate()
    public_key = base64.b64encode(key.public_key().public_bytes_raw()).decode()

    _verify_manifest(manifest, base64.b64encode(key.sign(manifest)), public_key)
    artifact = _parse_manifest(manifest, "windows-x64", "notes")

    assert artifact.version == "0.1.0"
    with pytest.raises(UpdateError, match="signature"):
        _verify_manifest(manifest, base64.b64encode(b"not-a-signature"), public_key)
