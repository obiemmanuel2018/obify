import json
import sys
import types
from pathlib import Path

import pytest
import yaml

from obify.core.assembler import assemble
from obify.core.settings import AfterEffectsSettings, Settings
from obify.renderers.base import FakeRenderer, RenderRequest
from obify.renderers.after_effects.renderer import AfterEffectsRenderer
from obify.services.rendering import _select_renderer


def test_after_effects_renderer_reports_missing_optional_dependency(monkeypatch):
    monkeypatch.setattr("importlib.util.find_spec", lambda name: None)

    with pytest.raises(RuntimeError, match=r"pip install -e \.\[after-effects\]"):
        AfterEffectsRenderer()


def test_after_effects_renderer_registered_when_dependency_available(monkeypatch):
    monkeypatch.setattr("importlib.util.find_spec", lambda name: object())
    templates_dir = Path("C:/obify/templates")

    renderer = _select_renderer(
        "after_effects",
        settings=Settings(
            after_effects=AfterEffectsSettings(
                app_exe="C:/Adobe/AfterFX.exe",
                aerender_exe="C:/Adobe/aerender.exe",
                templates_dir=templates_dir,
            )
        ),
    )

    assert isinstance(renderer, AfterEffectsRenderer)
    assert renderer.app_exe == "C:/Adobe/AfterFX.exe"
    assert renderer.aerender_exe == "C:/Adobe/aerender.exe"
    assert renderer.templates_dir == templates_dir
    assert renderer.content_root == Settings().content_root


def test_after_effects_renderer_renders_with_fake_automation_client(tmp_path: Path, monkeypatch):
    content = tmp_path / "content"
    video = _write_episode(content)
    templates = tmp_path / "templates"
    _write_template(templates / "cinematic-doc")
    settings = Settings(
        content_root=content,
        after_effects=AfterEffectsSettings(
            templates_dir=templates,
            template="cinematic-doc",
        ),
    )
    scene_list = assemble(
        video / "manifest.yaml",
        settings=settings,
    )
    monkeypatch.setitem(sys.modules, "ae_automation", _fake_ae_module())

    renderer = AfterEffectsRenderer(
        templates_dir=templates,
        content_root=content,
        template="cinematic-doc",
        require_dependency=False,
    )
    output = renderer.render(
        RenderRequest(
            scene_list=scene_list,
            output_path=video / "output" / "episode-one.mp4",
            video_dir=video,
        )
    )

    report = json.loads((video / "cache" / "ae" / "render-report.json").read_text())
    config = json.loads((video / "cache" / "ae" / "render-config.json").read_text())
    assert output == video / "output" / "episode-one.mp4"
    assert output.read_bytes() == b"fake mp4"
    assert report["status"] == "succeeded"
    assert report["template_id"] == "cinematic-doc"
    assert config["replacements"][0]["value"] == "Opening Hook"


def test_after_effects_renderer_reads_template_from_episode_config(
    tmp_path: Path,
    monkeypatch,
):
    content = tmp_path / "content"
    video = _write_episode(content)
    (video / "obify.yaml").write_text(
        "after_effects:\n  template: cinematic-doc\n",
        encoding="utf-8",
    )
    templates = tmp_path / "templates"
    _write_template(templates / "cinematic-doc")
    settings = Settings(
        content_root=content,
        after_effects=AfterEffectsSettings(templates_dir=templates),
    )
    scene_list = assemble(
        video / "manifest.yaml",
        settings=settings,
    )
    monkeypatch.setitem(sys.modules, "ae_automation", _fake_ae_module())

    renderer = AfterEffectsRenderer(
        templates_dir=templates,
        content_root=content,
        require_dependency=False,
    )
    renderer.render(
        RenderRequest(
            scene_list=scene_list,
            output_path=video / "output" / "episode-one.mp4",
            video_dir=video,
        )
    )

    report = json.loads((video / "cache" / "ae" / "render-report.json").read_text())
    assert report["status"] == "succeeded"
    assert report["template_id"] == "cinematic-doc"


