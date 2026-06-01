from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


class RemotionRendererError(RuntimeError):
    pass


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
    ) -> Path:
        if not (self.workspace / "package.json").exists():
            raise RemotionRendererError(f"Remotion workspace not found: {self.workspace}")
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
        result = subprocess.run(
            cmd,
            cwd=self.workspace,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise RemotionRendererError(
                f"Remotion failed with exit {result.returncode}: {result.stderr}"
            )
        if not output_path.exists():
            raise RemotionRendererError(
                f"Remotion reported success but output not found: {output_path}"
            )
        return output_path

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
        if not (self.workspace / "package.json").exists():
            raise RemotionRendererError(f"Remotion workspace not found: {self.workspace}")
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
            cwd=self.workspace,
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
