"""After Effects renderer integration boundary."""

__all__ = [
    "AfterEffectsInspectionError",
    "AfterEffectsInspectionResult",
    "AfterEffectsV2Renderer",
    "NexrenderRunner",
    "export_nexrender_job",
    "inspect_after_effects_project",
    "resolve_after_effects_app",
]


def __getattr__(name: str):
    if name == "AfterEffectsV2Renderer":
        from obify.renderers.after_effects.renderer import AfterEffectsV2Renderer

        return AfterEffectsV2Renderer
    if name == "NexrenderRunner":
        from obify.renderers.after_effects.nexrender import NexrenderRunner

        return NexrenderRunner
    if name == "export_nexrender_job":
        from obify.renderers.after_effects.nexrender import export_nexrender_job

        return export_nexrender_job
    if name == "AfterEffectsInspectionError":
        from obify.renderers.after_effects.inspector import AfterEffectsInspectionError

        return AfterEffectsInspectionError
    if name == "AfterEffectsInspectionResult":
        from obify.renderers.after_effects.inspector import AfterEffectsInspectionResult

        return AfterEffectsInspectionResult
    if name == "inspect_after_effects_project":
        from obify.renderers.after_effects.inspector import inspect_after_effects_project

        return inspect_after_effects_project
    if name == "resolve_after_effects_app":
        from obify.renderers.after_effects.inspector import resolve_after_effects_app

        return resolve_after_effects_app
    raise AttributeError(name)
