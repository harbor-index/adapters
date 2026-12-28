"""Offline public-cell controls. Run inside the harvest verifier image only."""

import json
import secrets
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

import verify as v

m = json.loads((v.PRIVATE / "evaluation.json").read_text())
cells = [v.Cell(**c) for c in m["cells"] if c["tier"] == "public"]
assert len(cells) == 3 and m["task_id"] == "repo_rts_harvest_engine"
paths = [v.deliverable_path(p) for p in m["deliverable_paths"]]
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    root.chmod(0o711)
    ref = root / "reference"
    shutil.copytree("/fixture/environment/game", ref)
    shutil.copytree("/fixture/solution/reference", ref, dirs_exist_ok=True)
    for i, cell in enumerate(cells):
        observations = []
        read = v.game_observation

        def observe(path, uid, read=read, observations=observations):
            data = read(path, uid)
            observations.append(data)
            return data

        for j, mode in enumerate(
            ["proper", "starter", "invalid_input", "substituted_input"]
        ):
            v.WORKSPACE = ref if j == 0 else Path("/fixture/environment/game")
            reader = observe
            if j >= 2:
                fixture = b"invalid" if mode == "invalid_input" else observations[0]

                def reader(path, uid, read=read, fixture=fixture):
                    # Preserve the normal worker file checks before substituting test data.
                    read(path, uid)
                    return fixture

            with patch.object(v, "game_observation", side_effect=reader):
                result = v.evaluate_cell(
                    m, cell, 65536 + secrets.randbelow(4000000) * 512, root, paths
                )
            print(
                json.dumps(
                    {
                        "public_cell": i + 1,
                        "control": mode,
                        "outcome": result.outcome,
                        "passed": result.passed,
                    }
                ),
                flush=True,
            )
