from __future__ import annotations

import yaml

from obify.app.cli.commands import _channel_config, _channel_yaml_template
from obify.app.production import load_generation_policy


def test_channel_scaffold_uses_current_output_contract_and_readable_nested_settings() -> None:
    config = _channel_config(channel_id="the-footnoted", name="The Footnoted")

    scaffold = _channel_yaml_template(config)
    parsed = yaml.safe_load(scaffold)

    assert "Replace these two starter values" in scaffold
    assert "image_size:" not in scaffold
    assert "neutral | warm | cool | vivid | archive" in scaffold
    assert "cut | soft | dark | story" in scaffold
    assert parsed["output"] == {"aspect": "landscape", "quality": "2k", "fps": 30}
    assert parsed["render"] == {"color_preset": "neutral", "transition_preset": "story"}
    assert parsed["models"]["creative"]["roles"]["publisher"]["max_output_tokens"] == 12_288
    assert parsed["agents"]["prompt_cache"] == {
        "enabled": True,
        "ttl": "1h",
        "openai_retention": "24h",
    }
    assert parsed["quality"]["script_narrative"] == {
        "enabled": True,
        "rewrite_attempts": 3,
        "block_on_unresolved": False,
    }
    assert parsed["agents"]["roles"]["quality_reviewer"] is True

    policy = load_generation_policy(parsed)
    assert policy.output.width == 1920
    assert policy.output.height == 1080
    assert policy.image.arguments["image_size"] == {"width": 1920, "height": 1080}
