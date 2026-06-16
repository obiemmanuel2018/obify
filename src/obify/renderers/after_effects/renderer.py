from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path
from typing import Any

import yaml

from obify.core.settings import AfterEffectsSettings, Settings
from obify.renderers.base import RenderRequest, Renderer
from obify.renderers.after_effects.supervision import (
    attempts_to_dict,
    classify_after_effects_failure,
    failures_to_dict,
    recommended_repair_attempts,
)
from obify.templates import (
    AEConfigExportError,
    TemplateDiscoveryError,
    TemplateSmokeError,
    assert_smoke_passed_if_required,
    export_ae_config,
    resolve_template_package,
)


class AfterEffectsRenderer:
    """Renderer boundary for Adobe After Effects template automation."""

    renderer_name = "after_effects"

    def __init__(
        self,
        *,
        app_exe: str | None = None,
        aerender_exe: str | None = None,
        templates_dir: Path | None = None,
        content_root: Path | None = None,
        template: str | None = None,
        render_mode: str | None = None,
        allow_title_fallback: bool = True,
        optional_overlay_passes: bool = False,
        ffmpeg_exe: str | None = None,
        ffmpeg_temp_dir: Path | None = None,
        base_renderer: Renderer | None = None,
        require_smoke_render: bool = False,
        require_dependency: bool = True,
    ) -> None:
        self.app_exe = app_exe
        self.aerender_exe = aerender_exe
        self.templates_dir = templates_dir
        self.content_root = content_root
        self.template = template
        self.render_mode = render_mode
        self.allow_title_fallback = allow_title_fallback
        self.optional_overlay_passes = optional_overlay_passes
        self.ffmpeg_exe = ffmpeg_exe
        self.ffmpeg_temp_dir = ffmpeg_temp_dir
        self.base_renderer = base_renderer
        self.require_smoke_render = require_smoke_render
        if require_dependency and importlib.util.find_spec("ae_automation") is None:
            raise RuntimeError(
                "after_effects renderer requires the optional package "
                "`after-effects-automation`. Install it with "
                "`pip install -e .[after-effects]` and make sure Adobe After "
                "Effects/aerender is installed."
            )

    def render(self, request: RenderRequest) -> Path:
        if request.video_dir is None:
            raise RuntimeError("after_effects renderer requires RenderRequest.video_dir")
        video_dir = request.video_dir.resolve()
        report_path = video_dir / "cache" / "ae" / "render-report.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)

        template_id = self._selected_template(video_dir)
        if template_id is None:
            self._write_report(
                report_path,
                status="failed",
                template_id=None,
                render_mode=None,
                output_path=request.output_path,
                errors=[
                    "no After Effects template selected; set after_effects.template "
                    "in settings or after_effects.template in the episode config"
                ],
            )
            raise RuntimeError("no After Effects template selected")

        settings = self._settings()
        config_path: Path | None = None
        render_mode: str | None = None
        package = None
        try:
            package = resolve_template_package(template_id, settings=settings, project_dir=video_dir)
            assert_smoke_passed_if_required(package, settings=settings)
            render_mode = self._selected_render_mode(video_dir, package.manifest.render_mode)
            if render_mode in {"hybrid", "overlay"}:
                return self._render_hybrid_or_overlay(
                    request,
                    template_id=template_id,
                    render_mode=render_mode,
                    settings=settings,
                    report_path=report_path,
                )
            export = export_ae_config(video_dir, template_id=template_id, settings=settings)
            config_path = export.config_path
            client_result = self._run_client(export.config_path)
            output_path = Path(export.config["output"]["path"])
            if not output_path.exists():
                raise RuntimeError(f"after effects output was not written: {output_path}")
            if output_path.resolve() != request.output_path.resolve():
                request.output_path.parent.mkdir(parents=True, exist_ok=True)
                request.output_path.write_bytes(output_path.read_bytes())
                output_path = request.output_path
            self._write_report(
                report_path,
                status="succeeded",
                template_id=template_id,
                render_mode="after_effects",
                config_path=export.config_path,
                output_path=output_path,
                passes=[
                    {
                        "name": "after_effects_final",
                        "status": "succeeded",
                        "output_path": str(output_path),
                    }
                ],
                client_result=client_result,
                adapter=_adapter_from_video_config(video_dir),
                smoke=_package_smoke_status(package),
            )
            return output_path
        except (
            AEConfigExportError,
            TemplateDiscoveryError,
            TemplateSmokeError,
            ImportError,
            RuntimeError,
        ) as exc:
            if render_mode in {"hybrid", "overlay"} and report_path.exists():
                raise
            failures = classify_after_effects_failure(
                exc,
                render_mode=render_mode,
                output_expected="output was not written" in str(exc).lower(),
            )
            repair_attempts = recommended_repair_attempts(
                failures,
                render_mode=render_mode,
                can_fallback=self._can_fallback(render_mode or ""),
            )
            self._write_report(
                report_path,
                status="failed",
                template_id=template_id,
                render_mode=render_mode,
                config_path=config_path,
                output_path=request.output_path,
                errors=[str(exc)],
                failures=failures_to_dict(failures),
                repair_attempts=attempts_to_dict(repair_attempts),
                adapter=_adapter_from_video_config(video_dir),
                smoke=_package_smoke_status(package) if package is not None else None,
            )
            raise

    def _selected_template(self, video_dir: Path) -> str | None:
        return self.template or _template_from_video_config(video_dir) or None

    def _selected_render_mode(self, video_dir: Path, package_mode: str) -> str:
        return self.render_mode or _render_mode_from_video_config(video_dir) or package_mode

    def _settings(self) -> Settings:
        return Settings(
            content_root=self.content_root or Settings().content_root,
            after_effects=AfterEffectsSettings(
                app_exe=self.app_exe,
                aerender_exe=self.aerender_exe,
                templates_dir=self.templates_dir or AfterEffectsSettings().templates_dir,
                template=self.template,
                render_mode=self.render_mode,
                allow_title_fallback=self.allow_title_fallback,
                optional_overlay_passes=self.optional_overlay_passes,
                require_smoke_render=self.require_smoke_render,
            ),
        )

    def _render_hybrid_or_overlay(
        self,
        request: RenderRequest,
        *,
        template_id: str,
        render_mode: str,
        settings: Settings,
        report_path: Path,
    ) -> Path:
        assert request.video_dir is not None
        video_dir = request.video_dir.resolve()
        base_path = video_dir / "cache" / "build" / "base.mp4"
        final_path = video_dir / "cache" / "build" / "final.mp4"
        ae_pass_path = _ae_pass_output_path(video_dir, template_id, render_mode)
        passes: list[dict[str, Any]] = []
        render_failures: list[dict[str, Any]] = []
        repair_attempts_payload: list[dict[str, Any]] = []

        base_output = self._base_renderer().render(
            RenderRequest(
                scene_list=request.scene_list,
                output_path=base_path,
                video_dir=video_dir,
                scope_id=request.scope_id,
            )
        )
        passes.append({
            "name": "ffmpeg_base",
            "status": "succeeded",
            "output_path": str(base_output),
        })

        export = export_ae_config(
            video_dir,
            template_id=template_id,
            settings=settings,
            render_mode=render_mode,
            output_path=ae_pass_path,
            base_video_path=base_path,
            ae_pass_output_path=ae_pass_path,
        )
        try:
            client_result = self._run_client(export.config_path)
            if not ae_pass_path.exists():
                raise RuntimeError(f"after effects {render_mode} pass was not written: {ae_pass_path}")
            passes.append({
                "name": f"after_effects_{render_mode}_pass",
                "status": "succeeded",
                "output_path": str(ae_pass_path),
            })
        except (ImportError, RuntimeError) as exc:
            client_result = None
            failures = classify_after_effects_failure(
                exc,
                render_mode=render_mode,
                output_expected="was not written" in str(exc).lower(),
            )
            repair_attempts = recommended_repair_attempts(
                failures,
                render_mode=render_mode,
                can_fallback=self._can_fallback(render_mode),
            )
            render_failures = failures_to_dict(failures)
            repair_attempts_payload = attempts_to_dict(repair_attempts)
            passes.append({
                "name": f"after_effects_{render_mode}_pass",
                "status": "failed",
                "output_path": str(ae_pass_path),
                "error": str(exc),
                "failures": render_failures,
                "repair_attempts": repair_attempts_payload,
            })
            if not self._can_fallback(render_mode):
                self._write_report(
                    report_path,
                    status="failed",
                    template_id=template_id,
                    render_mode=render_mode,
                    config_path=export.config_path,
                    output_path=request.output_path,
                    passes=passes,
                    errors=[str(exc)],
                    failures=render_failures,
                    repair_attempts=repair_attempts_payload,
                    adapter=_adapter_from_video_config(video_dir),
                    smoke=_package_smoke_status(resolve_template_package(template_id, settings=settings, project_dir=video_dir)),
                )
                raise

        final_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(base_path, final_path)
        request.output_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(final_path, request.output_path)
        passes.append({
            "name": "ffmpeg_finalize",
            "status": "succeeded",
            "output_path": str(request.output_path),
            "strategy": "base_passthrough",
        })
        self._write_report(
            report_path,
            status="succeeded",
            template_id=template_id,
            render_mode=render_mode,
            config_path=export.config_path,
            output_path=request.output_path,
            passes=passes,
            client_result=client_result,
            failures=render_failures,
            repair_attempts=repair_attempts_payload,
            adapter=_adapter_from_video_config(video_dir),
            smoke=_package_smoke_status(resolve_template_package(template_id, settings=settings, project_dir=video_dir)),
        )
        return request.output_path

    def _base_renderer(self) -> Renderer:
        if self.base_renderer is not None:
            return self.base_renderer
        from obify.renderers.ffmpeg.renderer import FFmpegRenderer

        return FFmpegRenderer(ffmpeg_exe=self.ffmpeg_exe, temp_dir=self.ffmpeg_temp_dir)

    def _can_fallback(self, render_mode: str) -> bool:
        if render_mode == "hybrid":
            return self.allow_title_fallback
        if render_mode == "overlay":
            return self.optional_overlay_passes
        return False

    def _run_client(self, config_path: Path) -> Any:
        from ae_automation import Client

        client = Client()
        return client.startBot(str(config_path))

    @staticmethod
    def _write_report(
        path: Path,
        *,
        status: str,
        template_id: str | None,
        render_mode: str | None,
        output_path: Path,
        config_path: Path | None = None,
        passes: list[dict[str, Any]] | None = None,
        client_result: Any = None,
        errors: list[str] | None = None,
        failures: list[dict[str, Any]] | None = None,
        repair_attempts: list[dict[str, Any]] | None = None,
        adapter: dict[str, Any] | None = None,
        smoke: dict[str, Any] | None = None,
    ) -> None:
        payload = {
            "version": 1,
            "status": status,
            "template_id": template_id,
            "render_mode": render_mode,
            "config_path": str(config_path) if config_path else None,
            "output_path": str(output_path),
            "passes": passes or [],
            "client_result": _json_safe(client_result),
            "errors": errors or [],
            "failures": failures or [],
            "repair_attempts": repair_attempts or [],
            "adapter": adapter,
            "smoke": smoke,
        }
        path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _template_from_video_config(video_dir: Path) -> str | None:
    return _string_from_video_and_channel_config(
        video_dir,
        episode_key_paths=(
            ("after_effects", "template"),
            ("after_effects", "template_id"),
            ("render", "template"),
            ("render", "after_effects_template"),
        ),
        channel_key_paths=(
            ("after_effects", "template"),
            ("after_effects", "template_id"),
            ("render", "template"),
            ("render", "after_effects_template"),
        ),
    )


