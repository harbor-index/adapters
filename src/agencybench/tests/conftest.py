"""Keep tests offline. Integration tests explicitly request the pinned sources."""
import os
from pathlib import Path

import pytest

from agencybench.pins import check_sources
from agencybench.registry import select_scenarios


@pytest.fixture(scope="session")
def upstream_root():
    configured = os.environ.get("AGENCYBENCH_UPSTREAM_ROOT")
    sibling = Path(__file__).resolve().parents[4] / "upstream" / "AgencyBench"
    root = Path(configured).expanduser().resolve() if configured else sibling
    if not configured and not (root / "AgencyBench-v2").is_dir():
        pytest.skip("Integration test requires AGENCYBENCH_UPSTREAM_ROOT at the pinned revision")
    for spec in select_scenarios("implemented"):
        check_sources(spec.scenario_id, root / spec.upstream_rel_path)
    return root
