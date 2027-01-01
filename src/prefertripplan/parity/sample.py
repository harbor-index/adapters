"""Draw the fixed parity sample: 6 feasible tasks per level, covering every preference type.

Usage: uv run python parity/sample.py
"""

import json
import random
from collections import Counter
from pathlib import Path

from prefertripplan import upstream

PACKAGE = Path(upstream.__file__).parent
SEED = 20261228
PER_LEVEL = 6


def main() -> None:
    infeasible = json.loads((PACKAGE / "infeasible.json").read_text(encoding="utf-8"))
    rows = [r for r in upstream.load_split("test") if str(r["id"]) not in infeasible]
    rng = random.Random(SEED)
    seen: Counter = Counter()
    chosen = []
    for level in ("easy", "medium", "hard"):
        pool = [r for r in rows if r["level"] == level]
        rng.shuffle(pool)
        kinds = {
            r["id"]: [p["paradigm"] for p in json.loads(r["preferences_json"])]
            for r in pool
        }
        for _ in range(PER_LEVEL):
            # Prefer the least-covered preference types, then the least-covered trip length.
            best = min(
                pool,
                key=lambda r: (
                    min(seen[k] for k in kinds[r["id"]]),
                    sum(seen[k] for k in kinds[r["id"]]),
                    seen[r["days"]],
                ),
            )
            pool.remove(best)
            seen.update([*kinds[best["id"]], best["days"]])
            chosen.append(best["id"])
    out = {"seed": SEED, "per_level": PER_LEVEL, "ids": sorted(chosen)}
    text = json.dumps(out) + "\n"
    (PACKAGE / "parity_ids.json").write_text(text, encoding="utf-8")
    print(text, dict(seen))


if __name__ == "__main__":
    main()
