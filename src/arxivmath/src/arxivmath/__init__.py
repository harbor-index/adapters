"""Harbor adapter for the MathArena arXivMath benchmark."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from arxivmath.adapter import ArxivMathAdapter

__all__ = ["ArxivMathAdapter"]


def __getattr__(name: str):
    if name == "ArxivMathAdapter":
        from arxivmath.adapter import ArxivMathAdapter

        return ArxivMathAdapter
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
