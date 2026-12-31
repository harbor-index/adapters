import importlib.util
import sys
from pathlib import Path

import pytest

PACKAGE_DIR = Path(__file__).parents[1] / "src" / "personamem_v2"
VERIFIER_PATH = PACKAGE_DIR / "task-template" / "tests" / "verifier.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def verifier():
    """The verifier script that ships inside every generated task."""
    return _load("personamem_verifier", VERIFIER_PATH)
