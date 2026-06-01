from pathlib import Path
import json
from shutil import copytree

from obify.core.assembler import assemble
from obify.core.manifest import load_manifest
from obify.core.settings import Settings
from obify.planning import build_production_plan, manifest_from_plan
from obify.planning.development import develop_story, parse_story_file, render_developed_script
from obify.planning.script import parse_script_file, validate_script
from obify.planning.script.parser import parse_script
from obify.services.presentation import prepare_presentation


def test_script_first_example_validates_and_compiles():
    video_dir = Path("examples/script-first-video")
    document = parse_script_file(video_dir / "script.md")
    issues = validate_script(document)

    assert [issue for issue in issues if issue.level == "error"] == []

    plan = build_production_plan(video_dir, planner="deterministic")
    manifest = manifest_from_plan(plan)

    assert plan.title == "Obify Script First Example"
    assert plan.scenes[0].voiceover.provider == "elevenlabs"
    assert plan.scenes[0].still is not None
    assert plan.scenes[0].motion is not None
    assert plan.scenes[0].music is not None
    assert plan.scenes[0].sfx is not None
    assert manifest.slug == "obify-script-first-example"
    assert len(manifest.scenes) == 1


def test_story_development_example_can_create_valid_script():
    story_path = Path("examples/story-development-video/story.md")
    request = parse_story_file(story_path)
    developed = develop_story(request)
    rendered = render_developed_script(developed)
    document = parse_script(rendered)
    issues = validate_script(document)

    assert request.title == "The Lamp At The Door"
    assert document.title == "The Lamp At The Door"
    assert len(document.scenes) >= 3
    assert [issue for issue in issues if issue.level == "error"] == []
    assert all(scene.voiceover.strip() for scene in document.scenes)
    assert all(scene.visual for scene in document.scenes)


def test_remotion_documentary_demo_is_review_ready(tmp_path: Path):
    source = Path("examples/remotion-documentary-demo")
    video_dir = tmp_path / "remotion-documentary-demo"
    copytree(source, video_dir)

    manifest = load_manifest(video_dir / "manifest.yaml")
    scene_list = assemble(video_dir / "manifest.yaml", settings=Settings())
    prepared = prepare_presentation(video_dir, settings=Settings())

    assert manifest.slug == "archive-that-changed-the-trial"
    assert len(manifest.scenes) == 6
    assert len(scene_list.scenes) == 6
    assert scene_list.total_duration_sec == 27
    assert {
        scene.pattern
        for scene in prepared.plan.scenes
    } >= {"chapter_card", "archive_focus", "evidence_split", "full_frame_visual"}
    assert len(list(source.glob("assets/stills/*.png"))) == 8


def test_codex_plugin_structure_is_valid():
    plugin_dir = Path("plugins/obify")
    manifest_path = plugin_dir / ".codex-plugin" / "plugin.json"
    mcp_path = plugin_dir / ".mcp.json"
    skill_path = plugin_dir / "skills" / "obify" / "SKILL.md"
    marketplace_path = Path(".agents/plugins/marketplace.json")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    mcp_config = json.loads(mcp_path.read_text(encoding="utf-8"))
    skill = skill_path.read_text(encoding="utf-8")
    marketplace = json.loads(marketplace_path.read_text(encoding="utf-8"))

    assert manifest["name"] == "obify"
    assert manifest["skills"] == "./skills/"
    assert manifest["mcpServers"] == "./.mcp.json"
    assert manifest["interface"]["displayName"] == "Obify"
    assert mcp_config["mcpServers"]["obify"]["command"] == "python"
    assert mcp_config["mcpServers"]["obify"]["args"] == ["-m", "obify.mcp.server"]
    assert skill.startswith("---\nname: obify-production\n")
    assert "list_channels" in skill
    assert "create_episode" in skill
    assert "rename_episode" in skill
    assert "update_episode_metadata" in skill
    assert "resolve_project" in skill
    assert "confirm_paid_generation=True" in skill
    assert marketplace["plugins"][0]["source"]["path"] == "./plugins/obify"
