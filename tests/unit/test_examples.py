from pathlib import Path

from obify.planning import build_production_plan, manifest_from_plan
from obify.planning.development import develop_story, parse_story_file, render_developed_script
from obify.planning.script import parse_script_file, validate_script
from obify.planning.script.parser import parse_script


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
