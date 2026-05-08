from pathlib import Path
from obify.renderers.base import FakeRenderer, RenderRequest
from obify.core.models import (
    AudioSettings, OutputSettings, Scene, SceneList, StillVisual, VisualClip,
)


def _scene_list(tmp_path: Path) -> SceneList:
    return SceneList(
        title="T", slug="t",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=[Scene(
            id="s1", start_sec=0.0, duration_sec=2.0,
            voiceover_path=tmp_path / "vo.mp3",
            visuals=[VisualClip(visual=StillVisual(path=tmp_path / "img.png", ken_burns=None), duration_sec=None)],
            transition_in=None,
        )],
        audio=AudioSettings(music=[], voiceover_gain_db=0.0),
        intro=None, outro=None,
    )


def test_fake_renderer_produces_marker_file(tmp_path: Path):
    sl = _scene_list(tmp_path)
    out = tmp_path / "output" / "t.mp4"
    r = FakeRenderer()
    result = r.render(RenderRequest(scene_list=sl, output_path=out))
    assert result == out
    assert out.exists()
    content = out.read_text(encoding="utf-8")
    assert "FAKE_RENDER" in content
    assert "t" in content  # slug embedded


def test_fake_renderer_creates_parent_dir(tmp_path: Path):
    sl = _scene_list(tmp_path)
    out = tmp_path / "deeply" / "nested" / "output.mp4"
    FakeRenderer().render(RenderRequest(scene_list=sl, output_path=out))
    assert out.exists()