def test_after_effects_renderer_reads_template_from_channel_config(
    tmp_path: Path,
    monkeypatch,
):
    content = tmp_path / "content"
    video = _write_episode(content)
    channel = video.parents[1]
    (channel / "channel.yaml").write_text(
        "render:\n"
        "  renderer: after_effects\n"
        "  template: channel-template\n"
        "  mode: hybrid\n"
        "  adapter: cinematic-documentary\n",
        encoding="utf-8",
    )
    templates = tmp_path / "templates"
    _write_template(templates / "channel-template", template_id="channel-template", render_mode="hybrid")
    settings = Settings(content_root=content, after_effects=AfterEffectsSettings(templates_dir=templates))
    scene_list = assemble(video / "manifest.yaml", settings=settings)
    monkeypatch.setitem(sys.modules, "ae_automation", _fake_ae_module())

    renderer = AfterEffectsRenderer(
        templates_dir=templates,
        content_root=content,
        base_renderer=FakeRenderer(),
        require_dependency=False,
    )
    renderer.render(
        RenderRequest(scene_list=scene_list, output_path=video / "output" / "episode-one.mp4", video_dir=video)
    )

    report = json.loads((video / "cache" / "ae" / "render-report.json").read_text())
    assert report["template_id"] == "channel-template"
    assert report["render_mode"] == "hybrid"
    assert report["adapter"]["id"] == "cinematic-documentary"
    assert report["adapter"]["version"] == "1.0.0"
    assert report["smoke"]["status"] == "missing"


def test_after_effects_renderer_episode_config_overrides_channel_template(
    tmp_path: Path,
    monkeypatch,
):
    content = tmp_path / "content"
    video = _write_episode(content)
    channel = video.parents[1]
    (channel / "channel.yaml").write_text(
        "render:\n  renderer: after_effects\n  template: channel-template\n",
        encoding="utf-8",
    )
    (video / "obify.yaml").write_text(
        "render:\n  template: episode-template\n",
        encoding="utf-8",
    )
    templates = tmp_path / "templates"
    _write_template(templates / "channel-template", template_id="channel-template")
    _write_template(templates / "episode-template", template_id="episode-template")
    settings = Settings(content_root=content, after_effects=AfterEffectsSettings(templates_dir=templates))
    scene_list = assemble(video / "manifest.yaml", settings=settings)
    monkeypatch.setitem(sys.modules, "ae_automation", _fake_ae_module())

    renderer = AfterEffectsRenderer(templates_dir=templates, content_root=content, require_dependency=False)
    renderer.render(
        RenderRequest(scene_list=scene_list, output_path=video / "output" / "episode-one.mp4", video_dir=video)
    )

    report = json.loads((video / "cache" / "ae" / "render-report.json").read_text())
    assert report["template_id"] == "episode-template"


def test_after_effects_renderer_preserves_report_on_client_failure(
    tmp_path: Path,
    monkeypatch,
):
    content = tmp_path / "content"
    video = _write_episode(content)
    templates = tmp_path / "templates"
    _write_template(templates / "cinematic-doc")
    settings = Settings(
        content_root=content,
        after_effects=AfterEffectsSettings(templates_dir=templates),
    )
    scene_list = assemble(
        video / "manifest.yaml",
        settings=settings,
    )
    monkeypatch.setitem(sys.modules, "ae_automation", _fake_ae_module(fail=True))

    renderer = AfterEffectsRenderer(
        templates_dir=templates,
        content_root=content,
        template="cinematic-doc",
        require_dependency=False,
    )

    with pytest.raises(RuntimeError, match="AE failed"):
        renderer.render(
            RenderRequest(
                scene_list=scene_list,
                output_path=video / "output" / "episode-one.mp4",
                video_dir=video,
            )
        )

    report = json.loads((video / "cache" / "ae" / "render-report.json").read_text())
    assert report["status"] == "failed"
    assert report["config_path"].endswith("cache\\ae\\render-config.json") or report[
        "config_path"
    ].endswith("cache/ae/render-config.json")
    assert "AE failed" in report["errors"][0]
    assert report["failures"][0]["code"] == "unknown"
    assert "manual_template_fix" in report["failures"][0]["repair_actions"]
    assert report["repair_attempts"][0]["status"] == "recommended"


