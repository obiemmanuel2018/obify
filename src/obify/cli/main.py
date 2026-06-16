from __future__ import annotations

from obify.cli.root import cli

# Import command modules for Click registration side effects.
from obify.cli import ae_commands as _ae_commands  # noqa: F401
from obify.cli import base_commands as _base_commands  # noqa: F401
from obify.cli import discover_commands as _discover_commands  # noqa: F401
from obify.cli import generation_commands as _generation_commands  # noqa: F401
from obify.cli import operations_commands as _operations_commands  # noqa: F401
from obify.cli import plan_commands as _plan_commands  # noqa: F401
from obify.cli import produce_commands as _produce_commands  # noqa: F401
from obify.cli import publish_commands as _publish_commands  # noqa: F401
from obify.cli import research_commands as _research_commands  # noqa: F401
from obify.cli import render_commands as _render_commands  # noqa: F401
from obify.cli import script_commands as _script_commands  # noqa: F401
from obify.cli import shorts_commands as _shorts_commands  # noqa: F401
from obify.cli import stages_commands as _stages_commands  # noqa: F401
from obify.cli import timeline_commands as _timeline_commands  # noqa: F401


if __name__ == "__main__":
    cli()
