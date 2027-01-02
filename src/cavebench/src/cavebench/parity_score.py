"""Score CaveBench parity runs on both sides against the frozen parity ID list.

Original side: prediction files written by the parity fork's `run.py --paper-settings
--ids parity_ids.txt` (rows {"id", "response", ...}), scored with the upstream scorer
(tests/contracts.py, vendored verbatim) through the same grade() the Harbor verifier
uses. Upstream score.py cannot be used on a subset: it scores every question in the
dataset and counts the missing ones as wrong. The fork writes a row only for a scored
outcome (an answer, or "no_legal_answer" with an empty response); infrastructure
failures are left out, so such a file fails the coverage check until `--resume` fills it.

Harbor side: job directories. A trial counts only if it finished without an exception
and Harbor marked its reward valid; its reward is checked against a rescore of the
trial's collected /workspace/answer.json. Any other trial is not a measurement: the
script fails and lists it, and it must be rerun. It is never counted as a zero.

Both sides must cover exactly the frozen IDs, once each, or the script fails.
Reports exact match (the paper's metric) and event accuracy per run, mean +/- sample
SEM per side, the run-range overlap check, and exact match by k as a diagnostic.

    uv run cavebench-parity-score \\
        --original runs/original-1.jsonl runs/original-2.jsonl runs/original-3.jsonl \\
        --harbor jobs/cavebench-parity-1 jobs/cavebench-parity-2 jobs/cavebench-parity-3
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path

from . import adapter as _adapter
from .adapter import (
    CACHE_DIR,
    PARITY_IDS_FILE,
    TEMPLATE_DIR,
    read_id_list,
    read_jsonl,
    sha256_file,
    task_dir_name,
)

sys.path.insert(0, str(TEMPLATE_DIR / "tests"))
from grade import grade  # noqa: E402


class CoverageError(ValueError):
    pass


def load_expected(data_dir: Path) -> dict[str, dict]:
    """Upstream ID -> the verifier's expected.json content (with the Harbor name)."""
    for name in ("questions.jsonl", "labels.jsonl"):
        if sha256_file(data_dir / name) != _adapter.SOURCE_FILES[name]:
            raise ValueError(f"{data_dir / name} does not match the pinned SHA-256")
    labels = {r["id"]: r["operations"] for r in read_jsonl(data_dir / "labels.jsonl")}
    expected = {}
    for q in read_jsonl(data_dir / "questions.jsonl"):
        expected[q["id"]] = {
            "id": q["id"],
            "k": q["k"],
            "allowed_labels": q["allowed_labels"],
            "candidates": q["candidates"],
            "operations": labels[q["id"]],
            "harbor_name": task_dir_name(q),
        }
    return expected


def check_coverage(source: str, got: list[str], wanted: list[str]) -> None:
    dupes = sorted(i for i, n in Counter(got).items() if n > 1)
    missing = sorted(set(wanted) - set(got))
    extra = sorted(set(got) - set(wanted))
    if dupes or missing or extra:
        parts = []
        for label, ids in (("duplicated", dupes), ("missing", missing), ("not in the parity list", extra)):
            if ids:
                parts.append(f"{len(ids)} {label} (e.g. {', '.join(ids[:3])})")
        raise CoverageError(f"{source}: " + "; ".join(parts))


def score_original(path: Path, wanted: list[str], expected: dict[str, dict]) -> dict[str, dict]:
    rows = read_jsonl(path)
    check_coverage(str(path), [r["id"] for r in rows], wanted)
    results = {}
    for row in rows:
        if row.get("prompt_style") not in (None, "original"):
            raise ValueError(f"{path}: {row['id']} used prompt style {row['prompt_style']!r}; parity uses 'original'")
        if "error" in row and row.get("outcome") != "no_legal_answer":
            raise ValueError(
                f"{path}: {row['id']} records a failure that is not a scored outcome ({row['error']}); "
                "regenerate the file with the parity fork's run.py"
            )
        rewards, _ = grade(row.get("response") or "", expected[row["id"]])
        results[row["id"]] = rewards
    return results


def not_measured(result: dict) -> str | None:
    """Why a trial is not a measurement, or None if it is one."""
    exception = (result.get("exception_info") or {}).get("exception_type")
    if exception:
        return exception
    if not (result.get("verifier_result") or {}).get("rewards"):
        return "no verifier reward"
    if result.get("reward_valid") is not True:
        return "reward marked invalid"
    return None


