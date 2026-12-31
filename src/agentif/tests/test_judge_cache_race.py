"""Reproduce the upstream judge-cache race (no paid calls, upstream code unmodified).

Cause (upstream code4eval/cache.py, Cache.save_cache): every worker process rewrites one shared
pickle file. The write is wrapped in a FileLock, but the read that precedes it
(`load_cache(allow_retry=False)`) is not, and the write truncates the file ("wb") before
dumping. A worker that reads while another is mid-write gets a truncated pickle and raises
("pickle data was truncated" / "Ran out of input"). In 1.evaluation_api.py that exception is
raised inside llm_checker -> caught -> the constraint is recorded as judge_null and excluded,
even though the judge answered.

Workaround without touching upstream code: run the upstream evaluator with one worker. Harbor
is not affected: each task's verifier is its own process with its own cache file.
"""

from __future__ import annotations

import json
import multiprocessing as mp
import re
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import TESTS_DIR, UPSTREAM_CODE, frozen_response
from mock_openai import MockOpenAI


def _hammer(cache_file: str, worker: int, rounds: int, queue) -> None:
    sys.path.insert(0, str(UPSTREAM_CODE))
    from cache import Cache  # upstream class, unmodified

    errors: dict[str, int] = {}
    cache = Cache(cache_file)
    for i in range(rounds):
        cache.save_prompt(f"prompt-{worker}-{i}", "x" * 20000)
        try:
            cache.save_cache()
        except Exception as exc:  # noqa: BLE001 - llm_checker swallows any exception here too
            key = type(exc).__name__ + ": " + str(exc)[:40]
            errors[key] = errors.get(key, 0) + 1
    queue.put(errors)


def hammer(tmp_path: Path, workers: int, rounds: int = 60) -> dict[str, int]:
    ctx = mp.get_context("fork")
    queue = ctx.Queue()
    cache_file = str(tmp_path / f"judge-{workers}.pkl")
    procs = [ctx.Process(target=_hammer, args=(cache_file, w, rounds, queue)) for w in range(workers)]
    for p in procs:
        p.start()
    totals: dict[str, int] = {}
    for _ in procs:
        for key, n in queue.get(timeout=300).items():
            totals[key] = totals.get(key, 0) + n
    for p in procs:
        p.join()
    return totals


def test_shared_cache_breaks_under_concurrent_workers(tmp_path):
    eight = hammer(tmp_path, workers=8)
    one = hammer(tmp_path, workers=1)
    assert sum(eight.values()) > 0, "expected truncated-pickle errors with 8 concurrent writers"
    assert all(re.search(r"truncated|Ran out of input|EOF", k) for k in eight), eight
    assert one == {}
    _record("cache_class_repro", {"8_workers_errors": eight, "1_worker_errors": one})


@pytest.mark.slow
def test_upstream_evaluator_drops_constraints_with_8_workers_not_1(records, eval_json, tmp_path):
    """Full benchmark, frozen replies, mocked YES/NO judge: count judge_null per worker setting."""
    preds = [dict(r, output={"content": frozen_response(i, r)}) for i, r in enumerate(records)]
    results = {}
    with MockOpenAI("yesno") as judge:
        for workers in (8, 1):
            work = tmp_path / f"w{workers}"
            (work / "pred").mkdir(parents=True)
            pred_file = work / "pred" / "eval.json"
            pred_file.write_text(json.dumps(preds, ensure_ascii=False), encoding="utf-8")
            subprocess.run(
                [
                    sys.executable,
                    str(TESTS_DIR / "run_upstream_cli.py"),
                    str(UPSTREAM_CODE / "1.evaluation_api.py"),
                    "--input_file",
                    str(pred_file),
                    "--output_dir",
                    str(work / "scores"),
                    "--reference_file",
                    str(eval_json),
                    "--llm_backbone",
                    "gpt-5.6-luna",
                    "--llm_url",
                    judge.base_url,
                    "--api_key",
                    "mock",
                    "--cache",
                    str(work / "judge.pkl"),
                    "--temperature",
                    "1.0",
                    "--max_tokens",
                    "8192",
                    "--reasoning_effort",
                    "medium",
                    "--num_workers",
                    str(workers),
                    "--log_dir",
                    str(work / "logs"),
                ],
                check=True,
                cwd=work,
                capture_output=True,
                text=True,
            )
            accuracy = json.loads((work / "scores" / "eval" / "accuracy.json").read_text())
            log = "".join(p.read_text() for p in (work / "logs").glob("*.log"))
            results[workers] = {
                "judge_null": accuracy["failure_stats"]["judge_null"]["no_response"],
                "cache_errors_in_log": len(
                    re.findall(r"LLM checker error: (pickle data was truncated|Ran out of input)", log)
                ),
                "CSR": accuracy["CSR"],
                "ISR": accuracy["ISR"],
            }
    # Every judge_null with 8 workers is a swallowed cache error; with one worker there are none.
    assert results[8]["judge_null"] > 0
    assert results[8]["judge_null"] == results[8]["cache_errors_in_log"]
    assert results[1]["judge_null"] == 0 and results[1]["cache_errors_in_log"] == 0
    _record("upstream_cli_8_vs_1_workers", {str(k): v for k, v in results.items()})


def _record(key: str, value) -> None:
    out = Path(__file__).resolve().parent / "evidence" / "judge_cache_race.json"
    out.parent.mkdir(exist_ok=True)
    data = json.loads(out.read_text()) if out.exists() else {}
    data[key] = value
    out.write_text(json.dumps(data, indent=2) + "\n")
