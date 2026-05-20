from pathlib import Path

from obify.planning import build_production_plan, manifest_from_plan
from obify.planning.script import parse_script_file, validate_script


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
