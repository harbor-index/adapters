"""Original-side parity runner for Pyrite.

Upstream ships data only, so the "original side" is this script sending the
adapter's fixed prompt (pyrite.adapter.render_prompt, verbatim) to a
single-call model through an OpenAI-compatible endpoint. The Harbor side
must use the identical prompt, model, temperature, and max tokens.

Pre-registered rules (see parity_cohort.json + README):
- Cohort: 150 tasks, stratified set x AF3 x pair_kind, seed 20261226.
- 3 runs per side; metric = mean per-structure accuracy (upstream
  convention) and raw accuracy; report mean +/- sample SEM; sides match
  iff run-score ranges overlap.
- Failed API calls are retried up to --max-retries with backoff and, if
  still failing, recorded in the attempt ledger and excluded from that
  run's denominator. A failed call is NEVER scored as a wrong answer.
- Unparseable replies (no standalone A/B) are scored wrong and ledgered
  as parse failures, distinct from API failures.

Key comes from the environment only (OPENAI_API_KEY). Endpoint defaults to
https://app.ppapi.ai/v1 (2077AI). Model ID is a parameter: confirm the
exact DeepSeek 4.1 Flash identifier with the Harbor team before running.

Dry-run without keys:  python parity/run_original.py --mock --runs 3
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import statistics
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from pyrite.adapter import load_cohort_ids, load_rows, render_prompt  # noqa: E402

SYSTEM_PROMPT = "You are a careful scientific reasoning assistant."


def parse_answer(text: str) -> str | None:
    m = re.findall(r"(?<![A-Za-z])([AB])(?![A-Za-z])", text.strip().upper())
    return m[-1] if m else None


def call_model(prompt: str, model: str, base_url: str, api_key: str,
               temperature: float, max_tokens: int, timeout: float) -> str:
    body = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }).encode()
    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=body,
        headers={"Authorization": f"Bearer {api_key}",
                 "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read())
    return data["choices"][0]["message"]["content"]


def mock_reply(task_id: str, run: int, attempt: int) -> str:
    """Deterministic stub: ~10% first-attempt failures, hash-based answers."""
    h = int(hashlib.sha256(f"{task_id}:{run}".encode()).hexdigest(), 16)
    if attempt == 0 and h % 10 == 0:
        raise RuntimeError("mock transient API failure")
    return "A" if h % 100 < 68 else "B"


def score_run(records: list[dict]) -> dict:
    scored = [r for r in records if r["status"] in ("ok", "parse_failure")]
    if not scored:
        return {"raw_accuracy": None, "mean_per_structure_accuracy": None,
                "n_scored": 0, "n_excluded_api_failure": len(records)}
    raw = statistics.mean(1.0 if r["correct"] else 0.0 for r in scored)
    by_structure: dict[str, list[float]] = {}
    for r in scored:
        by_structure.setdefault(r["structure_id"], []).append(
            1.0 if r["correct"] else 0.0)
    mps = statistics.mean(statistics.mean(v) for v in by_structure.values())
    return {"raw_accuracy": raw, "mean_per_structure_accuracy": mps,
            "n_scored": len(scored),
            "n_excluded_api_failure": len(records) - len(scored)}


def mean_sem(values: list[float]) -> tuple[float, float]:
    mean = statistics.mean(values)
    if len(values) < 2:
        return mean, float("nan")
    sem = math.sqrt(sum((v - mean) ** 2 for v in values)
                    / (len(values) * (len(values) - 1)))
    return mean, sem


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", default="deepseek-4.1-flash",
                    help="Exact model ID; confirm with the Harbor team")
    ap.add_argument("--base-url", default="https://app.ppapi.ai/v1")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--temperature", type=float, default=0.0)
    ap.add_argument("--max-tokens", type=int, default=1024)
    ap.add_argument("--timeout", type=float, default=120.0)
    ap.add_argument("--max-retries", type=int, default=3)
    ap.add_argument("--data-dir", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=Path("parity_original_results.json"))
    ap.add_argument("--ledger", type=Path, default=Path("parity_attempt_ledger.jsonl"))
    ap.add_argument("--mock", action="store_true", help="Dry-run with a local stub")
    args = ap.parse_args()

    api_key = os.environ.get("OPENAI_API_KEY", "")
    if not args.mock and not api_key:
        raise SystemExit("OPENAI_API_KEY is not set (team-provisioned parity key)")

    cohort = set(load_cohort_ids())
    rows = [r for r in load_rows(args.data_dir) if r["_task_id"] in cohort]
    rows.sort(key=lambda r: r["_task_id"])
    assert len(rows) == len(cohort), (len(rows), len(cohort))

    ledger = args.ledger.open("w")
    run_summaries = []
    for run in range(1, args.runs + 1):
        records = []
        for row in rows:
            prompt = render_prompt(row)
            status, answer, attempts = "api_failure", None, 0
            for attempt in range(args.max_retries + 1):
                attempts = attempt + 1
                try:
                    text = (mock_reply(row["_task_id"], run, attempt)
                            if args.mock else
                            call_model(prompt, args.model, args.base_url,
                                       api_key, args.temperature,
                                       args.max_tokens, args.timeout))
                except Exception as exc:  # transient API failure: retry, never score
                    ledger.write(json.dumps({
                        "run": run, "task_id": row["_task_id"],
                        "attempt": attempts, "status": "api_error",
                        "error": str(exc)[:200]}) + "\n")
                    if attempt < args.max_retries:
                        time.sleep(min(2 ** attempt, 30) if not args.mock else 0)
                    continue
                answer = parse_answer(text)
                status = "ok" if answer else "parse_failure"
                break
            record = {"run": run, "task_id": row["_task_id"],
                      "structure_id": row["structure_id"], "status": status,
                      "answer": answer, "attempts": attempts,
                      "correct": bool(answer and answer == row["correct"])}
            records.append(record)
            ledger.write(json.dumps(record) + "\n")
        summary = score_run(records)
        summary["run"] = run
        run_summaries.append(summary)
        print(f"run {run}: {summary}")
    ledger.close()

    result = {"model": args.model, "base_url": args.base_url,
              "temperature": args.temperature, "max_tokens": args.max_tokens,
              "mock": args.mock, "runs": run_summaries}
    for metric in ("raw_accuracy", "mean_per_structure_accuracy"):
        values = [s[metric] for s in run_summaries if s[metric] is not None]
        if values:
            mean, sem = mean_sem(values)
            result[metric] = {"runs": values, "mean": mean, "sample_sem": sem,
                              "formatted": f"{mean:.4f} ± {sem:.4f}"}
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
