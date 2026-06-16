from pathlib import Path
import json

import pytest
import yaml

from obify.core.settings import AfterEffectsSettings, Settings
from obify.cli.main import cli
from obify.templates import (
    TemplateDiscoveryError,
    TemplateValidationError,
    apply_template_mapping_proposal,
    analyze_template_compatibility,
    assess_template_security,
    suggest_template_mapping,
    build_template_direction,
    check_channel_template_compatibility,
    discover_template_packages,
    effective_after_effects_channel_config,
    export_ae_config,
    inspect_template_package,
    load_template_package,
    list_template_adapters,
    merge_template_review_into_quality_report,
    resolve_template_adapter,
    resolve_template_package,
    review_after_effects_episode,
    scene_generation_context,
    smoke_template_package,
    template_search_paths,
    validate_template_mapping,
    validate_adapter_against_template,
    write_template_adapter,
    write_template_review_report,
)
from obify.templates.inspection import build_layer_index
from obify.produce import ProduceError, ProduceOptions, produce_video


def _write_template(
    root: Path,
    *,
    template_id: str = "cinematic-doc",
    name: str = "Cinematic Doc",
    ae_project: str = "project.aep",
    slot_layer: str = "Title",
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / ae_project).write_bytes(b"ae project")
    (root / "preview.png").write_bytes(b"preview")
    (root / "README.md").write_text("Template docs.", encoding="utf-8")
    (root / "fonts").mkdir(exist_ok=True)
    (root / "assets").mkdir(exist_ok=True)
    (root / "template.obify.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "id": template_id,
                "name": name,
                "ae_project": ae_project,
                "entry_comp": "Main Render",
                "render_mode": "after_effects",
                "preview": "preview.png",
                "docs": ["README.md"],
                "fonts_dir": "fonts",
                "assets_dir": "assets",
                "slots": [
                    {
                        "id": "title",
                        "kind": "text",
                        "layer": slot_layer,
                        "required": True,
                        "max_chars": 42,
                    },
                    {
                        "id": "hero-image",
                        "kind": "image",
                        "layer": "Hero Placeholder",
                        "width": 1920,
                        "height": 1080,
                        "safe_area": {
                            "left": 0.08,
                            "top": 0.1,
                            "right": 0.92,
                            "bottom": 0.9,
                        },
                    },
                ],
                "style_profile": {
                    "visual_style": "cinematic documentary",
                    "typography": "condensed editorial titles",
                    "palette": ["#111111", "#f2efe8"],
                    "motion_pace": "moderate",
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return root


def _add_audio_slot(root: Path) -> None:
    manifest_path = root / "template.obify.yaml"
    raw = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    raw["slots"].append(
        {
            "id": "voiceover",
            "kind": "audio",
            "layer": "Voiceover",
            "required": True,
        }
    )
    manifest_path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")


def _write_inspection(
    root: Path,
    *,
    title_layer_type: str = "text",
    duration_sec: float = 12.0,
    width: int = 1920,
    height: int = 1080,
) -> None:
    cache = root / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    inspection = {
        "version": 1,
        "template_id": "cinematic-doc",
        "status": "inspected",
        "compositions": [
            {
                "name": "Main Render",
                "width": width,
                "height": height,
                "duration_sec": duration_sec,
                "framerate": 30,
                "layers": [
                    {"index": 1, "name": "Title", "type": title_layer_type},
                    {"index": 2, "name": "Hero Placeholder", "type": "footage"},
                    {"index": 3, "name": "Voiceover", "type": "footage"},
                ],
            }
        ],
    }
    (cache / "inspection.json").write_text(json.dumps(inspection), encoding="utf-8")
    (cache / "layer-index.json").write_text(
        json.dumps(build_layer_index(inspection)),
        encoding="utf-8",
    )


def _write_mapping(
    root: Path,
    *,
    title_layer: str = "Title",
    min_duration_sec: float = 5.0,
    include_audio: bool = False,
) -> None:
    slots = [
        {
            "slot_id": "title",
            "kind": "text",
            "comp": "Main Render",
            "layer": title_layer,
            "required": True,
            "duration_behavior": "fixed",
            "min_duration_sec": 2.0,
        },
        {
            "slot_id": "hero-image",
            "kind": "image",
            "layer_path": "Main Render/Hero Placeholder",
            "required": True,
            "safe_area": {
                "left": 0.08,
                "top": 0.1,
                "right": 0.92,
                "bottom": 0.9,
            },
        },
    ]
    if include_audio:
        slots.append(
            {
                "slot_id": "voiceover",
                "kind": "audio",
                "layer_path": "Main Render/Voiceover",
                "required": True,
            }
        )
    (root / "template.mapping.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "template_id": "cinematic-doc",
                "render_comp": "Main Render",
                "render_modes": ["after_effects"],
                "duration_behavior": "fit_scene",
                "min_duration_sec": min_duration_sec,
                "slots": slots,
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )


def _write_episode(root: Path) -> Path:
    video = root / "channels" / "the-footnoted" / "videos" / "episode-01"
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


def test_load_template_package_validates_manifest_and_files(tmp_path: Path):
    package_dir = _write_template(tmp_path / "templates" / "cinematic-doc")

    package = load_template_package(package_dir)

    assert package.id == "cinematic-doc"
    assert package.ae_project_path == package_dir / "project.aep"
    assert package.preview_path == package_dir / "preview.png"
    assert package.docs_paths == (package_dir / "README.md",)
    assert package.fonts_path == package_dir / "fonts"
    assert package.assets_path == package_dir / "assets"
    assert package.manifest.slots[0].max_chars == 42


def test_template_package_rejects_unknown_manifest_fields(tmp_path: Path):
    package_dir = _write_template(tmp_path / "templates" / "bad")
    raw = yaml.safe_load((package_dir / "template.obify.yaml").read_text(encoding="utf-8"))
    raw["unknown"] = "nope"
    (package_dir / "template.obify.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")

    with pytest.raises(TemplateValidationError, match="unknown"):
        load_template_package(package_dir)


def test_template_package_rejects_missing_referenced_files(tmp_path: Path):
    package_dir = _write_template(tmp_path / "templates" / "missing-preview")
    (package_dir / "preview.png").unlink()

    with pytest.raises(TemplateValidationError, match="preview"):
        load_template_package(package_dir)


def test_template_package_rejects_absolute_or_escaping_paths(tmp_path: Path):
    package_dir = _write_template(tmp_path / "templates" / "escape")
    raw = yaml.safe_load((package_dir / "template.obify.yaml").read_text(encoding="utf-8"))
    raw["ae_project"] = "../outside.aep"
    (package_dir / "template.obify.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")

    with pytest.raises(TemplateValidationError, match="inside the template package"):
        load_template_package(package_dir)


def test_template_package_rejects_duplicate_slot_ids(tmp_path: Path):
    package_dir = _write_template(tmp_path / "templates" / "duplicate-slots")
    raw = yaml.safe_load((package_dir / "template.obify.yaml").read_text(encoding="utf-8"))
    raw["slots"][1]["id"] = "title"
    (package_dir / "template.obify.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")

    with pytest.raises(TemplateValidationError, match="duplicate slot"):
        load_template_package(package_dir)


def test_template_search_paths_use_nearest_first(tmp_path: Path):
    content = tmp_path / "content"
    global_templates = tmp_path / "global-templates"
    episode = content / "channels" / "the-footnoted" / "videos" / "episode-01"
    settings = Settings(
        content_root=content,
        after_effects=AfterEffectsSettings(templates_dir=global_templates),
    )

    paths = template_search_paths(settings=settings, project_dir=episode)

    assert paths == (
        episode / "templates",
        episode / "templates" / "vendor",
        content / "channels" / "the-footnoted" / "templates",
        content / "channels" / "the-footnoted" / "templates" / "vendor",
        content / "templates",
        content / "templates" / "vendor",
        global_templates,
        global_templates / "vendor",
    )


def test_discovery_and_resolution_nearest_package_wins(tmp_path: Path):
    content = tmp_path / "content"
    global_templates = tmp_path / "global-templates"
    episode = content / "channels" / "the-footnoted" / "videos" / "episode-01"
    settings = Settings(
        content_root=content,
        after_effects=AfterEffectsSettings(templates_dir=global_templates),
    )
    _write_template(global_templates / "cinematic-doc", slot_layer="Global Title")
    _write_template(
        content / "channels" / "the-footnoted" / "templates" / "cinematic-doc",
        slot_layer="Channel Title",
    )
    _write_template(
        episode / "templates" / "kinetic-title",
        template_id="kinetic-title",
        name="Kinetic Title",
        slot_layer="Kinetic Title",
    )

    packages = discover_template_packages(settings=settings, project_dir=episode)
    resolved = resolve_template_package("cinematic-doc", settings=settings, project_dir=episode)

    assert [package.id for package in packages] == ["kinetic-title", "cinematic-doc"]
    assert resolved.manifest.slots[0].layer == "Channel Title"


def test_discovery_finds_scaffolded_vendor_packages(tmp_path: Path):
    content = tmp_path / "content"
    episode = content / "channels" / "the-footnoted" / "videos" / "episode-01"
    vendor_package = (
        content
        / "channels"
        / "the-footnoted"
        / "templates"
        / "vendor"
        / "lower-thirds"
    )
    _write_template(vendor_package, template_id="lower-thirds")
    settings = Settings(content_root=content)

    resolved = resolve_template_package("lower-thirds", settings=settings, project_dir=episode)

    assert resolved.id == "lower-thirds"
    assert resolved.root == vendor_package.resolve()


def test_resolve_template_reports_missing_template(tmp_path: Path):
    settings = Settings(content_root=tmp_path / "content")

    with pytest.raises(TemplateDiscoveryError, match="template not found"):
        resolve_template_package("missing", settings=settings)


def test_ae_template_cli_lists_shows_and_validates(tmp_path: Path):
    from click.testing import CliRunner

    content = tmp_path / "content"
    global_templates = tmp_path / "global-templates"
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"content_root: {content.as_posix()}\n"
        "after_effects:\n"
        f"  templates_dir: {global_templates.as_posix()}\n",
        encoding="utf-8",
    )
    _write_template(global_templates / "cinematic-doc")

    runner = CliRunner()
    listed = runner.invoke(cli, ["--settings", str(settings_path), "ae", "template", "list"])
    shown = runner.invoke(
        cli,
        ["--settings", str(settings_path), "ae", "template", "show", "cinematic-doc"],
    )
    validated = runner.invoke(
        cli,
        ["--settings", str(settings_path), "ae", "template", "validate", "cinematic-doc"],
    )

    assert listed.exit_code == 0, listed.output
    assert "cinematic-doc" in listed.output
    assert shown.exit_code == 0, shown.output
    assert "Template: Cinematic Doc (cinematic-doc)" in shown.output
    assert "title: text -> Title" in shown.output
    assert validated.exit_code == 0, validated.output
    assert "OK: template package is valid: cinematic-doc" in validated.output


def test_ae_template_cli_installs_package(tmp_path: Path):
    from click.testing import CliRunner

    content = tmp_path / "content"
    global_templates = tmp_path / "global-templates"
    source = _write_template(tmp_path / "source-template")
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"content_root: {content.as_posix()}\n"
        "after_effects:\n"
        f"  templates_dir: {global_templates.as_posix()}\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(settings_path),
            "ae",
            "template",
            "install",
            str(source),
            "--name",
            "installed-doc",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "installed template: cinematic-doc" in result.output
    assert (global_templates / "installed-doc" / "template.obify.yaml").exists()
    assert (global_templates / "installed-doc" / "project.aep").exists()


def test_ae_template_cli_install_refuses_existing_without_force(tmp_path: Path):
    from click.testing import CliRunner

    content = tmp_path / "content"
    global_templates = tmp_path / "global-templates"
    source = _write_template(tmp_path / "source-template")
    _write_template(global_templates / "installed-doc")
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"content_root: {content.as_posix()}\n"
        "after_effects:\n"
        f"  templates_dir: {global_templates.as_posix()}\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(settings_path),
            "ae",
            "template",
            "install",
            str(source),
            "--name",
            "installed-doc",
        ],
    )

    assert result.exit_code == 1
    assert "template already installed" in result.output


