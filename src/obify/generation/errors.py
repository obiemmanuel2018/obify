class GenerationError(RuntimeError):
    """Base error for generation planning and execution."""


class GenerationPlanError(GenerationError):
    """Raised when a generation plan cannot be built from a manifest."""


class GenerationCostError(GenerationError):
    """Raised when a generation run would exceed a configured cost limit."""


class GenerationExecutionError(GenerationError):
    """Raised when a generation job fails during provider execution."""


class GenerationOutputError(GenerationError):
    """Raised when a generated output fails media validation."""


class ProviderError(GenerationError):
    """Base error for provider execution failures."""


class RetryableProviderError(ProviderError):
    """Provider failure that may succeed if retried."""


class NonRetryableProviderError(ProviderError):
    """Provider failure that should not be retried without changing inputs."""