def test_after_effects_renderer_classifies_missing_footage_failure(
    tmp_path: Path,
    monkeypatch,
):
    content = tmp_path / "content"
    video = _write_episode(content)
    templates = tmp_path / "templates"
    _write_template(templates / "cinematic-doc")
    settings = Settings(
        content_root=content,
        after_effects=AfterEffectsSettings(templates_dir=templates),
    )
    scene_list = assemble(video / "manifest.yaml", settings=settings)
    monkeypatch.setitem(
        sys.modules,
        "ae_automation",
        _fake_ae_module(fail=True, fail_message="missing footage: assets/stills/scene-01.png"),
    )

    renderer = AfterEffectsRenderer(
        templates_dir=templates,
        content_root=content,
        template="cinematic-doc",
        require_dependency=False,
    )

    with pytest.raises(RuntimeError, match="missing footage"):
        renderer.render(
            RenderRequest(scene_list=scene_list, output_path=video / "output" / "episode-one.mp4", video_dir=video)
        )

    report = json.loads((video / "cache" / "ae" / "render-report.json").read_text())
    assert report["failures"][0]["code"] == "missing_footage"
    assert "relink_footage" in report["failures"][0]["repair_actions"]
    assert report["repair_attempts"][0]["action"] == "relink_footage"


def test_after_effects_renderer_hybrid_preserves_base_and_records_passes(
    tmp_path: Path,
    monkeypatch,
):
    content = tmp_path / "content"
    video = _write_episode(content)
    templates = tmp_path / "templates"
    _write_template(templates / "hybrid-title", template_id="hybrid-title", render_mode="hybrid")
    settings = Settings(content_root=content, after_effects=AfterEffectsSettings(templates_dir=templates))
    scene_list = assemble(video / "manifest.yaml", settings=settings)
    monkeypatch.setitem(sys.modules, "ae_automation", _fake_ae_module())

    renderer = AfterEffectsRenderer(
        templates_dir=templates,
        content_root=content,
        template="hybrid-title",
        base_renderer=FakeRenderer(),
        require_dependency=False,
    )
    output = renderer.render(
        RenderRequest(scene_list=scene_list, output_path=video / "output" / "episode-one.mp4", video_dir=video)
    )

    report = json.loads((video / "cache" / "ae" / "render-report.json").read_text())
    config = json.loads((video / "cache" / "ae" / "render-config.json").read_text())
    assert output.read_text(encoding="utf-8").startswith("FAKE_RENDER")
    assert (video / "cache" / "build" / "base.mp4").exists()
    assert (video / "cache" / "build" / "final.mp4").exists()
    assert (video / "cache" / "ae" / "title-cards" / "hybrid-title.mp4").exists()
    assert report["status"] == "succeeded"
    assert report["render_mode"] == "hybrid"
    assert [item["name"] for item in report["passes"]] == [
        "ffmpeg_base",
        "after_effects_hybrid_pass",
        "ffmpeg_finalize",
    ]
    assert config["render_mode"] == "hybrid"
    assert config["intermediates"]["base_video"].endswith("cache\\build\\base.mp4") or config[
        "intermediates"
    ]["base_video"].endswith("cache/build/base.mp4")


def test_after_effects_renderer_hybrid_can_fallback_when_title_pass_fails(
    tmp_path: Path,
    monkeypatch,
):
    content = tmp_path / "content"
    video = _write_episode(content)
    templates = tmp_path / "templates"
    _write_template(templates / "hybrid-title", template_id="hybrid-title", render_mode="hybrid")
    settings = Settings(content_root=content, after_effects=AfterEffectsSettings(templates_dir=templates))
    scene_list = assemble(video / "manifest.yaml", settings=settings)
    monkeypatch.setitem(sys.modules, "ae_automation", _fake_ae_module(fail=True))

    renderer = AfterEffectsRenderer(
        templates_dir=templates,
        content_root=content,
        template="hybrid-title",
        base_renderer=FakeRenderer(),
        require_dependency=False,
    )
    renderer.render(
        RenderRequest(scene_list=scene_list, output_path=video / "output" / "episode-one.mp4", video_dir=video)
    )

    report = json.loads((video / "cache" / "ae" / "render-report.json").read_text())
    assert report["status"] == "succeeded"
    assert report["passes"][1]["status"] == "failed"
    assert report["passes"][1]["failures"][0]["code"] == "unknown"
    assert any(
        attempt["action"] == "fallback_to_ffmpeg" and attempt["status"] == "applied"
        for attempt in report["repair_attempts"]
    )
    assert report["passes"][2]["strategy"] == "base_passthrough"
    assert (video / "output" / "episode-one.mp4").read_text(encoding="utf-8").startswith("FAKE_RENDER")


