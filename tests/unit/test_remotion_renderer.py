import json
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from obify.core.models import (
    AudioSettings,
    MotionVisual,
    OutputSettings,
    Scene,
    SceneList,
    StillVisual,
    VisualClip,
)
from obify.core.settings import RemotionSettings, Settings
from obify.presentation.communication import (
    CommunicationIntentPlan,
    CommunicationJob,
    SceneCommunicationIntent,
)
from obify.presentation.contract import build_presentation_contract
from obify.presentation.grammar import ChannelPresentationGrammar
from obify.presentation.layout import compile_episode_layout_plan
from obify.presentation.planner import plan_presentation_jobs
from obify.presentation.profiles import load_builtin_format_profiles
from obify.renderers.base import RenderRequest
from obify.renderers.ffmpeg.filtergraph import build_visual_master_finalize_command
from obify.renderers.hybrid.renderer import HybridRenderer
from obify.renderers.remotion.exporter import (
    RemotionExportError,
    export_remotion_props,
    remotion_public_dir,
)
from obify.renderers.remotion.renderer import (
    RemotionRenderer,
    _parse_remotion_progress,
    _resource_failure_hint,
)
from obify.services.rendering import _select_renderer


def _scene_list(tmp_path: Path) -> SceneList:
    assets = tmp_path / "video" / "assets"
    return SceneList(
        title="Documentary",
        slug="documentary",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=[
            Scene(
                id="scene-01",
                start_sec=0.0,
                duration_sec=3.0,
                voiceover_path=tmp_path / "voiceover.mp3",
                visuals=[
                    VisualClip(
                        visual=StillVisual(path=assets / "image.png"),
                        id="clip-01",
                    ),
                    VisualClip(
                        visual=MotionVisual(path=assets / "depthflow.mp4"),
                        id="clip-02",
                    ),
                ],
                transition_in=None,
            )
        ],
        audio=AudioSettings(),
        intro=None,
        outro=None,
    )


def _write_plan(video_dir: Path) -> None:
    path = video_dir / "cache" / "presentation" / "plan.json"
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "template_family": "documentary",
                "style_pack": "documentary_editorial",
                "seed": "episode-01",
                "scenes": [
                    {
                        "scene_id": "scene-01",
                        "pattern": "full_frame_visual",
                        "variant": "slow_push",
                        "intensity": "medium",
                "props": {},
                "metadata": {"purpose": "Open the case."},
            }
        ],
            }
        ),
        encoding="utf-8",
    )


