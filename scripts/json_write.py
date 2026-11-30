"""Atomic JSON writes shared by every AgentRelay script.

A fixed temporary name (``state.json.tmp``) lets two concurrent writers steal
each other's file, so the second ``os.replace`` raises ``FileNotFoundError``
and the state is silently lost. Every writer must therefore take a unique
temporary file in the destination directory and never leave it behind.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any


def atomic_write_json(path: Path, value: Any, *, mode: int | None = None) -> None:
    """Write ``value`` as JSON so readers never see a partially written file.

    ``mode`` optionally restricts the file permissions after the swap; it is
    applied to the temporary file so the visible file is never looser than
    requested.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent),
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        if mode is not None:
            try:
                temporary.chmod(mode)
            except OSError:
                pass
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()