def score_harbor(job: Path, wanted: list[str], expected: dict[str, dict]) -> dict[str, dict]:
    by_name = {e["harbor_name"]: i for i, e in expected.items()}
    trials = sorted(p.parent for p in job.glob("*/result.json"))
    ids, results, failed = [], {}, []
    for trial in trials:
        result = json.loads((trial / "result.json").read_text(encoding="utf-8"))
        name = result["task_name"].split("/", 1)[-1]
        if name not in by_name:
            raise CoverageError(f"{trial}: task {result['task_name']} is not a CaveBench task")
        qid = by_name[name]
        ids.append(qid)
        reason = not_measured(result)
        if reason:
            failed.append(f"{trial.name} ({reason})")
            continue
        rewards = result["verifier_result"]["rewards"]
        answer = trial / "artifacts" / "workspace" / "answer.json"
        text = answer.read_text(encoding="utf-8", errors="replace") if answer.is_file() else ""
        rescored, _ = grade(text, expected[qid])
        if any(not math.isclose(rescored[k], rewards[k]) for k in rescored):
            raise ValueError(f"{trial}: verifier reward {rewards} differs from rescoring the answer {rescored}")
        results[qid] = rewards
    check_coverage(str(job), ids, wanted)
    if failed:
        raise ValueError(
            f"{job}: {len(failed)} trial(s) are not measurements: {', '.join(failed[:5])}. "
            f"Rerun them (harbor jobs resume -p {job} -f <error type>); they are never counted as wrong."
        )
    return results


def summarize(results: dict[str, dict], expected: dict[str, dict]) -> dict:
    n = len(results)
    by_k: dict[int, list[float]] = {}
    for qid, r in results.items():
        by_k.setdefault(expected[qid]["k"], []).append(r["reward"])
    return {
        "n": n,
        "exact_match": 100 * sum(r["reward"] for r in results.values()) / n,
        "event_accuracy": 100 * sum(r["event_accuracy"] for r in results.values()) / n,
        "exact_match_by_k": {f"k{k}": 100 * sum(v) / len(v) for k, v in sorted(by_k.items())},
    }


def mean_sem(values: list[float]) -> tuple[float, float | None]:
    mean = sum(values) / len(values)
    if len(values) < 2:
        return mean, None
    var = sum((v - mean) ** 2 for v in values) / (len(values) - 1)
    return mean, math.sqrt(var / len(values))


def fmt(mean: float, sem: float | None) -> str:
    return f"{mean:.2f}% +/- {sem:.2f}%" if sem is not None else f"{mean:.2f}% (1 run)"


def _main() -> None:
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--ids", type=Path, default=PARITY_IDS_FILE, help="Frozen parity IDs (default: parity_ids.txt)")
    cli.add_argument("--original", type=Path, nargs="*", default=[], help="Original-side prediction files, one per run")
    cli.add_argument("--harbor", type=Path, nargs="*", default=[], help="Harbor job directories, one per run")
    cli.add_argument("--data", type=Path, default=CACHE_DIR, help="Pinned questions.jsonl and labels.jsonl")
    cli.add_argument("--json", type=Path, help="Also write the full report as JSON")
    args = cli.parse_args()
    if not args.original and not args.harbor:
        cli.error("give --original and/or --harbor runs")

    wanted = read_id_list(args.ids)
    if len(wanted) != len(set(wanted)):
        cli.error(f"{args.ids} lists an ID more than once")
    expected = load_expected(args.data)
    unknown = [i for i in wanted if i not in expected]
    if unknown:
        cli.error(f"{args.ids} lists unknown IDs: {', '.join(unknown[:3])}")

    report: dict = {"ids_file": str(args.ids), "n_ids": len(wanted), "sides": {}}
    for side, paths, scorer in (
        ("original", args.original, lambda p: score_original(p, wanted, expected)),
        ("harbor", args.harbor, lambda p: score_harbor(p, wanted, expected)),
    ):
        if not paths:
            continue
        runs = [{"source": str(p), **summarize(scorer(p), expected)} for p in paths]
        em = [r["exact_match"] for r in runs]
        ea = [r["event_accuracy"] for r in runs]
        ks = sorted(runs[0]["exact_match_by_k"])
        report["sides"][side] = {
            "runs": runs,
            "exact_match": mean_sem(em),
            "event_accuracy": mean_sem(ea),
            "exact_match_range": [min(em), max(em)],
            "exact_match_by_k_mean": {k: sum(r["exact_match_by_k"][k] for r in runs) / len(runs) for k in ks},
        }

    for side, s in report["sides"].items():
        print(f"\n{side}: {len(s['runs'])} run(s) on {len(wanted)} tasks")
        for r in s["runs"]:
            print(f"  {r['source']}: exact match {r['exact_match']:.2f}%, event accuracy {r['event_accuracy']:.2f}%")
        print(f"  exact match    {fmt(*s['exact_match'])}  (range {s['exact_match_range'][0]:.2f}-{s['exact_match_range'][1]:.2f}%)")
        print(f"  event accuracy {fmt(*s['event_accuracy'])}")
        print("  exact match by k (mean over runs; diagnostic): "
              + ", ".join(f"{k} {v:.1f}%" for k, v in s["exact_match_by_k_mean"].items()))
    if len(report["sides"]) == 2:
        (lo_o, hi_o), (lo_h, hi_h) = (report["sides"][s]["exact_match_range"] for s in ("original", "harbor"))
        overlap = max(lo_o, lo_h) <= min(hi_o, hi_h)
        report["ranges_overlap"] = overlap
        print(f"\nRun ranges overlap (spec matching criterion): {'yes' if overlap else 'NO'}")
    if args.json:
        args.json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    try:
        _main()
    except ValueError as error:
        sys.exit(f"error: {error}")


if __name__ == "__main__":
    main()
