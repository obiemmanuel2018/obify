"""V2 template contracts and adapters."""

from obify.templates.abstraction import StaticTemplateAdapter, TemplateRegistry, TemplateRouter, TemplateSpec
from obify.templates.ae_adapter_v2 import AfterEffectsEnvironment, AfterEffectsTemplateAdapter
from obify.templates.ae_v2 import AETemplateError, Package, approve_trust, assess_security, load_package, validate_mapping
from obify.templates.library_v2 import discover_template_library_paths, load_template_registry, register_template_spec

__all__ = [
    "AETemplateError",
    "AfterEffectsEnvironment",
    "AfterEffectsTemplateAdapter",
    "Package",
    "StaticTemplateAdapter",
    "TemplateRegistry",
    "TemplateRouter",
    "TemplateSpec",
    "approve_trust",
    "assess_security",
    "discover_template_library_paths",
    "load_package",
    "load_template_registry",
    "register_template_spec",
    "validate_mapping",
]
