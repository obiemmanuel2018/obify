from __future__ import annotations

import os
import sys
import types
from pathlib import Path

import pytest

from obify.core.settings import FalProviderSettings, Settings
from obify.generation.errors import NonRetryableProviderError
from obify.generation.models import AssetType, GenerationJob
from obify.generation.providers import build_provider_registry
from obify.generation.providers.fal import FalImageProvider


PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


class _FakeResponse:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return PNG_BYTES


def test_fal_image_provider_writes_downloaded_image(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("OBIFY_FAL_KEY", "test-key")
    captured = {}

    def fake_subscribe(model_id, arguments):
        captured["model_id"] = model_id
        captured["arguments"] = arguments
        captured["fal_key"] = os.environ.get("FAL_KEY")
        return {
            "request_id": "req-123",
            "images": [{"url": "https://cdn.example.test/image.png"}],
        }

    fake_module = types.SimpleNamespace(subscribe=fake_subscribe)
    monkeypatch.setitem(sys.modules, "fal_client", fake_module)

    def fake_urlopen(request, timeout):
        captured["download_url"] = request.full_url
        captured["timeout"] = timeout
        return _FakeResponse()

    monkeypatch.setattr("obify.generation.providers.fal.urlopen", fake_urlopen)
    provider = FalImageProvider(
        FalProviderSettings(
            api_key_env="OBIFY_FAL_KEY",
            image_model="fal-ai/flux/dev",
            image_size="square_hd",
        )
    )
    output = tmp_path / "still.png"
    job = GenerationJob(
        scene_id="s1",
        asset_type=AssetType.STILL,
        output_path=output,
        model="fal-ai/custom",
        prompt="Premium sneaker",
        params={"size": "landscape_16_9", "negative_prompt": "blur", "seed": 42},
    )

    result = provider.generate_image(job)

    assert output.read_bytes() == PNG_BYTES
    assert result.provider_job_id == "req-123"
    assert captured["model_id"] == "fal-ai/custom"
    assert captured["arguments"] == {
        "prompt": "Premium sneaker",
        "image_size": "landscape_16_9",
        "num_images": 1,
        "negative_prompt": "blur",
        "seed": 42,
    }
    assert captured["fal_key"] == "test-key"
    assert captured["download_url"] == "https://cdn.example.test/image.png"
    assert captured["timeout"] == 120


def test_fal_image_provider_reports_queue_progress(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("OBIFY_FAL_KEY", "test-key")
    events = []
    captured = {}

    class Queued:
        position = 2

    class InProgress:
        logs = [{"message": "Rendering image"}]

    class Completed:
        logs = []

    def fake_subscribe(
        model_id,
        arguments,
        *,
        with_logs=False,
        on_enqueue=None,
        on_queue_update=None,
    ):
        captured["with_logs"] = with_logs
        if on_enqueue is not None:
            on_enqueue("req-progress")
        if on_queue_update is not None:
            on_queue_update(Queued())
            on_queue_update(InProgress())
            on_queue_update(Completed())
        return {
            "request_id": "req-progress",
            "images": [{"url": "https://cdn.example.test/image.png"}],
        }

    fake_module = types.SimpleNamespace(subscribe=fake_subscribe)
    monkeypatch.setitem(sys.modules, "fal_client", fake_module)
    monkeypatch.setattr("obify.generation.providers.fal.urlopen", lambda request, timeout: _FakeResponse())
    provider = FalImageProvider(FalProviderSettings(api_key_env="OBIFY_FAL_KEY"))

    provider.generate_image(
        GenerationJob(
            scene_id="s1",
            asset_type=AssetType.STILL,
            output_path=tmp_path / "still.png",
            prompt="Premium sneaker",
        ),
        progress_callback=events.append,
    )

    assert captured["with_logs"] is True
    stages = [event["stage"] for event in events]
    assert "request queued" in stages
    assert "request queued (position 2)" in stages
    assert "processing request: Rendering image" in stages
    assert "generation completed" in stages


def test_fal_image_provider_uploads_character_references(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("OBIFY_FAL_KEY", "test-key")
    captured = {"uploads": []}
    reference = tmp_path / "shiphrah.png"
    reference.write_bytes(PNG_BYTES)

    def fake_upload_file(path):
        captured["uploads"].append(path)
        return f"https://fal.storage/{path.name}"

    def fake_subscribe(model_id, arguments):
        captured["model_id"] = model_id
        captured["arguments"] = arguments
        return {
            "request_id": "req-ref-123",
            "images": [{"url": "https://cdn.example.test/image.png"}],
        }

    fake_module = types.SimpleNamespace(
        subscribe=fake_subscribe,
        upload_file=fake_upload_file,
    )
    monkeypatch.setitem(sys.modules, "fal_client", fake_module)

    def fake_urlopen(request, timeout):
        return _FakeResponse()

    monkeypatch.setattr("obify.generation.providers.fal.urlopen", fake_urlopen)
    provider = FalImageProvider(
        FalProviderSettings(
            api_key_env="OBIFY_FAL_KEY",
            image_model="fal-ai/reference-capable",
            image_reference_argument="reference_image_urls",
            image_reference_mode="list",
        )
    )
    output = tmp_path / "still.png"
    job = GenerationJob(
        scene_id="s1",
        asset_type=AssetType.STILL,
        output_path=output,
        prompt="Shiphrah in a courtyard",
        params={
            "characters": ["shiphrah"],
            "character_lock_strength": "high",
            "character_references_approved": True,
            "character_reference_images": [reference.resolve().as_posix()],
            "character_reference_prompts": [
                {"id": "shiphrah", "name": "Shiphrah", "prompt": "A Hebrew midwife."}
            ],
        },
    )

    result = provider.generate_image(job)

    assert result.provider_job_id == "req-ref-123"
    assert result.metadata["character_reference_count"] == 1
    assert captured["uploads"] == [reference.resolve()]
    assert captured["arguments"]["reference_image_urls"] == [
        "https://fal.storage/shiphrah.png"
    ]
    assert "Use the provided reference image(s)" in captured["arguments"]["prompt"]
    assert "Preserve the same face" in captured["arguments"]["prompt"]
    assert "Reference image labels:" in captured["arguments"]["prompt"]
    assert "1. Shiphrah" in captured["arguments"]["prompt"]


def test_fal_image_provider_uses_configured_reference_model_for_references(
    monkeypatch,
    tmp_path: Path,
):
    monkeypatch.setenv("OBIFY_FAL_KEY", "test-key")
    captured = {"uploads": []}
    reference = tmp_path / "shiphrah.png"
    reference.write_bytes(PNG_BYTES)

    def fake_upload_file(path):
        captured["uploads"].append(path)
        return f"https://fal.storage/{path.name}"

    def fake_subscribe(model_id, arguments):
        captured["model_id"] = model_id
        captured["arguments"] = arguments
        return {
            "request_id": "req-gpt-ref",
            "images": [{"url": "https://cdn.example.test/image.png"}],
        }

    fake_module = types.SimpleNamespace(
        subscribe=fake_subscribe,
        upload_file=fake_upload_file,
    )
    monkeypatch.setitem(sys.modules, "fal_client", fake_module)
    monkeypatch.setattr("obify.generation.providers.fal.urlopen", lambda request, timeout: _FakeResponse())
    provider = FalImageProvider(
        FalProviderSettings(
            api_key_env="OBIFY_FAL_KEY",
            image_model="openai/gpt-image-2",
            image_reference_model="openai/gpt-image-2/edit",
            image_reference_argument="image_urls",
            image_reference_mode="list",
        )
    )

    result = provider.generate_image(
        GenerationJob(
            scene_id="s1",
            asset_type=AssetType.STILL,
            output_path=tmp_path / "still.png",
            prompt="Shiphrah draws a line in the dust outside the temple.",
            params={"character_reference_images": [reference.resolve().as_posix()]},
        )
    )

    assert result.metadata["model_id"] == "openai/gpt-image-2/edit"
    assert captured["model_id"] == "openai/gpt-image-2/edit"
    assert captured["arguments"]["image_urls"] == ["https://fal.storage/shiphrah.png"]
    assert "Use the provided reference image(s)" in captured["arguments"]["prompt"]


def test_fal_image_provider_prefers_job_reference_model_for_references(
    monkeypatch,
    tmp_path: Path,
):
    monkeypatch.setenv("OBIFY_FAL_KEY", "test-key")
    reference = tmp_path / "shiphrah.png"
    reference.write_bytes(PNG_BYTES)
    captured = {}

    def fake_upload_file(path):
        return f"https://fal.storage/{path.name}"

    def fake_subscribe(model_id, arguments):
        captured["model_id"] = model_id
        return {
            "request_id": "req-channel-ref",
            "images": [{"url": "https://cdn.example.test/image.png"}],
        }

    fake_module = types.SimpleNamespace(
        subscribe=fake_subscribe,
        upload_file=fake_upload_file,
    )
    monkeypatch.setitem(sys.modules, "fal_client", fake_module)
    monkeypatch.setattr(
        "obify.generation.providers.fal.urlopen",
        lambda request, timeout: _FakeResponse(),
    )
    provider = FalImageProvider(
        FalProviderSettings(
            api_key_env="OBIFY_FAL_KEY",
            image_model="openai/gpt-image-2",
            image_reference_model="global/reference-model",
            image_reference_argument="image_urls",
            image_reference_mode="list",
        )
    )

    result = provider.generate_image(
        GenerationJob(
            scene_id="s1",
            asset_type=AssetType.STILL,
            output_path=tmp_path / "still.png",
            prompt="Shiphrah draws a line in the dust outside the temple.",
            params={
                "character_reference_images": [reference.resolve().as_posix()],
                "reference_model": "channel/reference-model",
            },
        )
    )

    assert result.metadata["model_id"] == "channel/reference-model"
    assert captured["model_id"] == "channel/reference-model"


def test_fal_image_provider_can_send_single_reference_argument(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("OBIFY_FAL_KEY", "test-key")
    reference = tmp_path / "shiphrah.png"
    reference.write_bytes(PNG_BYTES)
    captured = {}

    def fake_upload_file(path):
        return "https://fal.storage/shiphrah.png"

    def fake_subscribe(model_id, arguments):
        captured["arguments"] = arguments
        return {
            "request_id": "req-ref-single",
            "images": [{"url": "https://cdn.example.test/image.png"}],
        }

    fake_module = types.SimpleNamespace(
        subscribe=fake_subscribe,
        upload_file=fake_upload_file,
    )
    monkeypatch.setitem(sys.modules, "fal_client", fake_module)
    monkeypatch.setattr("obify.generation.providers.fal.urlopen", lambda request, timeout: _FakeResponse())
    provider = FalImageProvider(
        FalProviderSettings(
            api_key_env="OBIFY_FAL_KEY",
            image_reference_argument="image_url",
            image_reference_mode="single",
        )
    )

    provider.generate_image(
        GenerationJob(
            scene_id="s1",
            asset_type=AssetType.STILL,
            output_path=tmp_path / "still.png",
            prompt="Shiphrah in a courtyard",
            params={"character_reference_images": [reference.resolve().as_posix()]},
        )
    )

    assert captured["arguments"]["image_url"] == "https://fal.storage/shiphrah.png"


def test_fal_image_provider_retries_content_policy_without_references(
    monkeypatch,
    tmp_path: Path,
):
    monkeypatch.setenv("OBIFY_FAL_KEY", "test-key")
    reference = tmp_path / "shiphrah.png"
    reference.write_bytes(PNG_BYTES)
    calls = []

    def fake_upload_file(path):
        return f"https://fal.storage/{path.name}"

    def fake_subscribe(model_id, arguments):
        calls.append({"model_id": model_id, "arguments": arguments})
        if len(calls) == 1:
            raise RuntimeError(
                [
                    {
                        "loc": ["body", "prompt"],
                        "msg": "The content could not be processed because it contained material flagged by a content checker.",
                        "type": "content_policy_violation",
                    }
                ]
            )
        return {
            "request_id": "req-without-ref",
            "images": [{"url": "https://cdn.example.test/image.png"}],
        }

    fake_module = types.SimpleNamespace(
        subscribe=fake_subscribe,
        upload_file=fake_upload_file,
    )
    monkeypatch.setitem(sys.modules, "fal_client", fake_module)
    monkeypatch.setattr("obify.generation.providers.fal.urlopen", lambda request, timeout: _FakeResponse())
    provider = FalImageProvider(
        FalProviderSettings(
            api_key_env="OBIFY_FAL_KEY",
            image_model="openai/gpt-image-2",
            image_reference_model="openai/gpt-image-2/edit",
            image_reference_argument="image_urls",
        )
    )

    result = provider.generate_image(
        GenerationJob(
            scene_id="scene_04",
            asset_type=AssetType.STILL,
            output_path=tmp_path / "scene_04_clip_02.png",
            prompt="A sensitive scene prompt",
            params={
                "character_reference_images": [reference.resolve().as_posix()],
                "character_reference_prompts": [
                    {
                        "id": "Widow's Son",
                        "name": "Widow's Son",
                        "description": "The widow's young son.",
                        "prompt": "A small Phoenician boy in a simple cream linen shift.",
                        "visual_traits": {
                            "body_type": "very thin, fragile",
                            "skin": "Levantine bronze, notably pale and drawn from famine",
                            "depiction_rule": "never graphic or disturbing",
                        },
                    }
                ],
            },
        )
    )

    assert result.provider_job_id == "req-without-ref"
    assert result.metadata["model_id"] == "openai/gpt-image-2"
    assert result.metadata["character_reference_count"] == 0
    assert calls[0]["model_id"] == "openai/gpt-image-2/edit"
    assert calls[0]["arguments"]["image_urls"] == ["https://fal.storage/shiphrah.png"]
    assert "Use the provided reference image(s)" in calls[0]["arguments"]["prompt"]
    assert "Reference image labels:" in calls[0]["arguments"]["prompt"]
    assert "1. Widow's Son" in calls[0]["arguments"]["prompt"]
    assert calls[1]["model_id"] == "openai/gpt-image-2"
    assert "image_urls" not in calls[1]["arguments"]
    assert calls[1]["arguments"]["prompt"].startswith("A sensitive scene prompt")
    assert "Character identity notes" in calls[1]["arguments"]["prompt"]
    assert "not required subjects" in calls[1]["arguments"]["prompt"]
    assert "do not add characters" in calls[1]["arguments"]["prompt"]
    assert "Character: Widow's Son" in calls[1]["arguments"]["prompt"]
    assert "The widow's young son" in calls[1]["arguments"]["prompt"]
    assert "simple cream linen shift" in calls[1]["arguments"]["prompt"]
    assert "Visual traits: body_type: very thin, fragile" in calls[1]["arguments"]["prompt"]
    assert "depiction_rule: never graphic or disturbing" in calls[1]["arguments"]["prompt"]


def test_fal_image_provider_reports_content_policy_fix(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("OBIFY_FAL_KEY", "test-key")

    def fake_subscribe(model_id, arguments):
        del model_id, arguments
        raise RuntimeError(
            [
                {
                    "loc": ["body", "prompt"],
                    "msg": "The content could not be processed because it contained material flagged by a content checker.",
                    "type": "content_policy_violation",
                    "input": {"prompt": "raw provider prompt should not be repeated"},
                }
            ]
        )

    fake_module = types.SimpleNamespace(subscribe=fake_subscribe)
    monkeypatch.setitem(sys.modules, "fal_client", fake_module)
    provider = FalImageProvider(FalProviderSettings(api_key_env="OBIFY_FAL_KEY"))

    with pytest.raises(NonRetryableProviderError) as caught:
        provider.generate_image(
            GenerationJob(
                scene_id="scene_04",
                asset_type=AssetType.STILL,
                output_path=tmp_path / "scene_04_clip_02.png",
                prompt="A sensitive scene prompt",
            )
        )

    message = str(caught.value)
    assert "blocked by the provider content checker" in message
    assert "Revise the generation prompt and rerun this asset" in message
    assert "scene_04 still" in message
    assert "raw provider prompt should not be repeated" not in message


def test_fal_motion_provider_uploads_source_and_writes_downloaded_video(
    monkeypatch,
    tmp_path: Path,
):
    monkeypatch.setenv("OBIFY_FAL_KEY", "test-key")
    captured = {}

    source = tmp_path / "source.png"
    source.write_bytes(PNG_BYTES)

    def fake_upload_file(path):
        captured["upload_path"] = path
        return "https://fal.storage/source.png"

    def fake_subscribe(model_id, arguments):
        captured["model_id"] = model_id
        captured["arguments"] = arguments
        captured["fal_key"] = os.environ.get("FAL_KEY")
        return {
            "request_id": "req-motion-123",
            "video": {"url": "https://cdn.example.test/video.mp4"},
        }

    fake_module = types.SimpleNamespace(
        subscribe=fake_subscribe,
        upload_file=fake_upload_file,
    )
    monkeypatch.setitem(sys.modules, "fal_client", fake_module)

    def fake_urlopen(request, timeout):
        captured["download_url"] = request.full_url
        captured["accept"] = dict(request.header_items())["Accept"]
        captured["timeout"] = timeout
        return _FakeResponse()

    monkeypatch.setattr("obify.generation.providers.fal.urlopen", fake_urlopen)
    provider = FalImageProvider(
        FalProviderSettings(
            api_key_env="OBIFY_FAL_KEY",
            motion_model="fal-ai/kling-video/v2.1/master/image-to-video",
            motion_aspect_ratio="16:9",
            motion_cfg_scale=0.5,
        )
    )
    output = tmp_path / "motion.mp4"
    job = GenerationJob(
        scene_id="s1",
        asset_type=AssetType.MOTION,
        output_path=output,
        source_path=source,
        prompt="Slow luxury product push-in",
        params={
            "aspect_ratio": "16:9",
            "duration_sec": 5,
            "negative_prompt": "warped product",
            "seed": 99,
        },
    )

    result = provider.generate_video(job)

    assert output.read_bytes() == PNG_BYTES
    assert result.provider_job_id == "req-motion-123"
    assert captured["upload_path"] == source
    assert captured["model_id"] == "fal-ai/kling-video/v2.1/master/image-to-video"
    assert captured["arguments"] == {
        "prompt": "Slow luxury product push-in",
        "image_url": "https://fal.storage/source.png",
        "aspect_ratio": "16:9",
        "cfg_scale": 0.5,
        "generate_audio": False,
        "duration": "5",
        "negative_prompt": "warped product",
        "seed": 99,
    }
    assert captured["fal_key"] == "test-key"
    assert captured["download_url"] == "https://cdn.example.test/video.mp4"
    assert captured["accept"] == "video/*"
    assert captured["timeout"] == 120


def test_fal_motion_provider_builds_prompt_from_motion_intent(
    monkeypatch,
    tmp_path: Path,
):
    monkeypatch.setenv("OBIFY_FAL_KEY", "test-key")
    captured = {}

    source = tmp_path / "source.png"
    source.write_bytes(PNG_BYTES)

    fake_module = types.SimpleNamespace(
        subscribe=lambda model_id, arguments: captured.update(
            {"model_id": model_id, "arguments": arguments}
        )
        or {
            "request_id": "req-motion-intent",
            "video": {"url": "https://cdn.example.test/video.mp4"},
        },
        upload_file=lambda path: "https://fal.storage/source.png",
    )
    monkeypatch.setitem(sys.modules, "fal_client", fake_module)

    monkeypatch.setattr(
        "obify.generation.providers.fal.urlopen",
        lambda request, timeout: _FakeResponse(),
    )
    provider = FalImageProvider(
        FalProviderSettings(
            api_key_env="OBIFY_FAL_KEY",
            motion_model="fal-ai/kling-video/v2.1/master/image-to-video",
        )
    )
    job = GenerationJob(
        scene_id="s1",
        asset_type=AssetType.MOTION,
        output_path=tmp_path / "motion.mp4",
        source_path=source,
        prompt="Wide winter coastline keyframe.",
        params={
            "duration_sec": 5,
            "motion_intent": {
                "source": "ken_burns",
                "move": "pan",
                "direction": "right",
                "intensity": "subtle",
                "anchor": "horizon",
                "settle_last_sec": 1.0,
                "zoom_scale": 1.1,
                "parallax_strength": 0.35,
            },
        },
    )

    provider.generate_video(job)

    prompt = captured["arguments"]["prompt"]
    assert "Animate the provided still image" in prompt
    assert "Source image description: Wide winter coastline keyframe." in prompt
    assert "slow pan right" in prompt
    assert "horizon line" in prompt
    assert "Settle into a still final frame for the last 1 seconds." in prompt
    assert "do not add cuts, new events, text, logos, captions, subtitles, or watermarks" in prompt


def test_fal_video_provider_generates_text_video(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("OBIFY_FAL_KEY", "test-key")
    captured = {}

    def fake_subscribe(model_id, arguments):
        captured["model_id"] = model_id
        captured["arguments"] = arguments
        captured["fal_key"] = os.environ.get("FAL_KEY")
        return {
            "request_id": "req-video-123",
            "video": {"url": "https://cdn.example.test/seedance.mp4"},
        }

    fake_module = types.SimpleNamespace(
        subscribe=fake_subscribe,
        upload_file=lambda path: (_ for _ in ()).throw(AssertionError("upload_file should not be called")),
    )
    monkeypatch.setitem(sys.modules, "fal_client", fake_module)

    def fake_urlopen(request, timeout):
        captured["download_url"] = request.full_url
        captured["accept"] = dict(request.header_items())["Accept"]
        captured["timeout"] = timeout
        return _FakeResponse()

    monkeypatch.setattr("obify.generation.providers.fal.urlopen", fake_urlopen)
    provider = FalImageProvider(
        FalProviderSettings(
            api_key_env="OBIFY_FAL_KEY",
            video_model="bytedance/seedance-2.0/text-to-video",
            motion_aspect_ratio="16:9",
        )
    )
    output = tmp_path / "video.mp4"
    job = GenerationJob(
        scene_id="s1",
        asset_type=AssetType.VIDEO,
        output_path=output,
        prompt="A cinematic wide shot of a market street at dawn.",
        params={
            "aspect_ratio": "16:9",
            "duration_sec": 8,
            "resolution": "720p",
            "negative_prompt": "distorted faces",
            "seed": 42,
        },
    )

    result = provider.generate_video(job)

    assert output.read_bytes() == PNG_BYTES
    assert result.provider_job_id == "req-video-123"
    assert captured["model_id"] == "bytedance/seedance-2.0/text-to-video"
    assert captured["arguments"] == {
        "prompt": "A cinematic wide shot of a market street at dawn.",
        "aspect_ratio": "16:9",
        "generate_audio": False,
        "duration": 8,
        "resolution": "720p",
        "negative_prompt": "distorted faces",
        "seed": 42,
    }
    assert captured["fal_key"] == "test-key"
    assert captured["download_url"] == "https://cdn.example.test/seedance.mp4"
    assert captured["accept"] == "video/*"
    assert captured["timeout"] == 120


def test_fal_video_provider_generates_video_from_source_keyframe(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("OBIFY_FAL_KEY", "test-key")
    captured = {}
    source = tmp_path / "keyframe.png"
    source.write_bytes(PNG_BYTES)

    def fake_upload_file(path):
        captured["upload_path"] = path
        return "https://fal.storage/keyframe.png"

    def fake_subscribe(model_id, arguments):
        captured["model_id"] = model_id
        captured["arguments"] = arguments
        captured["fal_key"] = os.environ.get("FAL_KEY")
        return {
            "request_id": "req-video-i2v",
            "video": {"url": "https://cdn.example.test/i2v.mp4"},
        }

    fake_module = types.SimpleNamespace(
        subscribe=fake_subscribe,
        upload_file=fake_upload_file,
    )
    monkeypatch.setitem(sys.modules, "fal_client", fake_module)

    def fake_urlopen(request, timeout):
        captured["download_url"] = request.full_url
        captured["accept"] = dict(request.header_items())["Accept"]
        captured["timeout"] = timeout
        return _FakeResponse()

    monkeypatch.setattr("obify.generation.providers.fal.urlopen", fake_urlopen)
    provider = FalImageProvider(
        FalProviderSettings(
            api_key_env="OBIFY_FAL_KEY",
            motion_model="fal-ai/kling-video/v2.1/master/image-to-video",
            video_model="bytedance/seedance-2.0/text-to-video",
            motion_aspect_ratio="16:9",
            motion_cfg_scale=0.7,
        )
    )
    output = tmp_path / "video.mp4"
    job = GenerationJob(
        scene_id="s1",
        asset_type=AssetType.VIDEO,
        output_path=output,
        source_path=source,
        prompt="Slow handheld movement through the market.",
        params={
            "aspect_ratio": "16:9",
            "duration_sec": 8,
            "negative_prompt": "distorted faces",
            "seed": 42,
        },
    )

    result = provider.generate_video(job)

    assert output.read_bytes() == PNG_BYTES
    assert result.provider_job_id == "req-video-i2v"
    assert result.metadata["generation_mode"] == "image_to_video"
    assert captured["model_id"] == "fal-ai/kling-video/v2.1/master/image-to-video"
    assert captured["upload_path"] == source
    assert captured["arguments"] == {
        "prompt": "Slow handheld movement through the market.",
        "image_url": "https://fal.storage/keyframe.png",
        "aspect_ratio": "16:9",
        "cfg_scale": 0.7,
        "generate_audio": False,
        "duration": "10",
        "negative_prompt": "distorted faces",
        "seed": 42,
    }
    assert captured["fal_key"] == "test-key"
    assert captured["download_url"] == "https://cdn.example.test/i2v.mp4"
    assert captured["accept"] == "video/*"
    assert captured["timeout"] == 120


def test_fal_image_provider_requires_api_key(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("FAL_KEY", raising=False)
    provider = FalImageProvider(FalProviderSettings())
    job = GenerationJob(
        scene_id="s1",
        asset_type=AssetType.STILL,
        output_path=tmp_path / "still.png",
        prompt="Premium sneaker",
    )

    with pytest.raises(NonRetryableProviderError, match="missing API key"):
        provider.generate_image(job)


def test_build_provider_registry_registers_fal_image_provider():
    registry = build_provider_registry(Settings(), include_fal=True)
    job = GenerationJob(
        scene_id="s1",
        asset_type=AssetType.STILL,
        output_path=Path("still.png"),
        provider="fal",
        prompt="Premium sneaker",
    )

    assert isinstance(registry.provider_for(job), FalImageProvider)


def test_build_provider_registry_registers_fal_motion_provider():
    registry = build_provider_registry(Settings(), include_fal=True)
    job = GenerationJob(
        scene_id="s1",
        asset_type=AssetType.MOTION,
        output_path=Path("motion.mp4"),
        source_path=Path("still.png"),
        provider="fal",
        prompt="Slow push-in.",
    )

    assert isinstance(registry.provider_for(job), FalImageProvider)
