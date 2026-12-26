"""Cloud APIs: create, wait for, describe and delete a VM. No harbor imports and no knowledge of CUA or tasks."""

from __future__ import annotations

import importlib
import inspect

from ..config import load_class, settings
from .base import VmProvider

# Cloud vendors this package implements: provider name -> (module, class).
_VENDORS = {
    "volcengine": ("volcengine", "VolcengineProvider"),
    "tencent": ("tencent", "TencentProvider"),
}


def build_provider(provider: str | None, params: dict | None) -> VmProvider:
    """The provider a job config names, built from its ``provider_params``.

    ``provider`` is either a cloud vendor this package implements or a class
    of your own, ``"<module>:<Class>"`` or ``"<path of a .py file>:<Class>"``
    (see ``config.load_class``). Either way the provider is built as
    ``Class(**provider_params)``, and what the parameters are is up to it.
    """
    vendors = ", ".join(_VENDORS)
    if not isinstance(provider, str) or not provider:
        raise ValueError(
            f"provider must be a cloud vendor ({vendors}) or a class '<module>:<Class>'"
        )
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise TypeError(
            f"provider_params must be a mapping, got {type(params).__name__}"
        )
    if ":" in provider:
        return load_class(provider)(**params)
    if provider not in _VENDORS:
        raise ValueError(
            f"provider must be a cloud vendor ({vendors}) or a class '<module>:<Class>', got {provider!r}"
        )
    module, name = _VENDORS[provider]
    vendor = getattr(importlib.import_module(f"{__name__}.{module}"), name)
    sections = [n for n in inspect.signature(vendor.__init__).parameters if n != "self"]
    return vendor(
        **settings("provider_params", params, optional=dict.fromkeys(sections))
    )
