"""Build a native-platform staged Obify runtime for the signed installers."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", required=True)
    parser.add_argument("--ffmpeg-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "dist" / "runtime")
    args = parser.parse_args()
    required_tools = (_ffmpeg_name(), _ffprobe_name())
    if not args.ffmpeg_dir.is_dir() or any(not (args.ffmpeg_dir / tool).is_file() for tool in required_tools):
        raise SystemExit("An audited FFmpeg directory containing ffmpeg and ffprobe is required.")
    output = args.output.resolve()
    if output.exists():
        shutil.rmtree(output)
    work = ROOT / "build" / "pyinstaller"
    for command, module in (
        ("obify", "obify.app.cli.main"),
        ("obify-mcp", "obify.app.mcp.server"),
        ("obify-runtime-install", "obify.app.runtime_install"),
    ):
        _run_pyinstaller(command, module, output, work)
    shutil.copytree(args.ffmpeg_dir, output / "ffmpeg")
    shutil.copytree(ROOT / "plugins" / "obify", output / "plugin")
    (output / "runtime-manifest.json").write_text(
        json.dumps(
            {
                "version": args.version,
                "platform": platform.system(),
                "machine": platform.machine(),
                "python": sys.version.split()[0],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def _run_pyinstaller(command: str, module: str, output: Path, work: Path) -> None:
    separator = ";" if sys.platform == "win32" else ":"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--onefile",
            "--name",
            command,
            "--distpath",
            str(output / "bin"),
            "--workpath",
            str(work / command),
            "--specpath",
            str(work / "spec"),
            "--collect-all",
            "mcp",
            "--paths",
            str(ROOT / "src"),
            "--add-data",
            f"{ROOT / 'config'}{separator}config",
            "-m",
            module,
        ],
        check=True,
    )


def _ffmpeg_name() -> str:
    return "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"


def _ffprobe_name() -> str:
    return "ffprobe.exe" if sys.platform == "win32" else "ffprobe"


if __name__ == "__main__":
    main()
