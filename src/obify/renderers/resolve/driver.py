from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import time
from pathlib import Path


_DEFAULT_WIN_RESOLVE_EXE = Path(
    r"C:\Program Files\Blackmagic Design\DaVinci Resolve\Resolve.exe"
)
_DEFAULT_WIN_SCRIPTING = Path(
    r"C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting"
)


class ResolveError(Exception):
    """Raised when Resolve cannot be reached or driven via scripting."""


def _ensure_scripting_on_path() -> None:
    api_dir = _DEFAULT_WIN_SCRIPTING / "Modules"
    if api_dir.exists() and str(api_dir) not in sys.path:
        sys.path.insert(0, str(api_dir))
    os.environ.setdefault("RESOLVE_SCRIPT_API", str(_DEFAULT_WIN_SCRIPTING))
    os.environ.setdefault(
        "RESOLVE_SCRIPT_LIB",
        r"C:\Program Files\Blackmagic Design\DaVinci Resolve\fusionscript.dll",
    )


def _import_resolve_module():
    _ensure_scripting_on_path()
    spec = importlib.util.find_spec("DaVinciResolveScript")
    if spec is None:
        raise ResolveError(
            "DaVinciResolveScript module not found. Ensure DaVinci Resolve is installed "
            "and the scripting modules are at the expected path."
        )
    return importlib.import_module("DaVinciResolveScript")


def _is_resolve_running() -> bool:
    try:
        out = subprocess.check_output(
            ["tasklist", "/FI", "IMAGENAME eq Resolve.exe"], text=True
        )
        return "Resolve.exe" in out
    except Exception:
        return False


def _launch_resolve(timeout_sec: float = 60.0) -> None:
    if not _DEFAULT_WIN_RESOLVE_EXE.exists():
        raise ResolveError(f"Resolve.exe not found at {_DEFAULT_WIN_RESOLVE_EXE}")
    subprocess.Popen([str(_DEFAULT_WIN_RESOLVE_EXE)], close_fds=True)
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        if _is_resolve_running():
            time.sleep(5.0)  # let it finish init
            return
        time.sleep(1.0)
    raise ResolveError("timed out waiting for Resolve to launch")


def connect(*, launch_if_needed: bool = True):
    """Return a connected Resolve scripting object, launching Resolve if needed."""
    if not _is_resolve_running():
        if not launch_if_needed:
            raise ResolveError("Resolve is not running")
        _launch_resolve()

    bmd = _import_resolve_module()
    resolve = bmd.scriptapp("Resolve")
    if resolve is None:
        raise ResolveError(
            "scriptapp('Resolve') returned None. Is scripting enabled in Resolve preferences?"
        )
    return resolve
