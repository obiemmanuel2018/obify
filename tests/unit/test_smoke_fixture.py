from pathlib import Path

from obify.generation import AssetType, plan_generation
from obify.planning import build_production_plan
from obify.cli.main import cli
from click.testing import CliRunner


def test_smoke_fixture_covers_full_generation_pipeline():
    video_dir = Path("examples/smoke-video")

    plan = plan_generation(video_dir)

    assert [job.asset_type for job in plan.jobs] == [
        AssetType.STILL,
        AssetType.VOICEOVER,
        AssetType.MOTION,
        AssetType.MUSIC,
        AssetType.SFX,
    ]
    assert {job.provider for job in plan.jobs} == {
        "fal",
        "elevenlabs",
        "elevenlabs_music",
        "elevenlabs_sfx",
    }
    motion = plan.jobs_for(AssetType.MOTION)[0]
    assert "duration_sec" not in motion.params
    assert motion.params["clip_id"] == "scene-01_clip_01"


def test_smoke_command_dry_run_is_free():
    runner = CliRunner()

    result = runner.invoke(cli, ["smoke", "run"])

    assert result.exit_code == 0, result.output
    assert "Dry run only" in result.output
    assert "obify smoke run" in result.output
    assert "obify generate all" in result.output


def test_script_plan_smoke_fixture_compiles():
    video_dir = Path("examples/script-first-video")

    plan = build_production_plan(video_dir)

    assert plan.title == "Obify Script First Example"
    assert len(plan.scenes) == 1
    assert plan.scenes[0].voiceover.provider == "elevenlabs"
    assert plan.scenes[0].still is not None
    assert plan.scenes[0].motion is not None
    assert plan.scenes[0].music is not None
    assert plan.scenes[0].sfx is not None


def test_plan_smoke_dry_run_is_free():
    runner = CliRunner()

    result = runner.invoke(cli, ["plan", "smoke"])

    assert result.exit_code == 0, result.output
    assert "Planning smoke:" in result.output
    assert "Plan smoke:" in result.output
    assert "wrote:" in result.output