def test_template_inspection_dry_run_writes_cache_files(tmp_path: Path):
    package_dir = _write_template(tmp_path / "templates" / "cinematic-doc")
    package = load_template_package(package_dir)

    result = inspect_template_package(package, settings=Settings(), dry_run=True)

    inspection = json.loads(result.inspection_path.read_text(encoding="utf-8"))
    layer_index = json.loads(result.layer_index_path.read_text(encoding="utf-8"))
    assert result.dry_run is True
    assert inspection["status"] == "dry_run"
    assert inspection["template_id"] == "cinematic-doc"
    assert inspection["declared_slots"][0]["id"] == "title"
    assert layer_index["template_id"] == "cinematic-doc"
    assert layer_index["text_layers"] == []


def test_template_inspection_builds_layer_index_from_inspection(tmp_path: Path):
    from obify.templates.inspection import build_layer_index

    layer_index = build_layer_index(
        {
            "template_id": "cinematic-doc",
            "compositions": [
                {
                    "name": "Main Render",
                    "layers": [
                        {"index": 1, "name": "Title", "type": "text"},
                        {"index": 2, "name": "Hero", "type": "footage", "missing_footage": True},
                        {"index": 3, "name": "Nested", "type": "precomp", "has_expressions": True},
                    ],
                }
            ],
        }
    )

    assert layer_index["by_comp"]["Main Render"][0]["name"] == "Title"
    assert layer_index["text_layers"][0]["name"] == "Title"
    assert layer_index["media_layers"][0]["name"] == "Hero"
    assert layer_index["missing_footage"][0]["name"] == "Hero"
    assert layer_index["precomp_layers"][0]["name"] == "Nested"
    assert layer_index["expression_layers"][0]["name"] == "Nested"


