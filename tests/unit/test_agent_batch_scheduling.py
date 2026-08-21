from __future__ import annotations

import time
from threading import Lock

import pytest

from obify.pipeline.stages.prepare.motion import motion_stage


def test_motion_batch_scheduler_stops_submitting_after_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started: list[int] = []
    lock = Lock()

    def fake_batch(*args: object, batch_index: int, **kwargs: object) -> dict:
        del args, kwargs
        with lock:
            started.append(batch_index)
        if batch_index == 1:
            raise RuntimeError("batch failed")
        time.sleep(0.03)
        return {str(batch_index): {"status": "ready"}}

    monkeypatch.setattr(motion_stage, "_run_motion_direction_batch", fake_batch)

    with pytest.raises(RuntimeError, match="batch failed"):
        motion_stage._run_parallel_motion_direction_batches(
            None,
            None,
            batches=((), (), (), (), ()),
            max_workers=2,
            assets_by_clip={},
            capabilities=None,
        )

    assert set(started).issubset({1, 2})
    assert 1 in started


def test_motion_batch_scheduler_preserves_batch_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_batch(*args: object, batch_index: int, **kwargs: object) -> dict:
        del args, kwargs
        time.sleep(0.01 * (5 - batch_index))
        return {str(batch_index): {"status": "ready"}}

    monkeypatch.setattr(motion_stage, "_run_motion_direction_batch", fake_batch)

    results = motion_stage._run_parallel_motion_direction_batches(
        None,
        None,
        batches=((), (), (), ()),
        max_workers=2,
        assets_by_clip={},
        capabilities=None,
    )

    assert tuple(next(iter(result)) for result in results) == ("1", "2", "3", "4")


def test_motion_batch_scheduler_publishes_completed_batch_before_later_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    published: list[tuple[int, dict[str, dict[str, object]]]] = []

    def fake_batch(
        *args: object, batch_index: int, **kwargs: object
    ) -> dict[str, dict[str, object]]:
        del args, kwargs
        if batch_index == 2:
            raise RuntimeError("batch failed")
        return {f"clip-{batch_index:03d}": {"clip_id": f"clip-{batch_index:03d}"}}

    monkeypatch.setattr(motion_stage, "_run_motion_direction_batch", fake_batch)

    with pytest.raises(RuntimeError, match="batch failed"):
        motion_stage._run_parallel_motion_direction_batches(
            None,
            None,
            batches=((), (), ()),
            max_workers=1,
            assets_by_clip={},
            capabilities=None,
            on_batch_result=lambda index, result: published.append((index, result)),
        )

    assert published == [(0, {"clip-001": {"clip_id": "clip-001"}})]
