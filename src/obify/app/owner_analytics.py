from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Literal

from obify.app.settings import Settings
from obify.intelligence.youtube.owner import (
    KeyringOwnerCredentialStore,
    OwnerAnalyticsApiError,
    OwnerAnalyticsSyncError,
    OwnerAnalyticsSyncOptions,
    OwnerConnectionError,
    OwnerCredentialStore,
    OwnerCredentialStoreError,
    build_owner_analytics_api,
    load_owner_connection,
    load_reusable_owner_sync,
    require_owner_credential_session,
    sync_owner_analytics,
)
from obify.storage import ChannelRef


OwnerAutoSyncStatus = Literal["not_connected", "reused", "synced", "unavailable"]
OwnerSyncProgress = Callable[[str], None]


@dataclass(frozen=True)
class OwnerAutoSyncResult:
    status: OwnerAutoSyncStatus
    sync_id: str = ""
    captured_at: str = ""
    observation_window: str = ""
    video_count: int = 0
    country_count: int = 0
    warning: str = ""

    @property
    def reused(self) -> bool:
        return self.status == "reused"


def auto_sync_owner_analytics(
    channel: ChannelRef,
    settings: Settings,
    *,
    refresh: bool = False,
    credential_store: OwnerCredentialStore | None = None,
    api_factory=build_owner_analytics_api,
    progress: OwnerSyncProgress | None = None,
) -> OwnerAutoSyncResult:
    """Reuse or refresh optional owner evidence without blocking recommendations."""

    try:
        connection = load_owner_connection(channel)
    except OwnerConnectionError:
        return _unavailable(
            channel,
            "Owner analytics connection needs repair. Run: "
            f"obify youtube connect {channel.channel_id} --replace",
        )
    if connection is None:
        return OwnerAutoSyncResult(status="not_connected")

    store = credential_store or KeyringOwnerCredentialStore()
    options = OwnerAnalyticsSyncOptions(
        lookback_days=settings.youtube.owner.lookback_days,
        reporting_lag_days=settings.youtube.owner.reporting_lag_days,
        max_videos=settings.youtube.owner.max_videos,
        refresh=refresh,
    )
    try:
        session = require_owner_credential_session(channel, credential_store=store)
        cached = load_reusable_owner_sync(
            channel,
            connection=session.connection,
            options=options,
        )
        if cached is not None:
            _progress(progress, "Reusing current owner analytics")
            return _result(cached, status="reused")

        api = api_factory(
            session.credential_json,
            num_retries=settings.youtube.max_retries,
        )
        try:
            synced = sync_owner_analytics(
                channel,
                connection=session.connection,
                api=api,
                options=options,
                progress=progress,
            )
            store.set(
                session.connection.credential_username,
                api.credential_json(),
            )
        finally:
            api.close()
        return _result(synced, status="synced")
    except (OwnerConnectionError, OwnerCredentialStoreError):
        return _unavailable(
            channel,
            "Owner analytics authorization is unavailable. Run: "
            f"obify youtube connect {channel.channel_id} --replace",
        )
    except (OwnerAnalyticsApiError, OwnerAnalyticsSyncError, OSError) as exc:
        return _unavailable(
            channel,
            "Owner analytics could not refresh; saved snapshots remain usable. Run: "
            f"obify youtube sync {channel.channel_id}. Details: {exc}",
        )


def _result(sync_result, *, status: OwnerAutoSyncStatus) -> OwnerAutoSyncResult:
    return OwnerAutoSyncResult(
        status=status,
        sync_id=sync_result.sync_id,
        captured_at=sync_result.captured_at,
        observation_window=sync_result.observation_window,
        video_count=len(sync_result.snapshots),
        country_count=len(sync_result.geography.countries),
    )


def _unavailable(channel: ChannelRef, warning: str) -> OwnerAutoSyncResult:
    return OwnerAutoSyncResult(status="unavailable", warning=warning)


def _progress(callback: OwnerSyncProgress | None, message: str) -> None:
    if callback is not None:
        callback(message)
