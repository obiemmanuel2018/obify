from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml


ENV_TEMPLATE = """# Obify provider API keys.
# Fill these in locally. Do not paste provider keys into chat or settings.yaml.
ANTHROPIC_API_KEY=
ELEVENLABS_API_KEY=
FAL_KEY=
"""


def default_user_config_dir() -> Path:
    return Path.home() / ".config" / "obify"


@dataclass(frozen=True)
class ConfigInitResult:
    config_dir: Path
    settings_path: Path
    env_path: Path
    content_root: Path
    created: list[Path]
    skipped: list[Path]


def init_user_config(
    *,
    config_dir: Path | None = None,
    content_root: Path | None = None,
    force: bool = False,
) -> ConfigInitResult:
    config_dir = (config_dir or default_user_config_dir()).expanduser()
    content_root = (content_root or Path("~/obify/content")).expanduser()
    settings_path = config_dir / "settings.yaml"
    env_path = config_dir / ".env"
    created: list[Path] = []
    skipped: list[Path] = []

    config_dir.mkdir(parents=True, exist_ok=True)
    (content_root / "channels").mkdir(parents=True, exist_ok=True)

    settings_data = {
        "content_root": content_root.as_posix(),
        "renderer": {"default": "ffmpeg"},
        "after_effects": {
            "templates_dir": (content_root.parent / "templates").as_posix(),
        },
        "planning": {
            "model": "anthropic:sonnet",
        },
        "generation": {
            "providers": {
                "elevenlabs": {"api_key_env": "ELEVENLABS_API_KEY"},
                "elevenlabs_music": {"api_key_env": "ELEVENLABS_API_KEY"},
                "elevenlabs_sfx": {"api_key_env": "ELEVENLABS_API_KEY"},
                "fal": {"api_key_env": "FAL_KEY"},
            }
        },
    }
    _write_or_skip_yaml(settings_path, settings_data, created, skipped, force=force)
    _write_or_skip_text(env_path, ENV_TEMPLATE, created, skipped, force=force)

    return ConfigInitResult(
        config_dir=config_dir,
        settings_path=settings_path,
        env_path=env_path,
        content_root=content_root,
        created=created,
        skipped=skipped,
    )


def write_env_template(path: Path, *, force: bool = False) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not force:
        return False
    path.write_text(ENV_TEMPLATE, encoding="utf-8")
    return True


def _write_or_skip_yaml(
    path: Path,
    data: dict,
    created: list[Path],
    skipped: list[Path],
    *,
    force: bool,
) -> None:
    if path.exists() and not force:
        skipped.append(path)
        return
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    created.append(path)


def _write_or_skip_text(
    path: Path,
    text: str,
    created: list[Path],
    skipped: list[Path],
    *,
    force: bool,
) -> None:
    if path.exists() and not force:
        skipped.append(path)
        return
    path.write_text(text, encoding="utf-8")
    created.append(path)
