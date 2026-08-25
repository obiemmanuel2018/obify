"""Internal entrypoint executed by the signed platform installers."""

from __future__ import annotations

import argparse
from pathlib import Path

from obify.app.installer import activate_staged_runtime
from obify.app.runtime import default_runtime_layout


def main() -> None:
    parser = argparse.ArgumentParser(prog="obify-runtime-install")
    parser.add_argument("--version", required=True)
    parser.add_argument("--staged-runtime", required=True, type=Path)
    parser.add_argument("--plugin", required=True, type=Path)
    parser.add_argument("--marketplace", type=Path)
    args = parser.parse_args()
    activate_staged_runtime(
        layout=default_runtime_layout(),
        version=args.version,
        staged_runtime=args.staged_runtime,
        bundled_plugin=args.plugin,
        marketplace_path=args.marketplace,
    )


if __name__ == "__main__":
    main()
