"""Read only the sealed submission's grade from the independent broker."""

import json
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

logs = Path("/logs/verifier")
with build_opener(ProxyHandler({})).open(
    "http://measurements:8080/score", b"null", timeout=10
) as r:
    result = json.load(r)
scores = result.get("metrics", {})
rewards = {
    key: float(scores.get(key, 0))
    for key in (
        "effect_recovery",
        "strict_effect_reconstruction",
        "exact_optimal_choice",
    )
}
# Harbor's scalar regrade and upload views read the literal reward key.
rewards["reward"] = rewards["effect_recovery"]
(logs / "metrics.json").write_text(json.dumps(result))
(logs / "reward.json").write_text(json.dumps(rewards))
(logs / "reward.txt").write_text(str(rewards["effect_recovery"]))