def test_template_inspection_reports_missing_after_effects(tmp_path: Path):
    from obify.templates.inspection import TemplateInspectionError

    package = load_template_package(_write_template(tmp_path / "templates" / "cinematic-doc"))
    settings = Settings(
        after_effects=AfterEffectsSettings(app_exe=str(tmp_path / "missing" / "AfterFX.exe"))
    )

    with pytest.raises(TemplateInspectionError, match="after_effects.app_exe"):
        inspect_template_package(package, settings=settings, dry_run=False, force=True)


def test_ae_template_cli_inspect_dry_run(tmp_path: Path):
    from click.testing import CliRunner

    content = tmp_path / "content"
    global_templates = tmp_path / "global-templates"
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"content_root: {content.as_posix()}\n"
        "after_effects:\n"
        f"  templates_dir: {global_templates.as_posix()}\n",
        encoding="utf-8",
    )
    _write_template(global_templates / "cinematic-doc")

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(settings_path),
            "ae",
            "template",
            "inspect",
            "cinematic-doc",
            "--dry-run",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "AE template dry inspection: cinematic-doc" in result.output
    assert (global_templates / "cinematic-doc" / "cache" / "inspection.json").exists()
    assert (global_templates / "cinematic-doc" / "cache" / "layer-index.json").exists()


def test_template_mapping_validation_passes_with_real_inspection(tmp_path: Path):
    package_dir = _write_template(tmp_path / "templates" / "cinematic-doc")
    _write_inspection(package_dir)
    _write_mapping(package_dir)
    package = load_template_package(package_dir)

    report = validate_template_mapping(package)

    assert report.ok, report.issues
    assert report.mapping is not None
    assert report.mapping.render_comp == "Main Render"


def test_template_mapping_validation_detects_missing_layer(tmp_path: Path):
    package_dir = _write_template(tmp_path / "templates" / "cinematic-doc")
    _write_inspection(package_dir)
    _write_mapping(package_dir, title_layer="Missing Title")
    package = load_template_package(package_dir)

    report = validate_template_mapping(package)

    assert not report.ok
    assert any(issue.code == "layer_not_found" for issue in report.errors)


def test_template_mapping_validation_detects_wrong_layer_type(tmp_path: Path):
    package_dir = _write_template(tmp_path / "templates" / "cinematic-doc")
    _write_inspection(package_dir, title_layer_type="footage")
    _write_mapping(package_dir)
    package = load_template_package(package_dir)

    report = validate_template_mapping(package)

    assert not report.ok
    assert any(issue.code == "layer_type_mismatch" for issue in report.errors)


def test_template_mapping_validation_detects_short_render_comp(tmp_path: Path):
    package_dir = _write_template(tmp_path / "templates" / "cinematic-doc")
    _write_inspection(package_dir, duration_sec=3.0)
    _write_mapping(package_dir, min_duration_sec=8.0)
    package = load_template_package(package_dir)

    report = validate_template_mapping(package)

    assert not report.ok
    assert any(issue.code == "render_comp_too_short" for issue in report.errors)


def test_template_mapping_validation_requires_real_inspection(tmp_path: Path):
    package_dir = _write_template(tmp_path / "templates" / "cinematic-doc")
    _write_mapping(package_dir)
    package = load_template_package(package_dir)
    inspect_template_package(package, settings=Settings(), dry_run=True)

    report = validate_template_mapping(package)

    assert not report.ok
    assert any(issue.code == "inspection_dry_run" for issue in report.errors)


def test_template_map_suggest_writes_valid_proposal(tmp_path: Path):
    package_dir = _write_template(tmp_path / "templates" / "cinematic-doc")
    _write_inspection(package_dir)
    package = load_template_package(package_dir)

    result = suggest_template_mapping(package, purpose="full episode documentary")

    proposal = json.loads(result.proposal_path.read_text(encoding="utf-8"))
    assert result.proposal_path == package_dir / "cache" / "template" / "map-proposal.json"
    assert proposal["template_id"] == "cinematic-doc"
    assert proposal["mapping"]["render_comp"] == "Main Render"
    assert proposal["mapping"]["slots"][0]["slot_id"] == "title"
    assert proposal["slot_confidence"][0]["confidence"] >= 0.9
    assert proposal["compatibility"]["recommended_render_mode"] in {"after_effects", "hybrid"}
    assert "smoke" in proposal["smoke_test_recommendation"]


