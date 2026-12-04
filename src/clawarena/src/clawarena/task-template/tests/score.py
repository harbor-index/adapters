"""Verifier: close the session, fetch upstream's per-round results, write the reward.

Unanswered messages are answered with "" by the quizmaster (/finish), which is what
upstream records when the agent returns nothing; their checks still run.
"""
import argparse
import json
import os
import urllib.request
from pathlib import Path

URL = os.environ.get("QUIZ_URL", "http://quizmaster:8000")
ap = argparse.ArgumentParser()
ap.add_argument("--reward-file", type=Path, default=Path("/logs/verifier/reward.txt"))
REWARD = ap.parse_args().reward_file
OUT = REWARD.parent  # results.json and summary.json go next to the reward
CFG = json.loads((Path(__file__).parent / "config.json").read_text(encoding="utf-8"))


def call(method, path, timeout=3600):
    headers = {"Content-Type": "application/json", "X-Verifier-Token": CFG["verifier_token"]}
    req = urllib.request.Request(URL + path, data=b"{}" if method == "POST" else None,
                                 method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


finish = call("POST", "/finish")
res = call("GET", "/results")
(OUT / "results.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")

excluded = set(CFG["excluded_rounds"])
by_id = {r["round_id"]: r for r in res["rounds"]}
scored = [rid for rid in CFG["round_ids"] if rid not in excluded]
passed = [rid for rid in scored if by_id.get(rid, {}).get("passed")]
missing = [rid for rid in CFG["round_ids"] if rid not in by_id]
reward = len(passed) / len(scored) if scored else 0.0
summary = {
    "scenario": CFG["scenario"], "reward": reward, "scored_rounds": len(scored),
    "passed_rounds": len(passed), "excluded_rounds": sorted(excluded),
    "excluded_results": {rid: by_id.get(rid, {}).get("passed") for rid in sorted(excluded)},
    "failed_rounds": [rid for rid in scored if rid not in passed],
    "missing_rounds": missing, "quizmaster_error": res.get("error") or finish.get("error"),
}
(OUT / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
REWARD.write_text(f"{reward:.6f}\n")
print(json.dumps(summary, indent=1))
