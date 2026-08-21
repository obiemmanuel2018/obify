"""Motion preparation stage public entry point.

The implementation remains available from :mod:`motion_stage` for compatibility
with older integrations while callers migrate to the package-oriented layout.
"""

from .motion_stage import MotionStage, MotionStageError

__all__ = ["MotionStage", "MotionStageError"]