def test_template_map_apply_refuses_low_confidence_without_approval(tmp_path: Path):
    package_dir = _write_template(
        tmp_path / "templates" / "cinematic-doc",
        slot_layer="Unknown Text",
    )
    _write_inspection(package_dir)
    package = load_template_package(package_dir)
    result = suggest_template_mapping(package)

    with pytest.raises(Exception, match="low-confidence"):
        apply_template_mapping_proposal(package, proposal_path=result.proposal_path)

    applied = apply_template_mapping_proposal(
        package,
        proposal_path=result.proposal_path,
        approve_low_confidence=True,
    )

    assert applied.proposal_path == result.proposal_path
    assert (package_dir / "template.mapping.yaml").exists()
    assert validate_template_mapping(package).ok


def test_template_map_apply_never_silently_overwrites_existing_map(tmp_path: Path):
    package_dir = _write_template(tmp_path / "templates" / "cinematic-doc")
    _write_inspection(package_dir)
    _write_mapping(package_dir)
    package = load_template_package(package_dir)
    result = suggest_template_mapping(package)

    with pytest.raises(Exception, match="already exists"):
        apply_template_mapping_proposal(package, proposal_path=result.proposal_path)


def test_ae_template_map_validate_cli(tmp_path: Path):
    from click.testing import CliRunner

    content = tmp_path / "content"
    global_templates = tmp_path / "global-templates"
    package_dir = _write_template(global_templates / "cinematic-doc")
    _write_inspection(package_dir)
    _write_mapping(package_dir)
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"content_root: {content.as_posix()}\n"
        "after_effects:\n"
        f"  templates_dir: {global_templates.as_posix()}\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(settings_path),
            "ae",
            "template",
            "map",
            "validate",
            "cinematic-doc",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "Template mapping: OK: cinematic-doc" in result.output


def test_ae_template_map_validate_cli_reports_errors(tmp_path: Path):
    from click.testing import CliRunner

    content = tmp_path / "content"
    global_templates = tmp_path / "global-templates"
    package_dir = _write_template(global_templates / "cinematic-doc")
    _write_inspection(package_dir)
    _write_mapping(package_dir, title_layer="Missing Title")
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"content_root: {content.as_posix()}\n"
        "after_effects:\n"
        f"  templates_dir: {global_templates.as_posix()}\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(settings_path),
            "ae",
            "template",
            "map",
            "validate",
            "cinematic-doc",
        ],
    )

    assert result.exit_code == 1
    assert "Template mapping: needs attention: cinematic-doc" in result.output
    assert "missing layer" in result.output


def test_ae_template_map_suggest_cli(tmp_path: Path):
    from click.testing import CliRunner

    content = tmp_path / "content"
    global_templates = tmp_path / "global-templates"
    package_dir = _write_template(global_templates / "cinematic-doc")
    _write_inspection(package_dir)
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"content_root: {content.as_posix()}\n"
        "after_effects:\n"
        f"  templates_dir: {global_templates.as_posix()}\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(settings_path),
            "ae",
            "template",
            "map",
            "suggest",
            "cinematic-doc",
            "--purpose",
            "documentary title system",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "Template map proposal: cinematic-doc" in result.output
    assert "overall confidence:" in result.output
    assert (package_dir / "cache" / "template" / "map-proposal.json").exists()


def test_ae_template_map_apply_cli(tmp_path: Path):
    from click.testing import CliRunner

    content = tmp_path / "content"
    global_templates = tmp_path / "global-templates"
    package_dir = _write_template(global_templates / "cinematic-doc")
    _write_inspection(package_dir)
    package = load_template_package(package_dir)
    suggest_template_mapping(package)
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"content_root: {content.as_posix()}\n"
        "after_effects:\n"
        f"  templates_dir: {global_templates.as_posix()}\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(settings_path),
            "ae",
            "template",
            "map",
            "apply",
            "cinematic-doc",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "applied template mapping:" in result.output
    assert (package_dir / "template.mapping.yaml").exists()


def test_template_compatibility_classifies_full_episode(tmp_path: Path):
    package_dir = _write_template(tmp_path / "templates" / "cinematic-doc")
    _add_audio_slot(package_dir)
    _write_inspection(package_dir)
    _write_mapping(package_dir, include_audio=True)
    package = load_template_package(package_dir)

    report = analyze_template_compatibility(package)

    assert report.class_id == "A"
    assert report.recommended_render_mode == "after_effects"
    assert report.confidence > 0.8
    assert report.report_path.exists()
    assert "Full episode template" in report.report_path.read_text(encoding="utf-8")


def test_template_compatibility_warns_for_scene_template_without_audio(tmp_path: Path):
    package_dir = _write_template(tmp_path / "templates" / "cinematic-doc")
    _write_inspection(package_dir, width=1080, height=1920)
    _write_mapping(package_dir)
    package = load_template_package(package_dir)

    report = analyze_template_compatibility(package)

    assert report.class_id == "B"
    assert report.recommended_render_mode == "hybrid"
    assert any(issue.code == "missing_audio_support" for issue in report.warnings)
    assert any(issue.code == "resolution_mismatch" for issue in report.warnings)


