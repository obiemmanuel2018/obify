from __future__ import annotations

import click
from click.testing import CliRunner

from obify.app.cli.root import _ResilientGroup, _is_invalid_console_handle
from obify.pipeline.observability.progress import CliProgressReporter


def test_invalid_windows_console_handle_is_identified() -> None:
    assert _is_invalid_console_handle(OSError(6, "Windows error: 6"))
    assert not _is_invalid_console_handle(OSError(5, "access denied"))


def test_completed_command_does_not_fail_on_invalid_console_handle() -> None:
    @click.group(cls=_ResilientGroup)
    def command() -> None:
        pass

    @command.command()
    def finish() -> None:
        raise OSError(6, "Windows error: 6")

    result = CliRunner().invoke(command, ["finish"])

    assert result.exit_code == 0


def test_non_console_oserror_still_fails() -> None:
    @click.group(cls=_ResilientGroup)
    def command() -> None:
        pass

    @command.command()
    def fail() -> None:
        raise OSError(5, "access denied")

    result = CliRunner().invoke(command, ["fail"])

    assert result.exit_code != 0


def test_pipeline_progress_disables_only_broken_windows_console() -> None:
    class _BrokenConsole:
        def print(self, value: object) -> None:
            del value
            raise OSError(6, "Windows error: 6")

    reporter = CliProgressReporter(enabled=True, use_rich=False)
    reporter._console = _BrokenConsole()

    reporter._safe_console_print("checkpoint")

    assert reporter._console is None