def test_after_effects_renderer_overlay_blocks_when_pass_fails(
    tmp_path: Path,
    monkeypatch,
):
    content = tmp_path / "content"
    video = _write_episode(content)
    templates = tmp_path / "templates"
    _write_template(templates / "overlay-pack", template_id="overlay-pack", render_mode="overlay")
    settings = Settings(content_root=content, after_effects=AfterEffectsSettings(templates_dir=templates))
    scene_list = assemble(video / "manifest.yaml", settings=settings)
    monkeypatch.setitem(sys.modules, "ae_automation", _fake_ae_module(fail=True))

    renderer = AfterEffectsRenderer(
        templates_dir=templates,
        content_root=content,
        template="overlay-pack",
        base_renderer=FakeRenderer(),
        optional_overlay_passes=False,
        require_dependency=False,
    )

    with pytest.raises(RuntimeError, match="AE failed"):
        renderer.render(
            RenderRequest(scene_list=scene_list, output_path=video / "output" / "episode-one.mp4", video_dir=video)
        )

    report = json.loads((video / "cache" / "ae" / "render-report.json").read_text())
    assert report["status"] == "failed"
    assert report["render_mode"] == "overlay"
    assert any(
        attempt["action"] == "fallback_to_ffmpeg" and attempt["status"] == "skipped"
        for attempt in report["repair_attempts"]
    )
    assert (video / "cache" / "build" / "base.mp4").exists()
    assert not (video / "output" / "episode-one.mp4").exists()


def _write_template(
    root: Path,
    *,
    template_id: str = "cinematic-doc",
    render_mode: str = "after_effects",
) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "fonts").mkdir()
    (root / "assets").mkdir()
    (root / "project.aep").write_bytes(b"ae project")
    (root / "preview.png").write_bytes(b"preview")
    (root / "template.obify.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "id": template_id,
                "name": "Cinematic Doc",
                "ae_project": "project.aep",
                "entry_comp": "Main Render",
                "render_mode": render_mode,
                "preview": "preview.png",
                "slots": [
                    {"id": "title", "kind": "text", "layer": "Title", "required": True},
                    {"id": "hero-image", "kind": "image", "layer": "Hero Placeholder"},
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    (root / "cache").mkdir(exist_ok=True)
    (root / "cache" / "inspection.json").write_text(
        json.dumps(
            {
                "version": 1,
                "template_id": template_id,
                "status": "inspected",
                "compositions": [
                    {
                        "name": "Main Render",
                        "width": 1920,
                        "height": 1080,
                        "duration_sec": 5.0,
                        "framerate": 30,
                        "layers": [
                            {"index": 1, "name": "Title", "type": "text"},
                            {"index": 2, "name": "Hero Placeholder", "type": "footage"},
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (root / "template.mapping.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "template_id": template_id,
                "render_comp": "Main Render",
                "render_modes": [render_mode],
                "duration_behavior": "fit_scene",
                "slots": [
                    {
                        "slot_id": "title",
                        "kind": "text",
                        "comp": "Main Render",
                        "layer": "Title",
                        "required": True,
                    },
                    {
                        "slot_id": "hero-image",
                        "kind": "image",
                        "layer_path": "Main Render/Hero Placeholder",
                    },
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )


def _write_episode(root: Path) -> Path:
    video = root / "channels" / "show" / "videos" / "episode-01"
    (video / "assets" / "stills").mkdir(parents=True, exist_ok=True)
    (video / "assets" / "stills" / "scene-01.png").write_bytes(b"image")
    (video / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "Episode One",
                "slug": "episode-one",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "scene-01",
                        "duration_sec": 5.0,
                        "title_card": "Opening Hook",
                        "visual": {
                            "type": "still",
                            "path": "assets/stills/scene-01.png",
                        },
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return video


def _fake_ae_module(*, fail: bool = False, fail_message: str = "AE failed"):
    class Client:
        def startBot(self, config_path: str):
            if fail:
                raise RuntimeError(fail_message)
            config = json.loads(Path(config_path).read_text(encoding="utf-8"))
            output_path = Path(config["output"]["path"])
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(b"fake mp4")
            return {"ok": True}

    return types.SimpleNamespace(Client=Client)