def _render_mode_from_video_config(video_dir: Path) -> str | None:
    value = _string_from_video_and_channel_config(
        video_dir,
        episode_key_paths=(
            ("after_effects", "render_mode"),
            ("render", "mode"),
            ("render", "after_effects_mode"),
        ),
        channel_key_paths=(
            ("after_effects", "render_mode"),
            ("render", "mode"),
            ("render", "after_effects_mode"),
        ),
    )
    return value if value in {"after_effects", "hybrid", "overlay"} else None


def _adapter_from_video_config(video_dir: Path) -> dict[str, Any] | None:
    adapter_id = _string_from_video_and_channel_config(
        video_dir,
        episode_key_paths=(("after_effects", "adapter"), ("render", "adapter")),
        channel_key_paths=(("after_effects", "adapter"), ("render", "adapter")),
    )
    if not adapter_id:
        return None
    try:
        from obify.templates import resolve_template_adapter

        adapter = resolve_template_adapter(adapter_id)
    except Exception:
        return {"id": adapter_id}
    return {"id": adapter.adapter_id, "version": adapter.adapter_version, "family": adapter.family}


def _package_smoke_status(package) -> dict[str, Any]:
    report_path = package.root / "cache" / "smoke" / "smoke-report.json"
    if not report_path.exists():
        return {"template_id": package.id, "status": "missing", "passed": False, "report_path": str(report_path)}
    try:
        data = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"template_id": package.id, "status": "invalid", "passed": False, "report_path": str(report_path)}
    return {
        "template_id": package.id,
        "status": data.get("status") or ("passed" if data.get("passed") else "prepared"),
        "passed": data.get("passed") is True,
        "executed": data.get("executed"),
        "report_path": str(report_path),
    }


