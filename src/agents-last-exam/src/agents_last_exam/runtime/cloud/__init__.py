"""Cloud APIs: create, wait for, describe and delete a VM."""

from __future__ import annotations

from ..config import load_class
from .base import VmProvider
from .tencent import TencentProvider
from .volcengine import VolcengineProvider

_VENDORS = {"volcengine": VolcengineProvider, "tencent": TencentProvider}


def build_provider(provider: str | None, params: dict | None) -> VmProvider:
    """Construct a built-in or trusted module:Class / file.py:Class provider."""
    if not isinstance(provider, str) or (
        provider not in _VENDORS and ":" not in provider
    ):
        raise ValueError(
            f"provider must be a cloud vendor ({', '.join(_VENDORS)}) or a class '<module>:<Class>', got {provider!r}"
        )
    if params is not None and not isinstance(params, dict):
        raise TypeError(
            f"provider_params must be a mapping, got {type(params).__name__}"
        )
    cls = _VENDORS.get(provider) or load_class(provider)
    return cls(**(params or {}))