def test_template_compatibility_classifies_overlay_pack(tmp_path: Path):
    package_dir = _write_template(tmp_path / "templates" / "overlay-title")
    raw = yaml.safe_load((package_dir / "template.obify.yaml").read_text(encoding="utf-8"))
    raw["id"] = "overlay-title"
    raw["name"] = "Overlay Title"
    raw["render_mode"] = "overlay"
    raw["slots"] = [
        {
            "id": "title",
            "kind": "text",
            "layer": "Title",
            "required": True,
        }
    ]
    (package_dir / "template.obify.yaml").write_text(
        yaml.safe_dump(raw, sort_keys=False),
        encoding="utf-8",
    )
    _write_inspection(package_dir)
    (package_dir / "template.mapping.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "template_id": "overlay-title",
                "render_comp": "Main Render",
                "render_modes": ["overlay"],
                "slots": [
                    {
                        "slot_id": "title",
                        "kind": "text",
                        "comp": "Main Render",
                        "layer": "Title",
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    package = load_template_package(package_dir)

    report = analyze_template_compatibility(package)

    assert report.class_id == "C"
    assert report.recommended_render_mode == "overlay"
    assert not report.blocking_issues


def test_template_compatibility_marks_missing_mapping_unsupported(tmp_path: Path):
    package_dir = _write_template(tmp_path / "templates" / "cinematic-doc")
    _write_inspection(package_dir)
    package = load_template_package(package_dir)

    report = analyze_template_compatibility(package)

    assert report.class_id == "E"
    assert report.recommended_render_mode == "unsupported"
    assert any(issue.level == "blocking" for issue in report.issues)


def test_ae_template_compatibility_cli(tmp_path: Path):
    from click.testing import CliRunner

    content = tmp_path / "content"
    global_templates = tmp_path / "global-templates"
    package_dir = _write_template(global_templates / "cinematic-doc")
    _add_audio_slot(package_dir)
    _write_inspection(package_dir)
    _write_mapping(package_dir, include_audio=True)
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"content_root: {content.as_posix()}\n"
        "after_effects:\n"
        f"  templates_dir: {global_templates.as_posix()}\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(settings_path),
            "ae",
            "template",
            "compatibility",
            "cinematic-doc",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "class: A - Full episode template" in result.output
    assert "recommended render mode: after_effects" in result.output
    assert (global_templates / "cinematic-doc" / "cache" / "compatibility-report.md").exists()


def test_export_ae_config_writes_render_config(tmp_path: Path):
    content = tmp_path / "content"
    video = _write_episode(content)
    templates = tmp_path / "templates"
    package_dir = _write_template(templates / "cinematic-doc")
    _write_inspection(package_dir)
    _write_mapping(package_dir)
    settings = Settings(
        content_root=content,
        after_effects=AfterEffectsSettings(templates_dir=templates),
    )

    result = export_ae_config(video, template_id="cinematic-doc", settings=settings)

    config = json.loads(result.config_path.read_text(encoding="utf-8"))
    assert result.config_path == video / "cache" / "ae" / "render-config.json"
    assert config["template"]["id"] == "cinematic-doc"
    assert config["mapping"]["render_comp"] == "Main Render"
    assert config["output"]["path"].endswith("output\\episode-one.mp4") or config["output"]["path"].endswith("output/episode-one.mp4")
    assert config["timeline"]["scenes"][0]["id"] == "scene-01"
    assert config["timeline"]["scenes"][0]["duration_sec"] == 5.0
    assert config["replacements"][0]["slot_id"] == "title"
    assert config["replacements"][0]["value"] == "Opening Hook"
    assert config["replacements"][1]["slot_id"] == "hero-image"
    assert config["replacements"][1]["value"].endswith("assets\\stills\\scene-01.png") or config["replacements"][1]["value"].endswith("assets/stills/scene-01.png")


def test_ae_export_cli_writes_summary(tmp_path: Path):
    from click.testing import CliRunner

    content = tmp_path / "content"
    video = _write_episode(content)
    templates = tmp_path / "templates"
    package_dir = _write_template(templates / "cinematic-doc")
    _write_inspection(package_dir)
    _write_mapping(package_dir)
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"content_root: {content.as_posix()}\n"
        "after_effects:\n"
        f"  templates_dir: {templates.as_posix()}\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(settings_path),
            "ae",
            "export",
            str(video),
            "--template",
            "cinematic-doc",
            "--summary",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "AE config exported:" in result.output
    assert "template: cinematic-doc" in result.output
    assert "replacements: 2" in result.output
    assert (video / "cache" / "ae" / "render-config.json").exists()


def test_template_direction_writes_generation_briefs(tmp_path: Path):
    content = tmp_path / "content"
    video = _write_episode(content)
    templates = tmp_path / "templates"
    package_dir = _write_template(templates / "cinematic-doc")
    _write_inspection(package_dir)
    _write_mapping(package_dir)
    settings = Settings(
        content_root=content,
        after_effects=AfterEffectsSettings(templates_dir=templates),
    )

    result = build_template_direction(video, template_id="cinematic-doc", settings=settings)

    assert result.artifact_dir == video / "cache" / "ae" / "directing"
    assert (result.artifact_dir / "template-brief.json").exists()
    assert (result.artifact_dir / "scene-slot-plan.json").exists()
    assert (result.artifact_dir / "visual-style-briefs.json").exists()
    assert (result.artifact_dir / "typography-plan.json").exists()
    assert (result.artifact_dir / "motion-plan.json").exists()
    visual = json.loads((result.artifact_dir / "visual-style-briefs.json").read_text())
    typography = json.loads((result.artifact_dir / "typography-plan.json").read_text())
    assert visual["briefs"][0]["scene_id"] == "scene-01"
    assert "Opening Hook" in visual["briefs"][0]["must_preserve"][0]
    assert "cinematic documentary" in visual["briefs"][0]["prompt_guidance"]
    assert typography["scenes"][0]["title_card_copy"] == "Opening Hook"


def test_scene_generation_context_loads_template_direction(tmp_path: Path):
    content = tmp_path / "content"
    video = _write_episode(content)
    templates = tmp_path / "templates"
    package_dir = _write_template(templates / "cinematic-doc")
    _write_inspection(package_dir)
    _write_mapping(package_dir)
    settings = Settings(
        content_root=content,
        after_effects=AfterEffectsSettings(templates_dir=templates),
    )
    build_template_direction(video, template_id="cinematic-doc", settings=settings)

    context = scene_generation_context(video, "scene-01")

    assert context["template"]["id"] == "cinematic-doc"
    assert context["visual_style_brief"]["template_slots"] == ["hero-image"]
    assert context["typography_plan"]["title_card_copy"] == "Opening Hook"


def test_ae_direct_cli_writes_direction_artifacts(tmp_path: Path):
    from click.testing import CliRunner

    content = tmp_path / "content"
    video = _write_episode(content)
    templates = tmp_path / "templates"
    package_dir = _write_template(templates / "cinematic-doc")
    _write_inspection(package_dir)
    _write_mapping(package_dir)
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"content_root: {content.as_posix()}\n"
        "after_effects:\n"
        f"  templates_dir: {templates.as_posix()}\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(settings_path),
            "ae",
            "direct",
            str(video),
            "--template",
            "cinematic-doc",
            "--summary",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "AE template direction exported:" in result.output
    assert "template-brief.json" in result.output
    assert (video / "cache" / "ae" / "directing" / "motion-plan.json").exists()


def test_ae_review_writes_report_and_merges_quality_report(tmp_path: Path):
    content = tmp_path / "content"
    video = _write_episode(content)
    templates = tmp_path / "templates"
    package_dir = _write_template(templates / "cinematic-doc")
    _write_inspection(package_dir)
    _write_mapping(package_dir)
    settings = Settings(
        content_root=content,
        after_effects=AfterEffectsSettings(templates_dir=templates),
    )
    build_template_direction(video, template_id="cinematic-doc", settings=settings)
    qa_path = video / "cache" / "qa" / "report.json"
    qa_path.parent.mkdir(parents=True)
    qa_path.write_text(
        json.dumps(
            {
                "ok": True,
                "summary": "0/0 checks passed, 0 error(s), 0 warning(s)",
                "checks": [],
            }
        ),
        encoding="utf-8",
    )

    report = review_after_effects_episode(video, settings=settings, extract_frames=False)
    report_path = write_template_review_report(report)
    merged_path = merge_template_review_into_quality_report(report)

    saved = json.loads(report_path.read_text(encoding="utf-8"))
    merged = json.loads(qa_path.read_text(encoding="utf-8"))
    assert report.ok is True
    assert saved["template_id"] == "cinematic-doc"
    assert saved["artifacts"]["frames"]["enabled"] is False
    assert merged_path == qa_path
    assert merged["after_effects"]["template_id"] == "cinematic-doc"
    assert merged["checks"][0]["name"] == "after_effects_template_review"


def test_ae_review_flags_text_that_exceeds_template_limits(tmp_path: Path):
    content = tmp_path / "content"
    video = _write_episode(content)
    templates = tmp_path / "templates"
    package_dir = _write_template(templates / "cinematic-doc")
    _write_inspection(package_dir)
    _write_mapping(package_dir)
    settings = Settings(
        content_root=content,
        after_effects=AfterEffectsSettings(templates_dir=templates),
    )
    build_template_direction(video, template_id="cinematic-doc", settings=settings)
    typography_path = video / "cache" / "ae" / "directing" / "typography-plan.json"
    typography = json.loads(typography_path.read_text(encoding="utf-8"))
    typography["scenes"][0]["line_length_constraints"]["max_chars"] = 4
    typography_path.write_text(json.dumps(typography), encoding="utf-8")

    report = review_after_effects_episode(video, settings=settings, extract_frames=False)

    assert report.ok is False
    assert any(issue.code == "text_over_max_chars" for issue in report.errors)


def test_ae_review_cli_writes_review_report(tmp_path: Path):
    from click.testing import CliRunner

    content = tmp_path / "content"
    video = _write_episode(content)
    templates = tmp_path / "templates"
    package_dir = _write_template(templates / "cinematic-doc")
    _write_inspection(package_dir)
    _write_mapping(package_dir)
    settings = Settings(
        content_root=content,
        after_effects=AfterEffectsSettings(templates_dir=templates),
    )
    build_template_direction(video, template_id="cinematic-doc", settings=settings)
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"content_root: {content.as_posix()}\n"
        "after_effects:\n"
        f"  templates_dir: {templates.as_posix()}\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(settings_path),
            "ae",
            "review",
            str(video),
            "--no-frames",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "AE template review:" in result.output
    assert (video / "cache" / "ae" / "review.json").exists()


def test_builtin_template_adapters_are_versioned_and_asset_free():
    adapters = list_template_adapters()

    assert {adapter.adapter_id for adapter in adapters} == {
        "cinematic-documentary",
        "news-explainer",
        "kinetic-shorts",
        "lower-third-pack",
        "intro-outro-pack",
    }
    for adapter in adapters:
        assert adapter.adapter_version
        assert adapter.compatibility_snapshot["recommended_render_mode"]
        assert adapter.smoke_policy["required"] is True
        assert adapter.licensing["redistributes_template_assets"] is False
        assert adapter.licensing["user_must_supply_licensed_template"] is True


def test_template_adapter_export_writes_metadata_without_assets(tmp_path: Path):
    adapter = resolve_template_adapter("cinematic-documentary")

    adapter_path, snapshot_path = write_template_adapter(adapter, tmp_path / "library" / adapter.adapter_id)

    exported = yaml.safe_load(adapter_path.read_text(encoding="utf-8"))
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    assert exported["adapter_id"] == "cinematic-documentary"
    assert exported["licensing"]["redistributes_template_assets"] is False
    assert snapshot["class_id"] == "A"
    assert not (adapter_path.parent / "project.aep").exists()


def test_template_adapter_check_accepts_matching_package(tmp_path: Path):
    package_dir = _write_template(tmp_path / "templates" / "cinematic-doc")
    package = load_template_package(package_dir)
    adapter = resolve_template_adapter("cinematic-documentary")

    report = validate_adapter_against_template(adapter, package)

    assert report.ok is True
    assert report.snapshot["status"] == "compatible"
    assert report.snapshot["package_id"] == "cinematic-doc"


def test_template_adapter_check_rejects_wrong_render_mode(tmp_path: Path):
    package_dir = _write_template(
        tmp_path / "templates" / "cinematic-doc",
        template_id="cinematic-doc",
    )
    package = load_template_package(package_dir)
    adapter = resolve_template_adapter("lower-third-pack")

    report = validate_adapter_against_template(adapter, package)

    assert report.ok is False
    assert report.errors[0].code == "render_mode_mismatch"


def test_ae_adapter_cli_lists_and_checks(tmp_path: Path):
    from click.testing import CliRunner

    content = tmp_path / "content"
    templates = tmp_path / "templates"
    _write_template(templates / "cinematic-doc")
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"content_root: {content.as_posix()}\n"
        "after_effects:\n"
        f"  templates_dir: {templates.as_posix()}\n",
        encoding="utf-8",
    )

    list_result = CliRunner().invoke(cli, ["ae", "adapter", "list"])
    check_result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(settings_path),
            "ae",
            "adapter",
            "check",
            "cinematic-documentary",
            "cinematic-doc",
        ],
    )

    assert list_result.exit_code == 0, list_result.output
    assert "cinematic-documentary" in list_result.output
    assert check_result.exit_code == 0, check_result.output
    assert "AE adapter check: OK" in check_result.output


