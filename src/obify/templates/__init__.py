"""V2 template contracts and adapters."""

from obify.templates.abstraction import StaticTemplateAdapter, TemplateRegistry, TemplateRouter, TemplateSpec
from obify.templates.ae_import import (
    AEImportError,
    AEImportOptions,
    AEImportResult,
    approve_imported_after_effects_template,
    import_after_effects_template,
)
from obify.templates.ae_adapter_v2 import AfterEffectsEnvironment, AfterEffectsTemplateAdapter
from obify.templates.ae_v2 import AETemplateError, Package, approve_trust, assess_security, load_package, validate_mapping
from obify.templates.library_v2 import discover_template_library_paths, load_template_registry, register_template_spec

__all__ = [
    "AEImportError",
    "AEImportOptions",
    "AEImportResult",
    "AETemplateError",
    "AfterEffectsEnvironment",
    "AfterEffectsTemplateAdapter",
    "Package",
    "StaticTemplateAdapter",
    "TemplateRegistry",
    "TemplateRouter",
    "TemplateSpec",
    "approve_trust",
    "approve_imported_after_effects_template",
    "assess_security",
    "discover_template_library_paths",
    "import_after_effects_template",
    "load_package",
    "load_template_registry",
    "register_template_spec",
    "validate_mapping",
]
