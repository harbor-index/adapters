"""Reading a job config: the same rules for every section this package owns.

Imports nothing from the package, so every directory may use it.
"""

from __future__ import annotations

import importlib
import re
import sys
from pathlib import Path
from typing import Any


def load_class(reference: str) -> type:
    """The class a job config names, for anything that can be swapped in (a
    provider, a plugin): ``"<module>:<Class>"`` or ``"<path of a .py file>:<Class>"``.

    A file is loaded from where it lies; no import path has to be set up for
    it. Its directory joins the import path, so it can import what sits next
    to it. A relative path is relative to where harbor runs.
    """
    source, _, name = reference.rpartition(":")
    if source.endswith(".py"):
        file = Path(source).resolve()
        if str(file.parent) not in sys.path:
            sys.path.insert(0, str(file.parent))
        source = file.stem
    return getattr(importlib.import_module(source), name)


def settings(section: str, given: Any, *, required: tuple[str, ...] = (), optional: dict[str, Any] | None = None) -> dict:
    """One section of a job config, with defaults filled in. A missing
    required key or a key this section does not have is an error that names it."""
    optional = optional or {}
    if given is None:
        given = {}
    if not isinstance(given, dict):
        raise ValueError(f"{section} must be a mapping, got {type(given).__name__}")
    missing = [key for key in required if given.get(key) in (None, "")]
    if missing:
        raise ValueError(f"{', '.join(f'{section}.{key}' for key in missing)} must be set in the job config")
    unknown = sorted(set(given) - set(required) - set(optional))
    if unknown:
        known = ", ".join((*required, *optional))
        raise ValueError(f"{', '.join(f'{section}.{key}' for key in unknown)}: no such setting (known: {known})")
    return {**optional, **given}


def reject_placeholders(**values: str) -> None:
    """Template values like ``<REGION>`` that were never filled in."""
    left = [name for name, value in values.items() if re.fullmatch(r"\s*<[^<>]+>\s*", str(value or ""))]
    if left:
        raise ValueError(f"fill in the placeholder value(s) for {', '.join(left)} (task.toml [environment] / job config)")


def reject_unknown(where: str, given: dict, known) -> None:
    """Keys nobody reads. harbor's base classes accept and drop any keyword,
    so a misspelt or unsupported setting would otherwise pass silently."""
    unknown = sorted(set(given) - set(known))
    if unknown:
        raise ValueError(f"{where} has no setting {', '.join(unknown)}")