def test_effective_after_effects_channel_config_uses_episode_overrides(tmp_path: Path):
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
    (video / "obify.yaml").write_text(
        "render:\n"
        "  template: episode-template\n"
        "  mode: overlay\n",
        encoding="utf-8",
    )

    config = effective_after_effects_channel_config(video)

    assert config["renderer"] == "after_effects"
    assert config["template"] == "episode-template"
    assert config["render_mode"] == "overlay"
    assert config["adapter"] == "cinematic-documentary"


def test_channel_template_batch_check_writes_report_and_smoke_cache(tmp_path: Path):
    content = tmp_path / "content"
    first = _write_episode(content)
    channel = first.parents[1]
    second = channel / "videos" / "episode-02"
    second.mkdir(parents=True)
    (second / "manifest.yaml").write_text((first / "manifest.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    templates = tmp_path / "templates"
    package_dir = _write_template(templates / "cinematic-doc")
    _write_inspection(package_dir)
    _write_mapping(package_dir)
    smoke_dir = package_dir / "cache" / "smoke"
    smoke_dir.mkdir(parents=True, exist_ok=True)
    (smoke_dir / "smoke-report.json").write_text(
        json.dumps({"status": "passed", "passed": True, "executed": True}),
        encoding="utf-8",
    )
    (channel / "channel.yaml").write_text(
        "render:\n"
        "  renderer: after_effects\n"
        "  template: cinematic-doc\n"
        "  mode: after_effects\n"
        "  adapter: cinematic-documentary\n",
        encoding="utf-8",
    )
    settings = Settings(content_root=content, after_effects=AfterEffectsSettings(templates_dir=templates))

    report = check_channel_template_compatibility(channel, settings=settings)

    saved = json.loads((channel / "cache" / "ae" / "batch-compatibility.json").read_text(encoding="utf-8"))
    assert report.ok is True
    assert len(report.items) == 2
    assert list(report.smoke_cache) == ["cinematic-doc"]
    assert report.smoke_cache["cinematic-doc"]["passed"] is True
    assert saved["items"][0]["template_id"] == "cinematic-doc"
    assert saved["smoke_cache"]["cinematic-doc"]["status"] == "passed"


def test_ae_batch_check_cli_reports_channel_compatibility(tmp_path: Path):
    from click.testing import CliRunner

    content = tmp_path / "content"
    video = _write_episode(content)
    channel = video.parents[1]
    templates = tmp_path / "templates"
    package_dir = _write_template(templates / "cinematic-doc")
    _write_inspection(package_dir)
    _write_mapping(package_dir)
    (channel / "channel.yaml").write_text(
        "render:\n"
        "  renderer: after_effects\n"
        "  template: cinematic-doc\n"
        "  mode: after_effects\n",
        encoding="utf-8",
    )
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"content_root: {content.as_posix()}\n"
        "after_effects:\n"
        f"  templates_dir: {templates.as_posix()}\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        cli,
        ["--settings", str(settings_path), "ae", "batch-check", str(channel)],
    )

    assert result.exit_code == 0, result.output
    assert "AE batch compatibility: OK" in result.output
    assert (channel / "cache" / "ae" / "batch-compatibility.json").exists()


def test_template_smoke_prepares_config_and_report(tmp_path: Path):
    package_dir = _write_template(tmp_path / "templates" / "cinematic-doc")
    _write_inspection(package_dir)
    _write_mapping(package_dir)
    package = load_template_package(package_dir)

    result = smoke_template_package(package, settings=Settings())

    config = json.loads(result.config_path.read_text(encoding="utf-8"))
    report = json.loads(result.report_path.read_text(encoding="utf-8"))
    assert result.status == "prepared"
    assert result.executed is False
    assert result.passed is False
    assert result.output_path == package_dir / "cache" / "smoke" / "smoke-render.mp4"
    assert config["template"]["id"] == "cinematic-doc"
    assert config["replacements"][0]["value"] == "OBIFY SMOKE TEST"
    assert (package_dir / "cache" / "smoke" / "placeholder.png").exists()
    assert (package_dir / "cache" / "smoke" / "silent.wav").exists()
    assert report["status"] == "prepared"


def test_template_smoke_execute_reports_missing_optional_dependency(tmp_path: Path, monkeypatch):
    package_dir = _write_template(tmp_path / "templates" / "cinematic-doc")
    _write_inspection(package_dir)
    _write_mapping(package_dir)
    package = load_template_package(package_dir)
    monkeypatch.setattr("importlib.util.find_spec", lambda name: None)

    result = smoke_template_package(package, settings=Settings(), execute=True)

    report = json.loads(result.report_path.read_text(encoding="utf-8"))
    assert result.status == "failed"
    assert result.executed is True
    assert result.passed is False
    assert "after-effects-automation" in report["errors"][0]


def test_smoke_required_guard(tmp_path: Path):
    from obify.templates import TemplateSmokeError, assert_smoke_passed_if_required

    package = load_template_package(_write_template(tmp_path / "templates" / "cinematic-doc"))
    settings = Settings(after_effects=AfterEffectsSettings(require_smoke_render=True))

    with pytest.raises(TemplateSmokeError, match="has not passed smoke"):
        assert_smoke_passed_if_required(package, settings=settings)


def test_ae_template_smoke_cli_prepares(tmp_path: Path):
    from click.testing import CliRunner

    content = tmp_path / "content"
    global_templates = tmp_path / "global-templates"
    package_dir = _write_template(global_templates / "cinematic-doc")
    _write_inspection(package_dir)
    _write_mapping(package_dir)
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"content_root: {content.as_posix()}\n"
        "after_effects:\n"
        f"  templates_dir: {global_templates.as_posix()}\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(settings_path),
            "ae",
            "template",
            "smoke",
            "cinematic-doc",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "AE template smoke: cinematic-doc (prepared)" in result.output
    assert (package_dir / "cache" / "smoke" / "smoke-config.json").exists()
    assert (package_dir / "cache" / "smoke" / "smoke-report.json").exists()


def test_template_trust_metadata_defaults_to_unreviewed(tmp_path: Path):
    package = load_template_package(_write_template(tmp_path / "templates" / "cinematic-doc"))

    assert package.manifest.trust.reviewed is False
    assert package.manifest.trust.license_confirmed is False
    assert package.manifest.trust.user_supplied is True


def test_template_security_report_warns_for_scripts_expressions_and_license(tmp_path: Path):
    package_dir = _write_template(tmp_path / "templates" / "cinematic-doc")
    (package_dir / "setup.jsx").write_text("alert('review me');", encoding="utf-8")
    _write_inspection(package_dir)
    layer_index = json.loads((package_dir / "cache" / "layer-index.json").read_text(encoding="utf-8"))
    layer_index["expression_layers"] = [
        {"comp": "Main Render", "index": 3, "name": "Animated Control", "type": "precomp"}
    ]
    (package_dir / "cache" / "layer-index.json").write_text(json.dumps(layer_index), encoding="utf-8")
    package = load_template_package(package_dir)

    report = assess_template_security(package)

    codes = {issue.code for issue in report.issues}
    assert report.ok is False
    assert "license_not_confirmed" in codes
    assert "script_file_present" in codes
    assert "expression_layer_present" in codes
    saved = json.loads((package_dir / "cache" / "security-report.json").read_text(encoding="utf-8"))
    assert saved["package_id"] == "cinematic-doc"
    assert saved["script_files"][0].endswith("setup.jsx")


def test_template_security_report_accepts_reviewed_template(tmp_path: Path):
    package_dir = _write_template(tmp_path / "templates" / "cinematic-doc")
    raw = yaml.safe_load((package_dir / "template.obify.yaml").read_text(encoding="utf-8"))
    raw["trust"] = {
        "reviewed": True,
        "source": "envato",
        "notes": "User supplied locally.",
        "license_confirmed": True,
        "user_supplied": True,
    }
    (package_dir / "template.obify.yaml").write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    _write_inspection(package_dir)
    package = load_template_package(package_dir)

    report = assess_template_security(package)

    assert report.ok is True
    assert report.warnings == ()


def test_ae_template_security_cli_reports_warnings(tmp_path: Path):
    from click.testing import CliRunner

    content = tmp_path / "content"
    templates = tmp_path / "templates"
    _write_template(templates / "cinematic-doc")
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"content_root: {content.as_posix()}\n"
        "after_effects:\n"
        f"  templates_dir: {templates.as_posix()}\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        cli,
        ["--settings", str(settings_path), "ae", "template", "security", "cinematic-doc"],
    )

    assert result.exit_code == 0, result.output
    assert "AE template security: needs review" in result.output
    assert "license_not_confirmed" in result.output
    assert (templates / "cinematic-doc" / "cache" / "security-report.json").exists()


