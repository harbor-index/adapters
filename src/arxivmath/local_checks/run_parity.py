"""Symmetric Scenario-3 parity runner (Original MathArena PureModelSolver semantics vs Harbor)."""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ADAPTER_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ADAPTER_ROOT / "src"))

from arxivmath.adapter import ArxivMathAdapter
from arxivmath.parity_client import call_single_completion


def _mean_sem(values: list[float]) -> tuple[float, float | None]:
    mean = sum(values) / len(values)
    if len(values) < 2:
        return mean, None
    var = sum((x - mean) ** 2 for x in values) / (len(values) - 1)
    return mean, math.sqrt(var / len(values))


def _grade_upstream(response: str, gold_answer: str, parser_mod) -> int:
    """Grade using unmodified pinned matharena.parser with arxiv/all.yaml flags."""
    if not response.strip():
        return 0
    is_list = "," in gold_answer
    typed_gold, _ = parser_mod.parse_answer(
        gold_answer,
        list_answer=is_list,
        typed_delimiters=True,
    )
    try:
        model_ans, _ = parser_mod.extract_answer(
            response,
            strict_parsing=False,
            parse=True,
            list_answer=is_list,
            typed_delimiters=True,
        )
    except (ValueError, RecursionError):
        return 0
    if model_ans is None:
        return 0
    try:
        return int(bool(parser_mod.check_answers(model_ans, typed_gold)))
    except (ValueError, RecursionError):
        return 0


