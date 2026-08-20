from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


class ChannelPathError(ValueError):
    """Raised when a configured channel path escapes its channel root."""


@dataclass(frozen=True)
class ChannelRef:
    """Filesystem boundary for durable channel-scoped intelligence."""

    root: Path
    channel_id: str

    @classmethod
    def from_episode_root(cls, episode_root: Path) -> ChannelRef | None:
        """Resolve ``channel/videos/[category/...]/episode`` layouts."""

        episode_root = Path(episode_root)
        for ancestor in episode_root.parents:
            if ancestor.name.casefold() != "videos":
                continue
            channel_root = ancestor.parent
            return cls(root=channel_root, channel_id=channel_root.name)
        return None

    @property
    def strategy_dir(self) -> Path:
        return self.root / "strategy"

    @property
    def analytics_dir(self) -> Path:
        return self.root / "analytics"

    @property
    def analytics_imports_dir(self) -> Path:
        return self.analytics_dir / "imports"

    @property
    def analytics_snapshots_dir(self) -> Path:
        return self.analytics_dir / "snapshots"

    @property
    def analytics_postmortems_dir(self) -> Path:
        return self.analytics_dir / "postmortems"

    @property
    def strategy_lessons_path(self) -> Path:
        return self.analytics_dir / "lessons.yaml"

    @property
    def experiments_path(self) -> Path:
        return self.analytics_dir / "experiments.yaml"

    @property
    def learning_events_dir(self) -> Path:
        return self.analytics_dir / "learning-events"

    @property
    def learning_report_path(self) -> Path:
        return self.analytics_dir / "learning-report.json"

    @property
    def analytics_api_dir(self) -> Path:
        return self.analytics_dir / "api"

    @property
    def analytics_api_raw_dir(self) -> Path:
        return self.analytics_api_dir / "raw"

    @property
    def analytics_api_quota_dir(self) -> Path:
        return self.analytics_api_dir / "quota"

    @property
    def youtube_sync_state_path(self) -> Path:
        return self.analytics_api_dir / "sync-state.json"

    @property
    def default_strategy_path(self) -> Path:
        return self.strategy_dir / "channel-strategy.yaml"

    def strategy_path(self, relative_path: str | Path | None = None) -> Path:
        """Resolve a strategy file while keeping it inside the channel root."""

        if relative_path is None:
            return self.default_strategy_path
        relative = Path(relative_path)
        if relative.is_absolute():
            raise ChannelPathError("intelligence.strategy_path must be channel-relative.")
        root = self.root.resolve()
        candidate = (root / relative).resolve()
        try:
            candidate.relative_to(root)
        except ValueError as exc:
            raise ChannelPathError(
                "intelligence.strategy_path must stay inside the channel directory."
            ) from exc
        return candidate

    def relative_path(self, path: Path) -> str:
        try:
            return path.resolve().relative_to(self.root.resolve()).as_posix()
        except ValueError:
            return path.as_posix()
