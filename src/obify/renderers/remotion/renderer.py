from __future__ import annotations

import shutil
import subprocess
import re
from pathlib import Path
from typing import Callable


class RemotionRendererError(RuntimeError):
    pass


ProgressCallback = Callable[[float], None]
_ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


class RemotionRenderer:
    """Subprocess bridge for rendering a validated props file into picture only."""

    def __init__(
        self,
        *,
        workspace: Path,
        composition: str = "DocumentaryEpisode",
        concurrency: int = 2,
    ):
        self.workspace = workspace
        self.composition = composition
        self.concurrency = concurrency

    def render_visual_master(
        self,
        props_path: Path,
        output_path: Path,
        *,
        public_dir: Path,
        progress_cb: ProgressCallback | None = None,
    ) -> Path:
        workspace = _resolve_workspace(self.workspace)
        npm = shutil.which("npm")
        if npm is None:
            raise RemotionRendererError("npm not found on PATH")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            npm,
            "exec",
            "remotion",
            "--",
            "render",
            "src/index.ts",
            self.composition,
            str(output_path.resolve()),
            f"--props={props_path.resolve()}",
            f"--concurrency={self.concurrency}",
            f"--public-dir={public_dir.resolve()}",
        ]
        return _run_remotion_command(
            cmd,
            cwd=workspace,
            output_path=output_path,
            error_prefix="Remotion failed",
            missing_output_message="Remotion reported success but output not found",
            progress_cb=progress_cb,
        )

    def render_preview_still(
        self,
        props_path: Path,
        output_path: Path,
        *,
        public_dir: Path,
        frame: int = 0,
    ) -> Path:
        if frame < 0:
            raise RemotionRendererError("preview frame must be >= 0")
        workspace = _resolve_workspace(self.workspace)
        npm = shutil.which("npm")
        if npm is None:
            raise RemotionRendererError("npm not found on PATH")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            npm,
            "exec",
            "remotion",
            "--",
            "still",
            "src/index.ts",
            self.composition,
            str(output_path.resolve()),
            f"--props={props_path.resolve()}",
            f"--frame={frame}",
            f"--public-dir={public_dir.resolve()}",
        ]
        result = subprocess.run(
            cmd,
            cwd=workspace,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise RemotionRendererError(
                f"Remotion preview failed with exit {result.returncode}: {result.stderr}"
            )
        if not output_path.exists():
            raise RemotionRendererError(
                f"Remotion reported success but preview not found: {output_path}"
            )
        return output_path


def _resolve_workspace(workspace: Path) -> Path:
    workspace = Path(workspace)
    candidates = [workspace]
    if not workspace.is_absolute():
        repo_workspace = Path(__file__).resolve().parents[4] / workspace
        candidates.append(repo_workspace)
    for candidate in candidates:
        if (candidate / "package.json").exists():
            return candidate
    raise RemotionRendererError(f"Remotion workspace not found: {workspace}")


def _run_remotion_command(
    cmd: list[str],
    *,
    cwd: Path,
    output_path: Path,
    error_prefix: str,
    missing_output_message: str,
    progress_cb: ProgressCallback | None,
) -> Path:
    if progress_cb is None:
        result = subprocess.run(
            cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise RemotionRendererError(
                f"{error_prefix} with exit {result.returncode}: {result.stderr}"
            )
    else:
        output_parts: list[str] = []
        _safe_progress(progress_cb, 0.01)
        with subprocess.Popen(
            cmd,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=False,
            bufsize=0,
        ) as proc:
            assert proc.stdout is not None
            while True:
                chunk = proc.stdout.read(4096)
                if not chunk:
                    break
                text = chunk.decode("utf-8", errors="replace")
                output_parts.append(text)
                progress = _parse_remotion_progress("".join(output_parts[-8:]))
                if progress is not None:
                    _safe_progress(progress_cb, progress)
            proc.wait()

        if proc.returncode != 0:
            output_text = "".join(output_parts)
            raise RemotionRendererError(
                f"{error_prefix} with exit {proc.returncode}: {output_text}"
            )

    if not output_path.exists():
        raise RemotionRendererError(f"{missing_output_message}: {output_path}")
    _safe_progress(progress_cb, 1.0) if progress_cb is not None else None
    return output_path


def _parse_remotion_progress(text: str) -> float | None:
    clean = _ANSI_RE.sub("", text).replace("\r", "\n")
    matches: list[tuple[int, float]] = []
    for match in re.finditer(r"Bundling code.*?(\d+)%", clean, flags=re.IGNORECASE):
        matches.append((match.start(), min(0.3, int(match.group(1)) / 100 * 0.3)))
    for match in re.finditer(
        r"(?:Rendering frames|Rendered).*?(\d+)\s*/\s*(\d+)",
        clean,
        flags=re.IGNORECASE,
    ):
        frames = int(match.group(1))
        total = max(1, int(match.group(2)))
        matches.append((match.start(), 0.3 + min(1.0, frames / total) * 0.6))
    for match in re.finditer(
        r"(?:Encoding video|Encoded).*?(\d+)\s*/\s*(\d+)",
        clean,
        flags=re.IGNORECASE,
    ):
        frames = int(match.group(1))
        total = max(1, int(match.group(2)))
        matches.append((match.start(), 0.9 + min(1.0, frames / total) * 0.1))
    if re.search(r"Encoded video", clean, flags=re.IGNORECASE):
        matches.append((clean.lower().rfind("encoded video"), 1.0))
    if not matches:
        return None
    return max(0.0, min(1.0, max(matches, key=lambda item: item[0])[1]))


def _safe_progress(progress_cb: ProgressCallback, fraction: float) -> None:
    try:
        progress_cb(max(0.0, min(1.0, fraction)))
    except Exception:
        pass