def _run_orig_one(
    rec,
    *,
    adapter: ArxivMathAdapter,
    model: str,
    reasoning_effort: str,
    max_completion_tokens: int,
    timeout_sec: float,
    upstream_parser,
    orig_tasks_dir: Path,
) -> tuple[str, dict]:
    prompt = adapter.render_native_prompt(rec.problem).rstrip("\n")
    res = call_single_completion(
        prompt=prompt,
        model=model,
        reasoning_effort=reasoning_effort,
        max_completion_tokens=max_completion_tokens,
        timeout_sec=timeout_sec,
    )
    reward = _grade_upstream(res["content"], rec.answer, upstream_parser)
    item = {
        "task_id": rec.task_id,
        "reward": reward,
        "prompt_sha256": res["prompt_sha256"],
        "requested_model": res["requested_model"],
        "returned_model": res["returned_model"],
        "reasoning_effort": res["reasoning_effort"],
        "max_completion_tokens": res["max_completion_tokens"],
        "timeout_sec": res["timeout_sec"],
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


def _validate_or_write_run_config(
    out_dir: Path, run_config: dict, *, resume: bool
) -> None:
    cfg_path = out_dir / "run_config.json"
    if resume and cfg_path.is_file():
        existing = json.loads(cfg_path.read_text(encoding="utf-8"))
        if existing != run_config:
            raise RuntimeError(
                f"Cannot --resume in {out_dir}: run configuration mismatch.\n"
                f"  existing: {existing}\n"
                f"  current:  {run_config}"
            )
    elif resume and any(out_dir.iterdir()):
        raise RuntimeError(
            f"Cannot --resume in {out_dir}: missing run_config.json to verify parameter compatibility."
        )
    else:
        cfg_path.write_text(
            json.dumps(run_config, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=["parity", "full"], default="parity")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--model", default="gpt-6.1-sol")
    parser.add_argument("--reasoning-effort", default="low")
    parser.add_argument("--max-completion-tokens", type=int, default=16384)
    parser.add_argument("--timeout-sec", type=float, default=180.0)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--upstream-dir", type=Path, default=None)
    parser.add_argument("--dataset-file", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Reuse verified completed round files if present",
    )
    args = parser.parse_args()

    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    dataset_dir = out_dir / "dataset"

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

    run_config = {
        "split": args.split,
        "limit": args.limit,
        "model": args.model,
        "reasoning_effort": args.reasoning_effort,
        "max_completion_tokens": args.max_completion_tokens,
        "timeout_sec": args.timeout_sec,
        "task_ids": task_ids,
    }
    _validate_or_write_run_config(out_dir, run_config, resume=args.resume)

    if not (args.resume and dataset_dir.is_dir()) and dataset_dir.exists():
        shutil.rmtree(dataset_dir)
    if not (
        args.resume
        and all((dataset_dir / tid / "task.toml").is_file() for tid in task_ids)
    ):
        generated, skipped = adapter.run(
            split=args.split, limit=args.limit, overwrite=True
        )
        assert generated == len(rows) and skipped == 0

    # Import pinned unmodified upstream parser without writing __pycache__ into the generated dataset.
    prev_bytecode = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        first_tests_dir = str((dataset_dir / task_ids[0] / "tests").resolve())
        if first_tests_dir not in sys.path:
            sys.path.insert(0, first_tests_dir)
        from matharena import parser as upstream_parser
    finally:
        sys.dont_write_bytecode = prev_bytecode

    harbor_bin = shutil.which("harbor") or str(
        Path.home() / ".local" / "bin" / "harbor"
    )

    orig_scores: list[float] = []
    harbor_scores: list[float] = []
    summary_rounds: list[dict] = []

    for rnd in range(1, args.rounds + 1):
        print(
            f"\n========== ROUND {rnd}/{args.rounds} ({len(rows)} tasks, "
            f"model={args.model}, effort={args.reasoning_effort}) ==========",
            flush=True,
        )
        # --- 1. Original arm (local re-implementation of PureModelSolver, last_chance disabled) ---
        orig_round_dir = out_dir / "original_parity" / f"round_{rnd}"
        orig_tasks_dir = orig_round_dir / "tasks"
        orig_tasks_dir.mkdir(parents=True, exist_ok=True)
        orig_results_file = orig_round_dir / "results.json"
        orig_results: dict[str, dict] = {}

        if args.resume and orig_results_file.is_file():
            loaded = json.loads(orig_results_file.read_text(encoding="utf-8"))
            if len(loaded) == len(task_ids) and {x["task_id"] for x in loaded} == set(
                task_ids
            ):
                orig_results = {x["task_id"]: x for x in loaded}
                print(
                    f"  [orig r{rnd}] Reused {len(orig_results)} completed original results from {orig_results_file}",
                    flush=True,
                )
        elif args.resume:
            for tid in task_ids:
                tfile = orig_tasks_dir / f"{tid}.json"
                if tfile.is_file():
                    orig_results[tid] = json.loads(tfile.read_text(encoding="utf-8"))
            if orig_results:
                print(
                    f"  [orig r{rnd}] Resumed {len(orig_results)}/{len(task_ids)} completed original tasks",
                    flush=True,
                )

        remaining_rows = [rec for rec in rows if rec.task_id not in orig_results]
        if remaining_rows:
            with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
                futs = [
                    pool.submit(
                        _run_orig_one,
                        rec,
                        adapter=adapter,
                        model=args.model,
                        reasoning_effort=args.reasoning_effort,
                        max_completion_tokens=args.max_completion_tokens,
                        timeout_sec=args.timeout_sec,
                        upstream_parser=upstream_parser,
                        orig_tasks_dir=orig_tasks_dir,
                    )
                    for rec in remaining_rows
                ]
                for fut in as_completed(futs):
                    tid, item = fut.result()
                    orig_results[tid] = item
                    print(
                        f"  [orig r{rnd}] ({len(orig_results)}/{len(task_ids)}) {tid}: reward={item['reward']} "
                        f"({item['elapsed_sec']}s, out={item['completion_tokens']} tok, {item['finish_reason']})",
                        flush=True,
                    )

            orig_results_file.write_text(
                json.dumps(
                    [orig_results[tid] for tid in task_ids],
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )

        orig_pass = sum(orig_results[tid]["reward"] for tid in task_ids)
        orig_rate = 100.0 * orig_pass / len(task_ids)
        orig_scores.append(orig_rate)

        # --- 2. Harbor arm (real Harbor 0.30.0 + Docker + separate offline verifier) ---
        harbor_jobs_dir = out_dir / "harbor_parity" / f"round_{rnd}"
        existing_trials = sorted(
            glob.glob(str(harbor_jobs_dir / "*" / "*" / "result.json"))
        )
        if not (args.resume and len(existing_trials) == len(task_ids)):
            if harbor_jobs_dir.exists():
                shutil.rmtree(harbor_jobs_dir)
            env = os.environ.copy()
            adapter_src = str((ADAPTER_ROOT / "src").resolve())
            env["PYTHONPATH"] = (
                f"{adapter_src}:{env['PYTHONPATH']}"
                if env.get("PYTHONPATH")
                else adapter_src
            )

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
                "--ak",
                f"max_completion_tokens={args.max_completion_tokens}",
                "--ak",
                f"timeout_sec={args.timeout_sec}",
                "-n",
                str(args.concurrency),
                "--jobs-dir",
                str(harbor_jobs_dir),
            ]
            subprocess.run(cmd, env=env, check=True)

        # Parse Harbor trial results and require clean verification with zero exceptions.
        trial_jsons = sorted(
            glob.glob(str(harbor_jobs_dir / "*" / "*" / "result.json"))
        )
        assert len(trial_jsons) == len(task_ids), (
            f"Expected {len(task_ids)} Harbor trials, got {len(trial_jsons)}"
        )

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
                raise RuntimeError(
                    f"Harbor round {rnd} trial {tid} failed with exception: {rdata['exception_info']}"
                )
            rewards = (rdata.get("verifier_result") or {}).get("rewards")
            if (
                not isinstance(rewards, dict)
                or "reward" not in rewards
                or rewards["reward"] is None
            ):
                raise RuntimeError(
                    f"Harbor round {rnd} trial {tid} is missing verifier reward in {rpath}"
                )
            h_reward = round(float(rewards["reward"]))
            trace = json.loads(
                (tdir / "agent" / "parity_trace.json").read_text(encoding="utf-8")
            )
            ans_text = (tdir / "agent" / "answer.txt").read_text(encoding="utf-8")

            p_match = trace["prompt_sha256"] == orig_results[tid]["prompt_sha256"]
            prompt_matches += int(p_match)
            cross_reward = _grade_upstream(
                ans_text, row_by_id[tid].answer, upstream_parser
            )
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
                "exception": None,
            }
            print(
                f"  [harbor r{rnd}] {tid}: reward={h_reward} "
                f"(cross={cross_reward}, prompt_match={p_match}, {trace['elapsed_sec']}s)",
                flush=True,
            )

        harbor_pass = sum(harbor_results[tid]["reward"] for tid in task_ids)
        harbor_rate = 100.0 * harbor_pass / len(task_ids)
        harbor_scores.append(harbor_rate)
        (harbor_jobs_dir / "results.json").write_text(
            json.dumps(
                [harbor_results[tid] for tid in task_ids], ensure_ascii=False, indent=2
            )
            + "\n",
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
    overlap = max(orig_scores) >= min(harbor_scores) and max(harbor_scores) >= min(
        orig_scores
    )
    final = {
        "model": args.model,
        "reasoning_effort": args.reasoning_effort,
        "max_completion_tokens": args.max_completion_tokens,
        "timeout_sec": args.timeout_sec,
        "split": args.split,
        "n_tasks": len(task_ids),
        "rounds": args.rounds,
        "original_runs": [round(x, 4) for x in orig_scores],
        "harbor_runs": [round(x, 4) for x in harbor_scores],
        "original_mean_sem": (
            f"{orig_mean:.2f} ± {orig_sem:.2f}"
            if orig_sem is not None
            else f"{orig_mean:.2f}"
        ),
        "harbor_mean_sem": (
            f"{harb_mean:.2f} ± {harb_sem:.2f}"
            if harb_sem is not None
            else f"{harb_mean:.2f}"
        ),
        "ranges_overlap": overlap,
        "per_round": summary_rounds,
    }
    (out_dir / "parity_summary.json").write_text(
        json.dumps(final, indent=2) + "\n", encoding="utf-8"
    )
    print("\n========== FINAL SUMMARY ==========", flush=True)
    print(json.dumps(final, indent=2), flush=True)


if __name__ == "__main__":
    main()
