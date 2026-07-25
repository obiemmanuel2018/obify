from __future__ import annotations

from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10 compatibility.
    import tomli as tomllib



ROOT = Path(__file__).resolve().parents[2]


def test_model_extras_contain_only_direct_provider_clients() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    extras = project["project"]["optional-dependencies"]

    assert extras["models"] == ["anthropic>=0.100.0", "openai>=2.38.0"]
    assert extras["agents"] == extras["models"]
    assert "claude-agent-sdk" not in str(extras).lower()
    assert "openai-agents" not in str(extras).lower()


def test_setup_uses_canonical_direct_model_extra() -> None:
    setup = (ROOT / "setup.ps1").read_text(encoding="utf-8")

    assert ".[providers,models]" in setup
    assert ".[providers,agents]" not in setup
