"""Score the three independent LongRCA accuracy targets (paper section 5.1)."""

import json
import re
import unicodedata
from pathlib import Path


def normalize_role(role):
    """Match scripts/export_paper_results.py at LongRCA revision 71558491."""
    if not isinstance(role, str):
        return ""
    # Only an explicit trailing handoff is metadata. Keep names like Planner (Review).
    name = re.sub(r"\s*\((?:->|→)\s*[^()]+\)\s*$", "", role.strip())
    return " ".join(unicodedata.normalize("NFKC", name).casefold().split())


def score(pred, gold):
    if not isinstance(pred, dict) or pred.get("question_ID") != gold["question_ID"]:
        pred = {}
    role = normalize_role(pred.get("predicted_role"))
    step = pred.get("predicted_step")
    valid = type(step) is int and 0 <= step < gold["length"]
    return {
        "agent_acc": int(bool(role) and role == normalize_role(gold["predicted_role"])),
        "step_acc": int(valid and step == gold["predicted_step"]),
        "step_within_5": int(valid and abs(step - gold["predicted_step"]) <= 5),
    }


if __name__ == "__main__":
    gold = json.loads(Path("/tests/gold.json").read_text())
    path = Path("/workspace/prediction.json")
    try:
        pred = (
            json.loads(path.read_text())
            if path.is_file() and not path.is_symlink()
            else {}
        )
    except (ValueError, OSError, RecursionError):
        pred = {}
    scores = score(pred, gold)
    logs = Path("/logs/verifier")
    (logs / "reward.json").write_text(json.dumps(scores))
    (logs / "reward.txt").write_text(str(scores["step_acc"]))