def test_ae_doctor_reports_missing_after_effects(tmp_path: Path, monkeypatch):
    from click.testing import CliRunner

    import obify.cli.ae_commands as ae_commands

    monkeypatch.setattr(ae_commands.shutil, "which", lambda name: None)
    monkeypatch.setattr(ae_commands.importlib.util, "find_spec", lambda name: None)
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(f"content_root: {(tmp_path / 'content').as_posix()}\n", encoding="utf-8")

    result = CliRunner().invoke(cli, ["--settings", str(settings_path), "ae", "doctor"])

    assert result.exit_code == 1
    assert "After Effects app not found" in result.output
    assert "after-effects-automation is not installed" in result.output


def test_produce_preflight_exports_ae_config_and_report(tmp_path: Path):
    content = tmp_path / "content"
    video = _write_episode(content)
    templates = tmp_path / "templates"
    package_dir = _write_template(templates / "cinematic-doc")
    raw = yaml.safe_load((package_dir / "template.obify.yaml").read_text(encoding="utf-8"))
    raw["trust"] = {
        "reviewed": True,
        "source": "local-test",
        "license_confirmed": True,
        "user_supplied": True,
    }
    (package_dir / "template.obify.yaml").write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    _write_inspection(package_dir)
    _write_mapping(package_dir)
    settings = Settings(content_root=content, after_effects=AfterEffectsSettings(templates_dir=templates))

    result = produce_video(
        video,
        settings=settings,
        options=ProduceOptions(
            template_id="cinematic-doc",
            skip_generation=True,
            skip_render=True,
            skip_review=True,
            allow_unapproved_plan=True,
        ),
    )

    stages = {stage.name: stage.status for stage in result.stages}
    assert result.ok is True
    assert stages["template"] == "completed"
    assert stages["ae_direction"] == "completed"
    assert stages["ae_export"] == "completed"
    assert stages["render"] == "skipped"
    assert (video / "cache" / "ae" / "render-config.json").exists()
    saved = json.loads((video / "cache" / "produce" / "report.json").read_text(encoding="utf-8"))
    assert saved["ok"] is True


