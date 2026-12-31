from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

ADAPTER_ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS_DIR))

from agentif.adapter import AgentIFAdapter, fetch_eval_json

UPSTREAM_CODE = ADAPTER_ROOT / "src" / "agentif" / "upstream" / "code4eval"


@pytest.fixture(scope="session")
def eval_json() -> Path:
    """Pinned upstream eval.json: $AGENTIF_SOURCE (checkout or file) or the download cache."""
    source = os.environ.get("AGENTIF_SOURCE")
    return fetch_eval_json(Path(source) if source else None)


@pytest.fixture(scope="session")
def records(eval_json: Path) -> list[dict]:
    return json.loads(eval_json.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def tasks_dir(tmp_path_factory, eval_json: Path) -> Path:
    out = tmp_path_factory.mktemp("tasks")
    AgentIFAdapter(out, source=eval_json).run()
    return out


@pytest.fixture(scope="session")
def upstream_checkout() -> Path:
    """A THU-KEG/AgentIF checkout at the pinned commit (needed only for batch_eval.py)."""
    path = os.environ.get("AGENTIF_UPSTREAM_DIR")
    if not path or not (Path(path) / "code4eval" / "batch_eval.py").exists():
        message = "set AGENTIF_UPSTREAM_DIR to an AgentIF checkout at 1a117691"
        if os.environ.get("AGENTIF_STRICT") == "1":
            pytest.fail(message + " (AGENTIF_STRICT=1 turns this skip into a failure)")
        pytest.skip(message)
    return Path(path)


def frozen_response(index: int, record: dict) -> str:
    """Deterministic frozen replies covering several outcome paths.

    Real source-app replies where upstream has them (178 records), otherwise the empty reply
    or a slice of the conversation. Upstream's prediction stage strips every reply.
    """
    output = (record.get("output") or {}).get("content")
    if output:
        return output.strip()
    if index % 3 == 0:
        return ""
    return record["input"][-1]["content"][:400].strip()
