from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
from typing import Protocol


class DepthMapError(RuntimeError):
    """Raised when a depth map cannot be generated."""


@dataclass(frozen=True)
class DepthMapResult:
    """Rendered depth-map metadata used by motion providers."""

    output_path: Path
    report_path: Path
    status: str
    elapsed_sec: float | None = None


@dataclass(frozen=True)
class DepthAnything3CommandResult:
    """Result returned by the Depth Anything 3 command runner boundary."""

    returncode: int
    stdout: str = ""
    stderr: str = ""
    elapsed_sec: float | None = None


class DepthAnything3CommandRunner(Protocol):
    def run(self, command: list[str], *, timeout_sec: float) -> DepthAnything3CommandResult:
        """Run a Depth Anything 3 command."""


@dataclass(frozen=True)
class SubprocessDepthAnything3CommandRunner:
    """Run Depth Anything 3 through a configured Python runtime."""

    def run(self, command: list[str], *, timeout_sec: float) -> DepthAnything3CommandResult:
        started = time.perf_counter()
        env = os.environ.copy()
        env.setdefault("PYTHONIOENCODING", "utf-8")
        env.setdefault("PYTHONUTF8", "1")
        env.setdefault("MPLCONFIGDIR", str(Path.cwd() / ".matplotlib-cache"))
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=timeout_sec, env=env)
        except FileNotFoundError as exc:
            raise DepthMapError(
                "Depth Anything 3 Python runtime was not found. "
                "Set motion.depthflow.depth_anything_v3.python."
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise DepthMapError(f"Depth Anything 3 depth estimation timed out after {timeout_sec:.0f}s") from exc
        except OSError as exc:
            raise DepthMapError(f"Depth Anything 3 depth estimation could not start: {exc}") from exc
        return DepthAnything3CommandResult(
            returncode=result.returncode,
            stdout=result.stdout,
            stderr=result.stderr,
            elapsed_sec=round(time.perf_counter() - started, 3),
        )


@dataclass(frozen=True)
class DepthAnything3Estimator:
    """Generate normalized depth maps with Depth Anything 3."""

    python: str = "python"
    model: str = "depth-anything/DA3MONO-LARGE"
    device: str = "auto"
    timeout_sec: float = 1800.0
    runner: DepthAnything3CommandRunner = field(default_factory=SubprocessDepthAnything3CommandRunner)

    def render(self, *, source_path: Path, output_path: Path, report_path: Path) -> DepthMapResult:
        if not source_path.exists():
            raise DepthMapError(f"Depth Anything 3 source image does not exist: {source_path}")
        command = build_depth_anything_3_command(
            source_path=source_path,
            output_path=output_path,
            report_path=report_path,
            python=self.python,
            model=self.model,
            device=self.device,
        )
        result = self.runner.run(command, timeout_sec=self.timeout_sec)
        if result.returncode != 0:
            detail = _tail(result.stderr.strip() or result.stdout.strip() or _report_error(report_path))
            raise DepthMapError(f"Depth Anything 3 depth estimation failed: {detail}")
        if not output_path.exists() or output_path.stat().st_size <= 0:
            raise DepthMapError(f"Depth Anything 3 did not write depth map: {output_path}")
        return DepthMapResult(
            output_path=output_path,
            report_path=report_path,
            status="rendered",
            elapsed_sec=result.elapsed_sec,
        )


def build_depth_anything_3_command(
    *,
    source_path: Path,
    output_path: Path,
    report_path: Path,
    python: str = "python",
    model: str = "depth-anything/DA3MONO-LARGE",
    device: str = "auto",
) -> list[str]:
    worker = Path(__file__).with_name("depth_anything_3_worker.py")
    return [
        python,
        worker.as_posix(),
        "--image",
        source_path.as_posix(),
        "--output",
        output_path.as_posix(),
        "--model",
        model,
        "--device",
        device,
        "--report",
        report_path.as_posix(),
    ]


def depth_cache_key(*, source_path: Path, model: str, estimator: str = "depth_anything_v3") -> str:
    payload = {
        "schema": 1,
        "estimator": estimator,
        "model": model,
        "source": _file_fingerprint(source_path),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def cached_depth_map_is_valid(output_path: Path, report_path: Path) -> bool:
    if not output_path.exists() or output_path.stat().st_size <= 0:
        return False
    if not report_path.exists():
        return False
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return report.get("status") == "rendered"


def _file_fingerprint(path: Path) -> dict[str, object]:
    if not path.exists():
        return {"exists": False}
    stat = path.stat()
    payload: dict[str, object] = {
        "exists": True,
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
    }
    if stat.st_size <= 25 * 1024 * 1024:
        payload["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    return payload


def _report_error(report_path: Path) -> str:
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return "unknown error"
    error = report.get("error")
    return str(error) if error else "unknown error"


def _tail(text: str, *, limit: int = 4000) -> str:
    if len(text) <= limit:
        return text
    return text[-limit:]