def test_produce_blocks_unreviewed_template_without_approval(tmp_path: Path):
    content = tmp_path / "content"
    video = _write_episode(content)
    templates = tmp_path / "templates"
    package_dir = _write_template(templates / "cinematic-doc")
    _write_inspection(package_dir)
    _write_mapping(package_dir)
    settings = Settings(content_root=content, after_effects=AfterEffectsSettings(templates_dir=templates))

    with pytest.raises(ProduceError, match="template security needs review"):
        produce_video(
            video,
            settings=settings,
            options=ProduceOptions(
                template_id="cinematic-doc",
                skip_generation=True,
                skip_render=True,
                skip_review=True,
            ),
        )

    report = json.loads((video / "cache" / "produce" / "report.json").read_text(encoding="utf-8"))
    assert report["ok"] is False
    assert report["stages"][-1]["name"] == "failed"


def test_produce_cli_runs_preflight(tmp_path: Path):
    from click.testing import CliRunner

    content = tmp_path / "content"
    video = _write_episode(content)
    templates = tmp_path / "templates"
    package_dir = _write_template(templates / "cinematic-doc")
    raw = yaml.safe_load((package_dir / "template.obify.yaml").read_text(encoding="utf-8"))
    raw["trust"] = {
        "reviewed": True,
        "source": "local-test",
        "license_confirmed": True,
        "user_supplied": True,
    }
    (package_dir / "template.obify.yaml").write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    _write_inspection(package_dir)
    _write_mapping(package_dir)
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"content_root: {content.as_posix()}\n"
        "after_effects:\n"
        f"  templates_dir: {templates.as_posix()}\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(settings_path),
            "produce",
            str(video),
            "--template",
            "cinematic-doc",
            "--skip-generation",
            "--skip-render",
            "--skip-review",
            "--allow-unapproved-plan",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "Produce complete" in result.output
    assert "ae_export" in result.output
