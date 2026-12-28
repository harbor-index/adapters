"""Files uploaded to and executed inside the Windows VM. Standard library only; they import nothing from this package."""

from pathlib import Path


def script(name: str) -> str:
    """The text of a guest script, e.g. ``script("manifest.ps1")``."""
    return (Path(__file__).parent / name).read_text(encoding="utf-8")
