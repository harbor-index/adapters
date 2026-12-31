"""Derive content-free candidate/finish diagnostics identically for either side.

This never invokes an agent, changes a score, or emits source/model text.
The sanity gate is deliberately stricter than the benchmark's binary grader:
a legitimate scored zero is retained, but truncation/unchanged starter halts
new trials pending a decision. No valid trial is rerun.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path

REASONS = {"stop", "length", "tool-calls", "content-filter", "error", "unknown", "other"}

def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def diagnose(trial_dir: Path, starter: Path, side: str, cap: int) -> dict:
    if side not in {"original", "harbor"} or type(cap) is not int or cap <= 0:
        raise ValueError("Invalid side or response cap")
    result = json.loads((trial_dir/"result.json").read_text(encoding="utf-8"))
    if (side == "original") != (result["config"]["verifier"]["disable"] is True):
        raise ValueError("Side does not match verification setting")
    artifact = trial_dir/"artifacts/app/solution.py"
    if (not artifact.is_file() or not artifact.resolve().is_relative_to(trial_dir.resolve())
        or any(p.is_symlink() for p in (artifact, artifact.parent, artifact.parent.parent))):
        raise ValueError("Missing/untrusted candidate artifact")
    manifest = json.loads((trial_dir/"artifacts/manifest.json").read_text(encoding="utf-8"))
    matches = [x for x in manifest if x.get("source") == "/app/solution.py"]
    if len(matches) != 1 or matches[0].get("status") != "ok":
        raise ValueError("Candidate transfer not verified")
    sb, cb = starter.read_bytes(), artifact.read_bytes()
    reasons, lengths, output = [], [], []
    with (trial_dir/"agent/opencode.txt").open(encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if row.get("type") != "step_finish":
                continue
            part = row.get("part", {})
            reason = part.get("reason")
            reasons.append(reason if reason in REASONS else "unknown")
            n = (part.get("tokens") or {}).get("output")
            if type(n) is int and n >= 0:
                output.append(n)
            if reason == "length":
                lengths.append(n if type(n) is int and n >= 0 else None)
    unchanged = sb == cb
    return {
        "trial_id": result["id"], "task_id": "ClassEval_"+result["task_name"].rsplit("-",1)[-1],
        "side": side, "starter_sha256": digest(sb), "candidate_sha256": digest(cb),
        "unchanged_starter": unchanged, "step_finish_count": len(reasons),
        "length_finish_count": len(lengths), "length_finish_output_tokens": lengths,
        "terminal_finish_reason": reasons[-1] if reasons else None,
        "max_observed_output_tokens": max(output) if output else None,
        "configured_response_cap": cap,
        "sanity_gate_pass": bool(reasons) and reasons[-1] == "stop" and not lengths and not unchanged
                            and len(output) == len(reasons) and max(output, default=0) <= cap,
    }

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--trial-dir", type=Path, required=True)
    ap.add_argument("--starter", type=Path, required=True)
    ap.add_argument("--side", choices=("original", "harbor"), required=True)
    ap.add_argument("--response-cap", type=int, required=True)
    ap.add_argument("--require-sanity-pass", action="store_true")
    args = ap.parse_args()
    data = diagnose(args.trial_dir, args.starter, args.side, args.response_cap)
    print(json.dumps(data, indent=2))
    if args.require_sanity_pass and not data["sanity_gate_pass"]:
        raise SystemExit(2)

if __name__=="__main__":
    main()
