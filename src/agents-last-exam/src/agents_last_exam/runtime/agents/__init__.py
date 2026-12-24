"""Harbor entry point: the classes `agents[].import_path` names. Depends on harbor's BaseEnvironment only; may import harbor."""

from .windows import WindowsAgent

__all__ = ["WindowsAgent"]
