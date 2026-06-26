"""After Effects renderer integration boundary."""

__all__ = ["AfterEffectsV2Renderer", "NexrenderRunner", "export_nexrender_job"]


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
    raise AttributeError(name)
