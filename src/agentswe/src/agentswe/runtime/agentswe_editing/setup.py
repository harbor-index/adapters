from __future__ import annotations

import sys

from . import paths


def main() -> None:
    """Upstream's `agentswe setup <editing task>` at image build time: the Editing runner's setup hook
    (editing_agentloop_v1.setup) with upstream's own Setup state. The images and Harbor that upstream's generic setup
    prepares first are the evaluator's own (images.json, editing-bin/harbor)."""
    runner = paths.upstream_runner()
    from agentswe import config, registry
    from agentswe.setup import Setup
    cfg = config.load()
    task = registry.find(sys.argv[1])
    runner.setup(cfg, task, Setup(cfg))


if __name__ == "__main__":
    main()
