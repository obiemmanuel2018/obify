"""Installed entrypoint for the V2-only Obify CLI."""

from obify.app.cli.root import cli
from obify.app.cli import commands as _commands  # noqa: F401

__all__ = ["cli"]
