from pathlib import Path

import pytest
import yaml

from obify.generation.batch import generate_channel_assets
from obify.generation.errors import GenerationCostError
from obify.generation.providers import fake_provider_registry


def _write_video(channel: Path, slug: str) -> Path:
    video = channel / "videos" / slug
    (video / "assets" / "voiceover").mkdir(parents=True)
    (video / "assets" / "stills").mkdir(parents=True)
    (video / "assets" / "motion").mkdir(parents=True)
    (video / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": slug,
                "slug": slug,
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "s1",
                        "voiceover": {
                            "type": "generated",
                            "output": "assets/voiceover/s1.mp3",
                            "generation": {"provider": "fake", "text": "Hello."},
                        },
                        "still": {
                            "type": "generated",
                            "output": "assets/stills/s1.png",
                            "generation": {"provider": "fake", "prompt": "Product"},
                        },
                        "visual": {
                            "type": "generated_motion",
                            "source": "assets/stills/s1.png",
                            "output": "assets/motion/s1.mp4",
                            "generation": {"provider": "fake", "preset": "slow_product_push"},
                        },
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return video


def test_generate_channel_assets_runs_all_videos(tmp_path: Path):
    channel = tmp_path / "channel"
    (channel / "videos").mkdir(parents=True)
    first = _write_video(channel, "first")
    second = _write_video(channel, "second")

    result = generate_channel_assets(
        channel,
        providers=fake_provider_registry(),
        provider_override="fake",
    )

    assert result.ok
    assert len(result.items) == 2
    assert (first / "assets" / "motion" / "s1.mp4").exists()
    assert (second / "assets" / "motion" / "s1.mp4").exists()


def test_generate_channel_assets_blocks_when_cost_exceeds_limit(tmp_path: Path):
    channel = tmp_path / "channel"
    (channel / "videos").mkdir(parents=True)
    video = _write_video(channel, "first")

    with pytest.raises(GenerationCostError, match="batch generation cost"):
        generate_channel_assets(
            channel,
            providers=fake_provider_registry(),
            provider_override="fake",
            max_cost_usd=0.01,
        )

    assert not (video / "assets" / "motion" / "s1.mp4").exists()