def _smoke_status_payload(template_id: str | None, video_dir: Path) -> dict[str, Any] | None:
    if not template_id:
        return None
    try:
        settings = Settings()
        package = resolve_template_package(template_id, settings=settings, project_dir=video_dir)
    except Exception:
        return {"template_id": template_id, "status": "unknown"}
    report_path = package.root / "cache" / "smoke" / "smoke-report.json"
    if not report_path.exists():
        return {"template_id": template_id, "status": "missing", "report_path": str(report_path)}
    try:
        data = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"template_id": template_id, "status": "invalid", "report_path": str(report_path)}
    return {
        "template_id": template_id,
        "status": data.get("status") or ("passed" if data.get("passed") else "prepared"),
        "passed": data.get("passed") is True,
        "report_path": str(report_path),
    }


def _string_from_video_and_channel_config(
    video_dir: Path,
    *,
    episode_key_paths: tuple[tuple[str, ...], ...],
    channel_key_paths: tuple[tuple[str, ...], ...],
) -> str | None:
    episode_value = _string_from_config_files(video_dir, ("obify.yaml", "config.yaml"), episode_key_paths)
    if episode_value:
        return episode_value
    channel_dir = _channel_dir_for_episode(video_dir)
    if channel_dir is None:
        return None
    return _string_from_config_files(channel_dir, ("channel.yaml", "obify.yaml", "config.yaml"), channel_key_paths)


def _string_from_video_config(
    video_dir: Path,
    key_paths: tuple[tuple[str, ...], ...],
) -> str | None:
    return _string_from_config_files(video_dir, ("obify.yaml", "config.yaml"), key_paths)


def _string_from_config_files(
    root: Path,
    names: tuple[str, ...],
    key_paths: tuple[tuple[str, ...], ...],
) -> str | None:
    for name in names:
        path = root / name
        if not path.exists():
            continue
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(raw, dict):
            continue
        for key_path in key_paths:
            value = _nested(raw, key_path)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return None


def _channel_dir_for_episode(video_dir: Path) -> Path | None:
    if video_dir.parent.name == "videos":
        return video_dir.parent.parent
    return None


def _nested(data: dict[str, Any], path: tuple[str, ...]) -> Any:
    current: Any = data
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def _json_safe(value: Any) -> Any:
    try:
        json.dumps(value)
    except TypeError:
        return repr(value)
    return value


def _ae_pass_output_path(video_dir: Path, template_id: str, render_mode: str) -> Path:
    if render_mode == "overlay":
        return video_dir / "cache" / "ae" / "overlays" / f"{template_id}.mov"
    return video_dir / "cache" / "ae" / "title-cards" / f"{template_id}.mp4"
