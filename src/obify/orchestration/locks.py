from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path


class LockError(RuntimeError):
    """Raised when an Obify lock cannot be acquired."""


@contextmanager
def file_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        handle = path.open("x", encoding="utf-8")
    except FileExistsError as exc:
        raise LockError(f"lock already exists: {path}") from exc
    try:
        handle.write("locked\n")
        handle.close()
        yield path
    finally:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
