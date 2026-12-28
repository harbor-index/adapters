"""Reading a job config: the same rules for every section this package owns.

Imports nothing from the package, so every directory may use it.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import SplitResult, urlsplit


def model_endpoint(url: str) -> SplitResult:
    endpoint = urlsplit(url)
    if (
        endpoint.scheme != "https"
        or not endpoint.hostname
        or endpoint.username is not None
    ):
        raise ValueError("Model endpoints require HTTPS without embedded credentials")
    return endpoint


def load_class(reference: str) -> type:
    """The class a job config names, for anything that can be swapped in (a
    provider, a plugin): ``"<module>:<Class>"`` or ``"<path of a .py file>:<Class>"``.

    File plugins get their own module namespace, keyed by the resolved path.
    Relative imports (from .helpers import ...) work without changing sys.path.
    """
    if not isinstance(reference, str) or ":" not in reference:
        raise ValueError("Expected module:Class or file.py:Class")
    source, _, name = reference.rpartition(":")
    if not source.endswith(".py"):
        return getattr(importlib.import_module(source), name)

    path = Path(source).resolve(strict=True)
    key = "_ale_plugin_" + hashlib.sha256(bytes(path)).hexdigest()
    if key not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            key, path, submodule_search_locations=[str(path.parent)]
        )
        if spec is None or spec.loader is None:
            raise ImportError(f"Cannot load {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[key] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            del sys.modules[key]
            raise
    return getattr(sys.modules[key], name)


def settings(
    section: str,
    given: Any,
    *,
    required: tuple[str, ...] = (),
    optional: dict[str, Any] | None = None,
) -> dict:
    """One section of a job config, with defaults filled in. A missing
    required key or a key this section does not have is an error that names it."""
    optional = optional or {}
    if given is None:
        given = {}
    if not isinstance(given, dict):
        raise TypeError(f"{section} must be a mapping, got {type(given).__name__}")
    missing = [key for key in required if given.get(key) in (None, "")]
    if missing:
        raise ValueError(
            f"{', '.join(f'{section}.{key}' for key in missing)} must be set in the job config"
        )
    unknown = sorted(set(given) - set(required) - set(optional))
    if unknown:
        known = ", ".join((*required, *optional))
        raise ValueError(
            f"{', '.join(f'{section}.{key}' for key in unknown)}: no such setting (known: {known})"
        )
    return {**optional, **given}


def reject_placeholders(**values: str) -> None:
    """Template values like ``<REGION>`` that were never filled in."""
    left = [
        name
        for name, value in values.items()
        if re.fullmatch(r"\s*<[^<>]+>\s*", str(value or ""))
    ]
    if left:
        raise ValueError(
            f"fill in the placeholder value(s) for {', '.join(left)} (task.toml [environment] / job config)"
        )


def reject_unknown(where: str, given: dict, known) -> None:
    """Keys nobody reads. harbor's base classes accept and drop any keyword,
    so a misspelt or unsupported setting would otherwise pass silently."""
    unknown = sorted(set(given) - set(known))
    if unknown:
        raise ValueError(f"{where} has no setting {', '.join(unknown)}")
