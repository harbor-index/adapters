"""Export AlgoWorlds world metadata and rendered prompts as JSON.

Run as a standalone script against an upstream checkout::

    python upstream_export.py /path/to/AlgoWorlds > worlds.json

The upstream package is also named ``algoworlds``, so it cannot be imported
inside the adapter's own process. This script puts the checkout first on
``sys.path`` and uses upstream's code (standard library only) to expand the
manifest and render each world's prompt exactly as ``algoworlds evaluate``
does. It never emits hidden instance data.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def export(repo: Path) -> dict:
    sys.path.insert(0, str(repo))
    from algoworlds.manifest import load_public_manifest, resolve_artifact
    from algoworlds.release import verify_release
    from algoworlds.runtime import load_frozen_state, runtime_for

    manifest_path = repo / "benchmark" / "MANIFEST.json"
    verify_release(manifest_path)
    manifest = load_public_manifest(manifest_path)
    worlds = []
    for record in manifest["algorithmic_worlds"]:
        runtime = runtime_for(record["task_family_id"])
        state = load_frozen_state(resolve_artifact(repo, record["instance_artifact"]))
        environment, request = runtime.render_prompt(state)
        worlds.append(
            {
                **record,
                "environment_prompt": environment,
                "user_request": request,
                "cost_budget": runtime.cost_budget(state),
                "submit_tool": runtime.submit_tool,
            }
        )
    return {"manifest_sha256": manifest["manifest_sha256"], "worlds": worlds}


if __name__ == "__main__":
    json.dump(export(Path(sys.argv[1]).resolve()), sys.stdout)
