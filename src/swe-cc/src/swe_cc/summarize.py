"""Compute exact upstream pooled micro-averaged SWE-CC metrics over a Harbor job dir.

Matches `swe-cc-arxiv/compliance/report/results.py` definitions:
  - triggering rate = 100 * sum(n_triggered) / sum(n_rules)
  - compliance rate = 100 * sum(n_pass) / sum(n_pass + n_fail)
  - resolve rate    = 100 * sum(resolved) / n_runs
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def summarize_job(job_dir: Path) -> dict[str, Any]:
    """Aggregate all valid `swe_cc_summary.json` files under a Harbor job directory."""
    summaries = sorted(job_dir.rglob("swe_cc_summary.json"))
    error_files = sorted(job_dir.rglob("verifier_error.json"))
    if not summaries and not error_files:
        raise FileNotFoundError(f"No swe_cc_summary.json files found under {job_dir}")

    n_runs = 0
    n_resolved = 0
    tot_rules = 0
    tot_triggered = 0
    tot_pass = 0
    tot_fail = 0
    tot_withheld = 0
    n_invalid_summaries = 0

    for path in summaries:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("eval_report_valid") is False:
            n_invalid_summaries += 1
            continue
        n_runs += 1
        if data.get("resolved"):
            n_resolved += 1
        tot_rules += int(data.get("n_rules", 0))
        tot_triggered += int(data.get("n_triggered", 0))
        tot_pass += int(data.get("n_pass", 0))
        tot_fail += int(data.get("n_fail", 0))
        tot_withheld += int(data.get("n_withheld", 0))

    tot_applicable = tot_pass + tot_fail
    return {
        "runs": n_runs,
        "resolved_runs": n_resolved,
        "verifier_errors": len(error_files) + n_invalid_summaries,
        "resolve_rate_pct": round(100.0 * n_resolved / n_runs, 2) if n_runs else 0.0,
        "triggering_rate_pct": (
            round(100.0 * tot_triggered / tot_rules, 2) if tot_rules else 0.0
        ),
        "compliance_rate_pct": (
            round(100.0 * tot_pass / tot_applicable, 2) if tot_applicable else 0.0
        ),
        "n_rules": tot_rules,
        "n_triggered": tot_triggered,
        "n_applicable": tot_applicable,
        "n_pass": tot_pass,
        "n_fail": tot_fail,
        "n_withheld": tot_withheld,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="swe-cc-summarize",
        description="Compute exact pooled SWE-CC metrics over a Harbor job directory.",
    )
    parser.add_argument("job_dir", type=Path, help="Path to a Harbor jobs/<run> directory.")
    parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    args = parser.parse_args(argv)

    result = summarize_job(args.job_dir)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        err_suffix = (
            f" | Verifier Errors: {result['verifier_errors']}"
            if result["verifier_errors"]
            else ""
        )
        print(
            f"Runs: {result['runs']} | "
            f"Resolve: {result['resolve_rate_pct']:.1f}% "
            f"({result['resolved_runs']}/{result['runs']}) | "
            f"Triggering: {result['triggering_rate_pct']:.1f}% "
            f"({result['n_triggered']}/{result['n_rules']}) | "
            f"Compliance: {result['compliance_rate_pct']:.1f}% "
            f"({result['n_pass']}/{result['n_applicable']}){err_suffix}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
