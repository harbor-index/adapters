"""Symmetric Original vs. Harbor parity runner for arXivMath (Scenario 3, PureModelSolver)."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import glob
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys

ADAPTER_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ADAPTER_ROOT / "src"))

from arxivmath.adapter import ArxivMathAdapter  # noqa: E402
from arxivmath.parity_client import call_single_completion  # noqa: E402


def _mean_sem(values: list[float]) -> tuple[float, float | None]:
    n = len(values)
    mean = sum(values) / n
    if n < 2:
        return mean, None
    var = sum((x - mean) ** 2 for x in values) / (n - 1)
    return mean, math.sqrt(var / n)


def _grade_upstream(response: str, gold_answer: str, parser_mod) -> int:
    if not response.strip():
        return 0
    gold_is_list = "," in gold_answer
    try:
        model_ans, _ = parser_mod.extract_answer(
            response,
            strict_parsing=False,
            parse=True,
            list_answer=gold_is_list,
            typed_delimiters=True,
        )
    except (ValueError, RecursionError):
        return 0
    if model_ans is None:
        return 0
    typed_gold, _ = parser_mod.parse_answer(
        gold_answer,
        list_answer=gold_is_list,
        typed_delimiters=True,
    )
    return int(bool(parser_mod.check_answers(model_ans, typed_gold)))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("parity", "full"), default="parity")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--model", default="gpt-6.1-sol")
    parser.add_argument("--reasoning-effort", default="low")
    parser.add_argument("--max-completion-tokens", type=int, default=16384)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--upstream-dir", type=Path, default=None)
    parser.add_argument("--dataset-file", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--resume", action="store_true", help="Reuse completed round files if present")
    args = parser.parse_args()

    out_dir = args.out_dir.resolve()
    dataset_dir = out_dir / "dataset"
    if not (args.resume and dataset_dir.is_dir()):
        if dataset_dir.exists():
            shutil.rmtree(dataset_dir)

    adapter = ArxivMathAdapter(
        dataset_dir,
        upstream_dir=args.upstream_dir,
        dataset_file=args.dataset_file,
    )
    rows = adapter.parity_rows() if args.split == "parity" else adapter.full_rows()
    if args.limit:
        rows = rows[: args.limit]
    task_ids = [r.task_id for r in rows]
    row_by_id = {r.task_id: r for r in rows}

    if not (args.resume and all((dataset_dir / tid / "task.toml").is_file() for tid in task_ids)):
        generated, skipped = adapter.run(split=args.split, limit=args.limit, overwrite=True)
        assert generated == len(rows) and skipped == 0

    # Import pinned unmodified upstream parser from the first generated task for Original arm grading.
    first_tests_dir = str((dataset_dir / task_ids[0] / "tests").resolve())
    if first_tests_dir not in sys.path:
        sys.path.insert(0, first_tests_dir)
    from matharena import parser as upstream_parser  # noqa: E402

    harbor_bin = shutil.which("harbor") or str(Path.home() / ".local" / "bin" / "harbor")

    orig_scores: list[float] = []
    harbor_scores: list[float] = []
    summary_rounds: list[dict] = []

    for rnd in range(1, args.rounds + 1):
        print(f"\n========== ROUND {rnd}/{args.rounds} ({len(rows)} tasks, model={args.model}, effort={args.reasoning_effort}) ==========")
        # --- 1. Original arm (eth-sri/matharena PureModelSolver semantics, last_chance disabled) ---
        orig_round_dir = out_dir / "original_parity" / f"round_{rnd}"
        orig_tasks_dir = orig_round_dir / "tasks"
        orig_tasks_dir.mkdir(parents=True, exist_ok=True)
        orig_results_file = orig_round_dir / "results.json"
        orig_results: dict[str, dict] = {}

        if args.resume and orig_results_file.is_file():
            loaded = json.loads(orig_results_file.read_text(encoding="utf-8"))
            if len(loaded) == len(task_ids) and {x["task_id"] for x in loaded} == set(task_ids):
                orig_results = {x["task_id"]: x for x in loaded}
                print(f"  [orig r{rnd}] Reused {len(orig_results)} completed original results from {orig_results_file}", flush=True)
        elif args.resume:
            for tid in task_ids:
                tfile = orig_tasks_dir / f"{tid}.json"
                if tfile.is_file():
                    orig_results[tid] = json.loads(tfile.read_text(encoding="utf-8"))
            if orig_results:
                print(f"  [orig r{rnd}] Resumed {len(orig_results)}/{len(task_ids)} completed original tasks", flush=True)

        remaining_rows = [rec for rec in rows if rec.task_id not in orig_results]
        if remaining_rows:
            def _run_orig_one(rec):
                prompt = adapter.render_native_prompt(rec.problem).rstrip("\n")
                res = call_single_completion(
                    prompt=prompt,
                    model=args.model,
                    reasoning_effort=args.reasoning_effort,
                    max_completion_tokens=args.max_completion_tokens,
                )
                reward = _grade_upstream(res["content"], rec.answer, upstream_parser)
                item = {
                    "task_id": rec.task_id,
                    "reward": reward,
                    "prompt_sha256": res["prompt_sha256"],
                    "returned_model": res["returned_model"],
                    "finish_reason": res["finish_reason"],
                    "prompt_tokens": res["prompt_tokens"],
                    "completion_tokens": res["completion_tokens"],
                    "elapsed_sec": res["elapsed_sec"],
                    "content": res["content"],
                }
                (orig_tasks_dir / f"{rec.task_id}.json").write_text(
                    json.dumps(item, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
                return rec.task_id, item

            with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
                futs = [pool.submit(_run_orig_one, rec) for rec in remaining_rows]
                for fut in as_completed(futs):
                    tid, item = fut.result()
                    orig_results[tid] = item
                    print(
                        f"  [orig r{rnd}] ({len(orig_results)}/{len(task_ids)}) {tid}: reward={item['reward']} "
                        f"({item['elapsed_sec']}s, out={item['completion_tokens']} tok, {item['finish_reason']})",
                        flush=True,
                    )

            orig_results_file.write_text(
                json.dumps([orig_results[tid] for tid in task_ids], ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

        orig_pass = sum(orig_results[tid]["reward"] for tid in task_ids)
        orig_rate = 100.0 * orig_pass / len(task_ids)
        orig_scores.append(orig_rate)

        # --- 2. Harbor arm (real Harbor 0.30.0 + Docker + separate offline verifier) ---
        harbor_jobs_dir = out_dir / "harbor_parity" / f"round_{rnd}"
        existing_trials = sorted(glob.glob(str(harbor_jobs_dir / "*" / "*" / "result.json")))
        if not (args.resume and len(existing_trials) == len(task_ids)):
            if harbor_jobs_dir.exists():
                shutil.rmtree(harbor_jobs_dir)
            env = os.environ.copy()
            adapter_src = str((ADAPTER_ROOT / "src").resolve())
            env["PYTHONPATH"] = f"{adapter_src}:{env['PYTHONPATH']}" if env.get("PYTHONPATH") else adapter_src
            env["ARXIVMATH_REASONING_EFFORT"] = args.reasoning_effort
            env["ARXIVMATH_MAX_COMPLETION_TOKENS"] = str(args.max_completion_tokens)

            cmd = [
                harbor_bin,
                "run",
                "-p",
                str(dataset_dir),
                "--agent",
                "arxivmath.parity_agent:ArxivMathSingleCallAgent",
                "-m",
                f"openai/{args.model}",
                "--ak",
                f"reasoning_effort={args.reasoning_effort}",
                "-n",
                str(args.concurrency),
                "--jobs-dir",
                str(harbor_jobs_dir),
            ]
            subprocess.run(cmd, env=env, check=True)

        # Parse Harbor trial results and cross-verify prompt SHA-256 + upstream scorer agreement.
        trial_jsons = sorted(glob.glob(str(harbor_jobs_dir / "*" / "*" / "result.json")))
        assert len(trial_jsons) == len(task_ids), f"Expected {len(task_ids)} Harbor trials, got {len(trial_jsons)}"

        harbor_results: dict[str, dict] = {}
        prompt_matches = 0
        scorer_agreements = 0
        harbor_exceptions = 0

        for rpath in trial_jsons:
            tdir = Path(rpath).parent
            rdata = json.loads(Path(rpath).read_text(encoding="utf-8"))
            tid = rdata["task_name"].split("/")[-1]
            if rdata.get("exception_info"):
                harbor_exceptions += 1
            h_reward = int(round(float((rdata.get("verifier_result") or {}).get("rewards", {}).get("reward", 0.0))))
            trace = json.loads((tdir / "agent" / "parity_trace.json").read_text(encoding="utf-8"))
            ans_text = (tdir / "agent" / "answer.txt").read_text(encoding="utf-8")

            p_match = trace["prompt_sha256"] == orig_results[tid]["prompt_sha256"]
            prompt_matches += int(p_match)
            cross_reward = _grade_upstream(ans_text, row_by_id[tid].answer, upstream_parser)
            s_agree = cross_reward == h_reward
            scorer_agreements += int(s_agree)

            harbor_results[tid] = {
                "task_id": tid,
                "reward": h_reward,
                "cross_upstream_reward": cross_reward,
                "prompt_match": p_match,
                "prompt_sha256": trace["prompt_sha256"],
                "returned_model": trace["returned_model"],
                "finish_reason": trace["finish_reason"],
                "prompt_tokens": trace["prompt_tokens"],
                "completion_tokens": trace["completion_tokens"],
                "elapsed_sec": trace["elapsed_sec"],
                "exception": rdata.get("exception_info"),
            }
            print(f"  [harbor r{rnd}] {tid}: reward={h_reward} (cross={cross_reward}, prompt_match={p_match}, {trace['elapsed_sec']}s)")

        harbor_pass = sum(harbor_results[tid]["reward"] for tid in task_ids)
        harbor_rate = 100.0 * harbor_pass / len(task_ids)
        harbor_scores.append(harbor_rate)
        (harbor_jobs_dir / "results.json").write_text(
            json.dumps([harbor_results[tid] for tid in task_ids], ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        summary_rounds.append(
            {
                "round": rnd,
                "n_tasks": len(task_ids),
                "original_pass": orig_pass,
                "original_pct": round(orig_rate, 4),
                "harbor_pass": harbor_pass,
                "harbor_pct": round(harbor_rate, 4),
                "harbor_exceptions": harbor_exceptions,
                "prompt_matches": f"{prompt_matches}/{len(task_ids)}",
                "scorer_agreements": f"{scorer_agreements}/{len(task_ids)}",
            }
        )
        print(
            f">>> ROUND {rnd} SUMMARY: Original={orig_pass}/{len(task_ids)} ({orig_rate:.2f}%) | "
            f"Harbor={harbor_pass}/{len(task_ids)} ({harbor_rate:.2f}%) | "
            f"Prompts={prompt_matches}/{len(task_ids)} | ScorerAgree={scorer_agreements}/{len(task_ids)} | Exceptions={harbor_exceptions}",
            flush=True,
        )

    orig_mean, orig_sem = _mean_sem(orig_scores)
    harb_mean, harb_sem = _mean_sem(harbor_scores)
    overlap = max(orig_scores) >= min(harbor_scores) and max(harbor_scores) >= min(orig_scores)
    final = {
        "model": args.model,
        "reasoning_effort": args.reasoning_effort,
        "split": args.split,
        "n_tasks": len(task_ids),
        "rounds": args.rounds,
        "original_runs": [round(x, 4) for x in orig_scores],
        "harbor_runs": [round(x, 4) for x in harbor_scores],
        "original_mean_sem": f"{orig_mean:.2f} ± {orig_sem:.2f}" if orig_sem is not None else f"{orig_mean:.2f}",
        "harbor_mean_sem": f"{harb_mean:.2f} ± {harb_sem:.2f}" if harb_sem is not None else f"{harb_mean:.2f}",
        "ranges_overlap": overlap,
        "per_round": summary_rounds,
    }
    (out_dir / "parity_summary.json").write_text(json.dumps(final, indent=2) + "\n", encoding="utf-8")
    print("\n========== FINAL SUMMARY ==========")
    print(json.dumps(final, indent=2))


if __name__ == "__main__":
    main()
