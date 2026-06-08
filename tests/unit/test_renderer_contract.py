from pathlib import Path
from obify.renderers.base import FakeRenderer, RenderRequest
from obify.renderers.remotion.contract import build_presentation_contract
from obify.core.models import (
    AudioSettings, OutputSettings, Scene, SceneList, StillVisual, TextOverlay, VideoVisual, VisualClip,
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


def test_presentation_contract_sanitizes_screen_copy(tmp_path: Path):
    visual_path = tmp_path / "img.png"
    sl = SceneList(
        title="T",
        slug="t",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=[
            Scene(
                id="scene_01",
                start_sec=0.0,
                duration_sec=4.0,
                voiceover_path=None,
                visuals=[
                    VisualClip(
                        visual=StillVisual(path=visual_path, ken_burns=None),
                        duration_sec=None,
                        id="scene_01_clip_01",
                    )
                ],
                transition_in=None,
                text_overlays=[
                    TextOverlay(
                        text="News Brief: The company response is limited and still depends on agency guidance",
                        kind="title",
                    ),
                    TextOverlay(
                        text="Source: The company response is limited and still depends on agency guidance",
                        kind="caption",
                    ),
                ],
            )
        ],
        audio=AudioSettings(music=[], voiceover_gain_db=0.0),
        intro=None,
        outro=None,
    )

    contract = build_presentation_contract(
        scene_list=sl,
        public_dir=tmp_path,
        fps=30,
        fonts={"display": "Arial", "body": "Arial", "mono": "Courier New"},
        colors={"ink": "#111", "paper": "#fff", "accent": "#c00", "signal": "#fc0", "cool": "#099"},
        default_profile="reported_update",
        source_label="Verified Update",
        scene_contexts={
            "scene_01": {
                "highlight": "Fact Check: The company response is limited and still depends on agency guidance",
                "highlight_kind": "evidence",
            }
        },
    )

    scene = contract["scenes"][0]
    assert contract["default_profile"] == "news"
    assert scene["message"]["headline"] == "The company response is limited and still depends on agency"
    assert "supporting_line" not in scene["message"]
    assert "supporting_line" not in scene
    assert "highlight" not in scene


def test_presentation_contract_accepts_specialized_profile_context(tmp_path: Path):
    visual_path = tmp_path / "img.png"
    sl = SceneList(
        title="T",
        slug="t",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=[
            Scene(
                id="scene_01",
                start_sec=0.0,
                duration_sec=4.0,
                voiceover_path=None,
                visuals=[
                    VisualClip(
                        visual=StillVisual(path=visual_path, ken_burns=None),
                        duration_sec=None,
                        id="scene_01_clip_01",
                    )
                ],
                transition_in=None,
                text_overlays=[TextOverlay(text="Rates Reprice the Market", kind="title")],
            )
        ],
        audio=AudioSettings(music=[], voiceover_gain_db=0.0),
        intro=None,
        outro=None,
    )

    contract = build_presentation_contract(
        scene_list=sl,
        public_dir=tmp_path,
        fps=30,
        fonts={"display": "Arial", "body": "Arial", "mono": "Courier New"},
        colors={"ink": "#111", "paper": "#fff", "accent": "#c00", "signal": "#fc0", "cool": "#099"},
        default_profile="news",
        scene_contexts={
            "scene_01": {
                "profile": "macro",
                "supporting_line": "Bond yields move",
                "highlight": "2.1% inflation path",
                "highlight_kind": "number",
            }
        },
    )

    scene = contract["scenes"][0]
    assert scene["profile"] == "finance"
    assert scene["motion"]["mood"] == "data"
    assert scene["message"]["supporting_line"] == "Bond yields move"
    assert scene["highlight"]["kind"] == "number"


def test_presentation_contract_exports_video_visual_kind(tmp_path: Path):
    visual_path = tmp_path / "assets" / "video" / "clip.mp4"
    visual_path.parent.mkdir(parents=True)
    visual_path.write_bytes(b"x")
    sl = SceneList(
        title="T",
        slug="t",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=[
            Scene(
                id="scene_01",
                start_sec=0.0,
                duration_sec=4.0,
                voiceover_path=None,
                visuals=[
                    VisualClip(
                        visual=VideoVisual(path=visual_path, fit="trim"),
                        duration_sec=None,
                        id="scene_01_clip_01",
                    )
                ],
                transition_in=None,
            )
        ],
        audio=AudioSettings(music=[], voiceover_gain_db=0.0),
        intro=None,
        outro=None,
    )

    contract = build_presentation_contract(
        scene_list=sl,
        public_dir=tmp_path,
        fps=30,
        fonts={"display": "Arial", "body": "Arial", "mono": "Courier New"},
        colors={"ink": "#111", "paper": "#fff", "accent": "#c00", "signal": "#fc0", "cool": "#099"},
    )

    visual = contract["scenes"][0]["visual"]
    assert visual["kind"] == "video"
    assert visual["src"] == "public:assets/video/clip.mp4"
    assert visual["fit"] == "trim"
