from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import time
from pathlib import Path


_FALLBACK_RESOLVE_EXE = r"C:\Program Files\Blackmagic Design\DaVinci Resolve\Resolve.exe"
_FALLBACK_SCRIPTING = r"C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting"
_FALLBACK_LIB = r"C:\Program Files\Blackmagic Design\DaVinci Resolve\fusionscript.dll"


def _resolve_exe() -> Path:
    return Path(os.environ.get("OBIFY_RESOLVE_EXE") or _FALLBACK_RESOLVE_EXE)


def _scripting_dir() -> Path:
    return Path(os.environ.get("RESOLVE_SCRIPT_API") or _FALLBACK_SCRIPTING)


def _scripting_lib() -> str:
    return os.environ.get("RESOLVE_SCRIPT_LIB") or _FALLBACK_LIB


class ResolveError(Exception):
    """Raised when Resolve cannot be reached or driven via scripting."""


def _ensure_scripting_on_path() -> None:
    api_dir = _scripting_dir() / "Modules"
    if api_dir.exists() and str(api_dir) not in sys.path:
        sys.path.insert(0, str(api_dir))
    os.environ.setdefault("RESOLVE_SCRIPT_API", str(_scripting_dir()))
    os.environ.setdefault("RESOLVE_SCRIPT_LIB", _scripting_lib())

    # fusionscript.dll has sibling DLL dependencies in the Resolve install dir.
    # On Python 3.8+ Windows the DLL search path is restricted; add it explicitly.
    if sys.platform == "win32":
        lib_dir = Path(_scripting_lib()).parent
        if lib_dir.exists():
            try:
                os.add_dll_directory(str(lib_dir))
            except (OSError, AttributeError):
                pass


def check_scripting_paths() -> None:
    """Verify Resolve scripting paths without loading fusionscript.dll.

    Loading the DLL outside a running Resolve process crashes the interpreter,
    so this lighter check is what `doctor` uses for preflight.
    """
    _ensure_scripting_on_path()
    api_dir = _scripting_dir() / "Modules"
    module_py = api_dir / "DaVinciResolveScript.py"
    if not module_py.exists():
        raise ResolveError(
            f"DaVinciResolveScript.py not found at {module_py}. "
            f"Set RESOLVE_SCRIPT_API to your Resolve scripting dir."
        )
    lib = Path(_scripting_lib())
    if not lib.exists():
        raise ResolveError(
            f"fusionscript.dll not found at {lib}. "
            f"Set RESOLVE_SCRIPT_LIB to your Resolve install's fusionscript.dll."
        )
    exe = _resolve_exe()
    if not exe.exists():
        raise ResolveError(
            f"Resolve.exe not found at {exe}. "
            f"Set OBIFY_RESOLVE_EXE to your Resolve install's Resolve.exe."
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


def _launch_resolve(timeout_sec: float = 60.0, post_launch_wait_sec: float = 60.0) -> None:
    exe = _resolve_exe()
    if not exe.exists():
        raise ResolveError(
            f"Resolve.exe not found at {exe}. "
            f"Set the OBIFY_RESOLVE_EXE env var to point at your Resolve install."
        )
    print(f"[obify.resolve] launching Resolve from {exe}", flush=True)
    subprocess.Popen([str(exe)], close_fds=True)
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        if _is_resolve_running():
            print(
                f"[obify.resolve] Resolve.exe in tasklist, waiting {post_launch_wait_sec:.0f}s "
                f"for IPC to be ready (loading fusionscript.dll too early causes a crash)",
                flush=True,
            )
            time.sleep(post_launch_wait_sec)
            return
        time.sleep(1.0)
    raise ResolveError("timed out waiting for Resolve to launch")


def connect(*, launch_if_needed: bool = True):
    """Return a connected Resolve scripting object, launching Resolve if needed."""
    print(f"[obify.resolve] connect: checking if Resolve is running", flush=True)
    if not _is_resolve_running():
        if not launch_if_needed:
            raise ResolveError("Resolve is not running")
        _launch_resolve()
    else:
        print("[obify.resolve] Resolve already running", flush=True)

    print("[obify.resolve] importing DaVinciResolveScript (loads fusionscript.dll)", flush=True)
    bmd = _import_resolve_module()
    print("[obify.resolve] DaVinciResolveScript imported, calling scriptapp('Resolve')", flush=True)
    resolve = bmd.scriptapp("Resolve")
    if resolve is None:
        raise ResolveError(
            "scriptapp('Resolve') returned None. Is scripting enabled in Resolve preferences?"
        )
    print("[obify.resolve] connected to Resolve scripting API", flush=True)
    return resolve