def _write_operating_contract(video_dir: Path, *, scene_id: str = "scene-01") -> None:
    path = video_dir / "cache" / "presentation" / "contract.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "content_mode": "news",
                "format_profile": "reported_update",
                "layout": {
                    "version": 1,
                    "width": 1920,
                    "height": 1080,
                    "scenes": [
                        {
                            "version": 1,
                            "width": 1920,
                            "height": 1080,
                            "scene_id": scene_id,
                            "zones": [],
                            "elements": [],
                        }
                    ],
                },
            }
        ),
        encoding="utf-8",
    )


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_export_remotion_props_normalizes_timeline_style_and_assets(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_plan(video_dir)

    path = export_remotion_props(video_dir, _scene_list(tmp_path))

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["timeline"]["durationInFrames"] == 90
    assert payload["timeline"]["scenes"][0]["from"] == 0
    assert payload["presentation"]["templateFamily"] == "documentary"
    assert payload["presentation"]["scenes"][0]["metadata"]["purpose"] == "Open the case."
    assert payload["presentation"]["events"] == {"scene-01": []}
    assert payload["stylePack"]["colors"]["accent"] == "#b4493d"
    assert [asset["kind"] for asset in payload["assets"]["scene-01"]] == [
        "still",
        "motion",
    ]
    assert remotion_public_dir(video_dir, _scene_list(tmp_path)) == video_dir / "assets"
    assert payload["assets"]["scene-01"][0]["from"] == 0
    assert payload["assets"]["scene-01"][0]["durationInFrames"] == 45
    assert payload["assets"]["scene-01"][0]["fit"] == "cover"
    assert payload["assets"]["scene-01"][0]["camera"] is None
    assert payload["assets"]["scene-01"][0]["grade"] is None
    assert payload["assets"]["scene-01"][0]["edit"] is None
    assert payload["assets"]["scene-01"][1]["from"] == 45
    assert payload["assets"]["scene-01"][1]["durationInFrames"] == 45
    assert payload["assets"]["scene-01"][1]["src"] == "public:depthflow.mp4"
    assert payload["render"]["publicDir"] == str((video_dir / "assets").resolve())
    assert path.with_suffix(path.suffix + ".public-dir.txt").read_text(encoding="utf-8").strip() == str(
        (video_dir / "assets").resolve()
    )


def test_export_remotion_props_includes_operating_contract_when_available(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_plan(video_dir)
    _write_operating_contract(video_dir)

    path = export_remotion_props(video_dir, _scene_list(tmp_path))

    payload = json.loads(path.read_text(encoding="utf-8"))
    contract = payload["presentationOperatingContract"]
    assert contract["format_profile"] == "reported_update"
    assert contract["layout"]["scenes"][0]["scene_id"] == "scene-01"


def test_export_remotion_props_merges_contract_tone_metadata_into_scenes(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_plan(video_dir)
    _write_operating_contract(video_dir)
    contract_path = video_dir / "cache" / "presentation" / "contract.json"
    contract = json.loads(contract_path.read_text(encoding="utf-8"))
    contract["metadata"] = {"news_tone": "finance", "channel_kind": "finance"}
    contract["layout"]["scenes"][0]["metadata"] = {"content_profile": "finance"}
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    path = export_remotion_props(video_dir, _scene_list(tmp_path))

    payload = json.loads(path.read_text(encoding="utf-8"))
    metadata = payload["presentation"]["scenes"][0]["metadata"]
    assert metadata["news_tone"] == "finance"
    assert metadata["channel_kind"] == "finance"
    assert metadata["content_profile"] == "finance"


def test_export_remotion_props_receives_planner_resolved_tone_metadata(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_plan(video_dir)
    plan_path = video_dir / "cache" / "presentation" / "plan.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    plan["template_family"] = "news"
    plan["style_pack"] = "news_editorial"
    plan["scenes"][0]["pattern"] = "simple_chart"
    plan["scenes"][0]["variant"] = "metric_focus"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    profile = load_builtin_format_profiles("news").profile("market_brief")
    assert profile is not None
    intent = CommunicationIntentPlan(
        version=1,
        content_mode="news",
        format_profile="market_brief",
        scenes=(
            SceneCommunicationIntent(
                scene_id="scene-01",
                jobs=(
                    CommunicationJob(
                        id="market",
                        type="market_metric",
                        priority="primary",
                        text="Revenue sensitivity by exposure",
                        props={"items": ["Licensing: 72", "Supply: 58"]},
                    ),
                ),
            ),
        ),
    )
    draft = plan_presentation_jobs(intent, profile)
    layout = compile_episode_layout_plan(draft, intent, profile)
    contract = build_presentation_contract(
        intent,
        profile,
        grammar=ChannelPresentationGrammar(),
        draft=draft,
        layout=layout,
    )
    _write_json(video_dir / "cache" / "presentation" / "contract.json", contract.to_dict())

    path = export_remotion_props(video_dir, _scene_list(tmp_path))

    payload = json.loads(path.read_text(encoding="utf-8"))
    metadata = payload["presentation"]["scenes"][0]["metadata"]
    assert metadata["news_tone"] == "finance"
    assert metadata["channel_kind"] == "finance"
    assert metadata["content_profile"] == "finance"


def test_export_remotion_props_rejects_operating_contract_scene_mismatch(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_plan(video_dir)
    _write_operating_contract(video_dir, scene_id="other-scene")

    with pytest.raises(RemotionExportError, match="operating contract scene ids must match"):
        export_remotion_props(video_dir, _scene_list(tmp_path))


def test_export_remotion_props_rejects_unregistered_layout_component(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_plan(video_dir)
    plan_path = video_dir / "cache" / "presentation" / "plan.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    plan["template_family"] = "news"
    plan["style_pack"] = "news_editorial"
    plan["scenes"][0]["pattern"] = "headline_card"
    plan["scenes"][0]["variant"] = "developing_headline"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    _write_operating_contract(video_dir)
    contract_path = video_dir / "cache" / "presentation" / "contract.json"
    contract = json.loads(contract_path.read_text(encoding="utf-8"))
    contract["layout"]["scenes"][0]["elements"] = [
        {
            "id": "scene-01-mystery",
            "scene_id": "scene-01",
            "job_id": "mystery",
            "component": "mystery_overlay",
            "zone_id": "top_right",
        }
    ]
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    with pytest.raises(RemotionExportError, match="mystery_overlay"):
        export_remotion_props(video_dir, _scene_list(tmp_path))


def test_export_remotion_props_uses_channel_brand_colors(tmp_path: Path):
    channel = tmp_path / "channels" / "the-footnoted"
    video_dir = channel / "videos" / "episode-01"
    video_dir.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        """
name: The Footnoted
brand:
  colors:
    primaryColor: "#7a2f27"
    secondaryColor: "#d0a64f"
    tertiaryColor: "#3f6570"
    backgroundColor: "#f4efe6"
    foregroundColor: "#17191c"
  fonts:
    display: "Newsreader"
    bodyFont: "Inter"
    monospace: "IBM Plex Mono"
""".lstrip(),
        encoding="utf-8",
    )
    _write_plan(video_dir)

    props_path = export_remotion_props(
        video_dir,
        _scene_list(tmp_path),
        public_dir=tmp_path / "video" / "assets",
    )
    payload = json.loads(props_path.read_text(encoding="utf-8"))

    assert payload["stylePack"]["colors"]["accent"] == "#7a2f27"
    assert payload["stylePack"]["colors"]["signal"] == "#d0a64f"
    assert payload["stylePack"]["colors"]["cool"] == "#3f6570"
    assert payload["stylePack"]["colors"]["paper"] == "#f4efe6"
    assert payload["stylePack"]["colors"]["ink"] == "#17191c"
    assert payload["stylePack"]["colors"]["primary"] == "#7a2f27"
    assert payload["stylePack"]["colors"]["secondary"] == "#d0a64f"
    assert payload["stylePack"]["fonts"]["display"] == "Newsreader"
    assert payload["stylePack"]["fonts"]["body"] == "Inter"
    assert payload["stylePack"]["fonts"]["mono"] == "IBM Plex Mono"


def test_export_remotion_props_rejects_invalid_channel_brand_fonts(tmp_path: Path):
    channel = tmp_path / "channels" / "the-footnoted"
    video_dir = channel / "videos" / "episode-01"
    video_dir.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        """
name: The Footnoted
brand:
  fonts:
    display: ""
""".lstrip(),
        encoding="utf-8",
    )
    _write_plan(video_dir)

    with pytest.raises(RemotionExportError, match="brand.fonts.display"):
        export_remotion_props(
            video_dir,
            _scene_list(tmp_path),
            public_dir=tmp_path / "video" / "assets",
        )


def test_export_remotion_props_maps_presentation_events(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_plan(video_dir)
    plan = video_dir / "cache" / "presentation" / "plan.json"
    payload = json.loads(plan.read_text(encoding="utf-8"))
    payload["events"] = [
        {
            "id": "scene-01-event-01",
            "scene_id": "scene-01",
            "component": "evidence_split",
            "from_frame": 30,
            "duration_in_frames": 90,
            "variant": "evidence",
            "placement": "right_rail",
            "weight": "normal",
            "props": {"headline": "Why This Story Still Hurts"},
            "display": {"policy": "readable-v1", "item_count": 0},
            "child_timings": [
                {
                    "key": "items.0",
                    "index": 0,
                    "from_frame": 12,
                    "text": "Judas heard the truth",
                    "resolution": "staggered",
                }
            ],
            "metadata": {"resolution": "phrase"},
        }
    ]
    plan.write_text(json.dumps(payload), encoding="utf-8")

    props_path = export_remotion_props(video_dir, _scene_list(tmp_path))
    exported = json.loads(props_path.read_text(encoding="utf-8"))

    assert exported["presentation"]["events"]["scene-01"] == [
        {
            "id": "scene-01-event-01",
            "sceneId": "scene-01",
            "component": "evidence_split",
            "from": 30,
            "durationInFrames": 90,
            "variant": "evidence",
            "placement": "right_rail",
            "weight": "normal",
            "props": {"headline": "Why This Story Still Hurts"},
            "display": {"policy": "readable-v1", "item_count": 0},
            "childTimings": [
                {
                    "key": "items.0",
                    "index": 0,
                    "from_frame": 12,
                    "text": "Judas heard the truth",
                    "resolution": "staggered",
                }
            ],
            "metadata": {"resolution": "phrase"},
        }
    ]


def test_export_remotion_props_filters_events_outside_scene_scope(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_plan(video_dir)
    plan = video_dir / "cache" / "presentation" / "plan.json"
    payload = json.loads(plan.read_text(encoding="utf-8"))
    payload["scenes"].append(
        {
            "scene_id": "scene-02",
            "pattern": "full_frame_visual",
            "variant": "slow_push",
            "intensity": "medium",
            "props": {},
        }
    )
    payload["events"] = [
        {
            "id": "scene-01-event-01",
            "scene_id": "scene-01",
            "component": "evidence_split",
            "from_frame": 30,
            "duration_in_frames": 90,
        },
        {
            "id": "scene-02-event-01",
            "scene_id": "scene-02",
            "component": "kinetic_quote",
            "from_frame": 45,
            "duration_in_frames": 60,
        },
    ]
    plan.write_text(json.dumps(payload), encoding="utf-8")

    props_path = export_remotion_props(video_dir, _scene_list(tmp_path))
    exported = json.loads(props_path.read_text(encoding="utf-8"))

    assert [event["id"] for event in exported["presentation"]["events"]["scene-01"]] == [
        "scene-01-event-01"
    ]


def test_export_remotion_props_rejects_event_for_unknown_scene(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_plan(video_dir)
    plan = video_dir / "cache" / "presentation" / "plan.json"
    payload = json.loads(plan.read_text(encoding="utf-8"))
    payload["events"] = [
        {
            "id": "event-01",
            "scene_id": "missing-scene",
            "component": "evidence_split",
            "from_frame": 30,
            "duration_in_frames": 90,
        }
    ]
    plan.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(RemotionExportError, match="references unknown scene"):
        export_remotion_props(video_dir, _scene_list(tmp_path))


def test_export_remotion_props_allows_channel_shared_assets(tmp_path: Path):
    channel = tmp_path / "channels" / "the-footnoted"
    video_dir = channel / "videos" / "episode-01"
    shared = channel / "assets" / "brand" / "ident-card.png"
    shared.parent.mkdir(parents=True)
    shared.write_bytes(b"image")
    _write_plan(video_dir)
    scene_list = SceneList(
        title="Documentary",
        slug="documentary",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=[
            Scene(
                id="scene-01",
                start_sec=0.0,
                duration_sec=3.0,
                voiceover_path=None,
                visuals=[VisualClip(visual=StillVisual(path=shared), id="brand")],
                transition_in=None,
            )
        ],
        audio=AudioSettings(),
        intro=None,
        outro=None,
    )

    props_path = export_remotion_props(video_dir, scene_list)
    payload = json.loads(props_path.read_text(encoding="utf-8"))

    assert remotion_public_dir(video_dir, scene_list) == channel / "assets" / "brand"
    assert payload["assets"]["scene-01"][0]["src"] == "public:ident-card.png"


def test_export_remotion_props_requires_matching_plan_scenes(tmp_path: Path):
    video_dir = tmp_path / "video"
    _write_plan(video_dir)
    plan = video_dir / "cache" / "presentation" / "plan.json"
    payload = json.loads(plan.read_text(encoding="utf-8"))
    payload["scenes"][0]["scene_id"] = "other-scene"
    plan.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(RemotionExportError, match="scene ids must match"):
        export_remotion_props(video_dir, _scene_list(tmp_path))


def test_remotion_renderer_invokes_pinned_workspace_cli(tmp_path: Path):
    workspace = tmp_path / "remotion"
    workspace.mkdir()
    (workspace / "package.json").write_text("{}", encoding="utf-8")
    props = tmp_path / "props.json"
    props.write_text("{}", encoding="utf-8")
    output = tmp_path / "visual-master.mp4"

    def fake_run(cmd, **kwargs):
        output.write_bytes(b"video")
        assert kwargs["cwd"] == workspace
        assert "Episode" in cmd
        assert "--concurrency=3" in cmd
        assert not any(item.startswith("--timeout=") for item in cmd)
        assert f"--public-dir={tmp_path.resolve()}" in cmd
        return Mock(returncode=0, stderr="")

    with patch("obify.renderers.remotion.renderer.shutil.which", return_value="npm.cmd"):
        with patch("obify.renderers.remotion.renderer.subprocess.run", side_effect=fake_run):
            result = RemotionRenderer(
                workspace=workspace,
                concurrency=3,
            ).render_visual_master(props, output, public_dir=tmp_path)

    assert result == output


def test_remotion_renderer_passes_timeout_when_configured(tmp_path: Path):
    workspace = tmp_path / "remotion"
    workspace.mkdir()
    (workspace / "package.json").write_text("{}", encoding="utf-8")
    props = tmp_path / "props.json"
    props.write_text("{}", encoding="utf-8")
    output = tmp_path / "visual-master.mp4"

    def fake_run(cmd, **kwargs):
        output.write_bytes(b"video")
        assert "--timeout=240000" in cmd
        return Mock(returncode=0, stderr="")

    with patch("obify.renderers.remotion.renderer.shutil.which", return_value="npm.cmd"):
        with patch("obify.renderers.remotion.renderer.subprocess.run", side_effect=fake_run):
            result = RemotionRenderer(
                workspace=workspace,
                timeout_ms=240000,
            ).render_visual_master(props, output, public_dir=tmp_path)

    assert result == output


def test_remotion_renderer_resolves_bundled_relative_workspace_from_other_cwd(
    tmp_path: Path,
    monkeypatch,
):
    props = tmp_path / "props.json"
    props.write_text("{}", encoding="utf-8")
    output = tmp_path / "visual-master.mp4"
    other_cwd = tmp_path / "elsewhere"
    other_cwd.mkdir()
    monkeypatch.chdir(other_cwd)
    expected_workspace = Path(__file__).resolve().parents[2] / "remotion"

    def fake_run(cmd, **kwargs):
        output.write_bytes(b"video")
        assert kwargs["cwd"] == expected_workspace
        assert "Episode" in cmd
        return Mock(returncode=0, stderr="")

    with patch("obify.renderers.remotion.renderer.shutil.which", return_value="npm.cmd"):
        with patch("obify.renderers.remotion.renderer.subprocess.run", side_effect=fake_run):
            result = RemotionRenderer(workspace=Path("remotion")).render_visual_master(
                props,
                output,
                public_dir=tmp_path,
            )

    assert result == output


def test_remotion_renderer_invokes_preview_still(tmp_path: Path):
    workspace = tmp_path / "remotion"
    workspace.mkdir()
    (workspace / "package.json").write_text("{}", encoding="utf-8")
    props = tmp_path / "props.json"
    props.write_text("{}", encoding="utf-8")
    output = tmp_path / "preview.png"

    def fake_run(cmd, **kwargs):
        output.write_bytes(b"image")
        assert kwargs["cwd"] == workspace
        assert "still" in cmd
        assert "--frame=42" in cmd
        assert not any(item.startswith("--timeout=") for item in cmd)
        assert f"--public-dir={tmp_path.resolve()}" in cmd
        return Mock(returncode=0, stderr="")

    with patch("obify.renderers.remotion.renderer.shutil.which", return_value="npm.cmd"):
        with patch("obify.renderers.remotion.renderer.subprocess.run", side_effect=fake_run):
            result = RemotionRenderer(workspace=workspace).render_preview_still(
                props,
                output,
                public_dir=tmp_path,
                frame=42,
            )

    assert result == output


def test_remotion_renderer_invokes_preview_clip(tmp_path: Path):
    workspace = tmp_path / "remotion"
    workspace.mkdir()
    (workspace / "package.json").write_text("{}", encoding="utf-8")
    props = tmp_path / "props.json"
    props.write_text("{}", encoding="utf-8")
    output = tmp_path / "preview.mp4"

    def fake_run(cmd, **kwargs):
        output.write_bytes(b"clip")
        assert kwargs["cwd"] == workspace
        assert "render" in cmd
        assert "--frames=10-40" in cmd
        assert "--codec=h264" in cmd
        assert "--crf=20" in cmd
        assert f"--public-dir={tmp_path.resolve()}" in cmd
        return Mock(returncode=0, stderr="")

    with patch("obify.renderers.remotion.renderer.shutil.which", return_value="npm.cmd"):
        with patch("obify.renderers.remotion.renderer.subprocess.run", side_effect=fake_run):
            result = RemotionRenderer(workspace=workspace).render_preview_clip(
                props,
                output,
                public_dir=tmp_path,
                frames=(10, 40),
            )

    assert result == output


def test_ffmpeg_visual_master_finalize_command_reuses_audio_path(tmp_path: Path):
    cmd = build_visual_master_finalize_command(
        _scene_list(tmp_path),
        tmp_path / "visual-master.mp4",
        tmp_path / "final.mp4",
    )
    graph = cmd[cmd.index("-filter_complex") + 1]

    assert cmd[:4] == ["ffmpeg", "-y", "-i", (tmp_path / "visual-master.mp4").as_posix()]
    assert (tmp_path / "voiceover.mp3").as_posix() in cmd
    assert "[0:v]scale=1920:1080" in graph
    assert "scale=iw:ih:out_range=tv,format=yuv420p,setparams=range=tv[vout_master]" in graph
    assert "loudnorm=I=-16:TP=-1.5:LRA=11" in graph


def test_hybrid_renderer_exports_renders_and_finalizes(tmp_path: Path):
    video_dir = tmp_path / "video"
    output = video_dir / "output" / "documentary.mp4"
    _write_plan(video_dir)
    remotion = Mock()
    ffmpeg = Mock()
    ffmpeg.finalize_visual_master.return_value = output
    renderer = HybridRenderer(remotion=remotion, ffmpeg=ffmpeg)
    request = RenderRequest(scene_list=_scene_list(tmp_path), output_path=output)

    result = renderer.render(request)

    props = video_dir / "cache" / "render" / "remotion" / "props.json"
    visual_master = video_dir / "cache" / "render" / "remotion" / "visual-master.mp4"
    remotion.render_visual_master.assert_called_once_with(
        props,
        visual_master,
        public_dir=video_dir / "assets",
        progress_cb=None,
    )
    ffmpeg.finalize_visual_master.assert_called_once_with(
        request,
        visual_master,
        progress_cb=None,
    )
    assert result == output


def test_hybrid_renderer_refreshes_contract_before_export(tmp_path: Path):
    video_dir = tmp_path / "video"
    output = video_dir / "output" / "documentary.mp4"
    _write_plan(video_dir)
    remotion = Mock()
    ffmpeg = Mock()
    ffmpeg.finalize_visual_master.return_value = output
    refreshed: list[Path] = []
    renderer = HybridRenderer(
        remotion=remotion,
        ffmpeg=ffmpeg,
        refresh_contract=refreshed.append,
    )
    request = RenderRequest(scene_list=_scene_list(tmp_path), output_path=output)

    renderer.render(request)

    assert refreshed == [video_dir]
    assert (video_dir / "cache" / "render" / "remotion" / "props.json").exists()


def test_hybrid_renderer_maps_remotion_and_ffmpeg_progress(tmp_path: Path):
    video_dir = tmp_path / "video"
    output = video_dir / "output" / "documentary.mp4"
    _write_plan(video_dir)
    remotion = Mock()
    ffmpeg = Mock()
    ffmpeg.finalize_visual_master.return_value = output
    renderer = HybridRenderer(remotion=remotion, ffmpeg=ffmpeg)
    request = RenderRequest(scene_list=_scene_list(tmp_path), output_path=output)
    progress: list[float] = []

    def fake_remotion(*args, **kwargs):
        kwargs["progress_cb"](0.5)

    def fake_ffmpeg(*args, **kwargs):
        kwargs["progress_cb"](0.5)
        return output

    remotion.render_visual_master.side_effect = fake_remotion
    ffmpeg.finalize_visual_master.side_effect = fake_ffmpeg

    result = renderer.render(request, progress_cb=progress.append)

    assert result == output
    assert progress == pytest.approx([0.425, 0.85, 0.925])


def test_hybrid_renderer_uses_channel_public_dir_for_shared_assets(tmp_path: Path):
    channel = tmp_path / "channels" / "the-footnoted"
    video_dir = channel / "videos" / "episode-01"
    output = video_dir / "output" / "documentary.mp4"
    _write_plan(video_dir)
    remotion = Mock()
    ffmpeg = Mock()
    ffmpeg.finalize_visual_master.return_value = output
    renderer = HybridRenderer(remotion=remotion, ffmpeg=ffmpeg)
    request = RenderRequest(scene_list=_scene_list(video_dir.parent), output_path=output)

    renderer.render(request)

    remotion.render_visual_master.assert_called_once()
    assert remotion.render_visual_master.call_args.kwargs["public_dir"] == channel


def test_parse_remotion_cli_progress():
    assert _parse_remotion_progress("Bundling code 50%") == pytest.approx(0.15)
    assert _parse_remotion_progress("Rendering frames 944/1889") == pytest.approx(
        0.3 + (944 / 1889) * 0.6
    )
    assert _parse_remotion_progress("Rendered 944/1889") == pytest.approx(
        0.3 + (944 / 1889) * 0.6
    )
    assert _parse_remotion_progress("Encoding video 100/200") == pytest.approx(0.95)
    assert _parse_remotion_progress("Encoded 100/200") == pytest.approx(0.95)


def test_remotion_resource_failure_hint_identifies_windows_pagefile_pressure():
    hint = _resource_failure_hint(
        "fatal error: out of memory allocating heap arena map\n"
        "The paging file is too small for this operation to complete."
    )

    assert hint is not None
    assert "local render resources are exhausted" in hint


def test_hybrid_renderer_rejects_missing_presentation_plan(tmp_path: Path):
    video_dir = tmp_path / "video"
    output = video_dir / "output" / "documentary.mp4"
    renderer = HybridRenderer(remotion=Mock(), ffmpeg=Mock())

    with pytest.raises(ValueError, match="presentation is not prepared"):
        renderer.render(RenderRequest(scene_list=_scene_list(tmp_path), output_path=output))


def test_service_selector_builds_hybrid_renderer_from_settings(tmp_path: Path):
    renderer = _select_renderer(
        "hybrid",
        settings=Settings(
            remotion=RemotionSettings(
                workspace=tmp_path / "remotion",
                composition="DocumentaryEpisode",
                concurrency=5,
                timeout_ms=240000,
            )
        ),
    )

    assert isinstance(renderer, HybridRenderer)
    assert renderer.remotion.workspace == tmp_path / "remotion"
    assert renderer.remotion.concurrency == 5
    assert renderer.remotion.timeout_ms == 240000
    assert renderer.refresh_contract is not None
