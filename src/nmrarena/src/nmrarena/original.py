"""Run the original NMRArena LLM sweep for one model and score it with the original matching.

This is the original side of parity. It executes the pinned llm_track.ipynb code (prompt, model
call, parsing, logging) against any OpenAI-compatible endpoint and writes one JSON line per
molecule, then computes Top-1 and Top-10 with the hit_rank function of data_analysis.ipynb.

    uv run --extra parity python -m nmrarena.original --model <model-id> --runs-path run1.jsonl
"""

import argparse
import concurrent.futures
import json
import os
from pathlib import Path

from openai import OpenAI

from nmrarena import upstream
from nmrarena.adapter import Molecule

MODEL_KEY = "parity"
# As in the notebook's sweep cell: these rows are rerun, "ok" and "format_fail" count as done.
RETRY_STATUSES = {"api_error", "empty"}


def rows(runs_path: Path) -> list[dict]:
    """Logged rows in file order; like the notebook's load_done, a line that does not parse is skipped."""
    if not runs_path.exists():
        return []
    parsed = []
    for line in runs_path.read_text(encoding="utf-8").splitlines():
        try:
            parsed.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return parsed


def logged(runs_path: Path) -> set[tuple[str, str]]:
    """(model key, compound id) pairs already logged, so the sweep resumes like the notebook's."""
    return {(row["model_key"], row["compound_id"]) for row in rows(runs_path) if row["status"] not in RETRY_STATUSES}


def score(original: upstream.Upstream, runs_path: Path, task_ids: list[str] | None = None) -> dict:
    """Top-1 and Top-10 over the selected molecules.

    A molecule whose last call failed (api_error, empty) or that has no row yet is not a miss: it is
    listed under `unfinished`, and the sweep should be resumed until that list is empty. The Harbor
    side treats the same calls as failed trials.
    """
    matching = upstream.module("nmrarena_matching", original.matching_source)
    molecules = [Molecule(cls, int(float(key)), record) for cls, key, record in original.records()]
    selected = {m.record["compound_id"]: m for m in molecules if task_ids is None or m.task_id in task_ids}
    last = {row["compound_id"]: row for row in rows(runs_path) if row["compound_id"] in selected}
    per_task, unfinished = {}, []
    for compound_id, molecule in selected.items():
        row = last.get(compound_id)
        if row is None or row["status"] in RETRY_STATUSES:
            unfinished.append(molecule.task_id)
            continue
        # The notebook logs the raw reply; the parsed candidates are recomputed as the notebook parses them.
        candidates = original.llm_track.parse_candidates(row["response_text"])["candidates"]
        rank = matching.hit_rank(molecule.record["smiles"], candidates)
        per_task[molecule.task_id] = {
            "status": row["status"],
            "hit_rank": rank,
            "top1": int(rank == 1),
            "top10": int(rank is not None and rank <= 10),
        }
    scored = len(per_task)
    # A partial run gets no percentage, so it cannot be mistaken for a complete one.
    complete = scored > 0 and not unfinished
    return {
        "selected": len(selected),
        "scored": scored,
        "unfinished": sorted(unfinished),
        "top1": 100.0 * sum(task["top1"] for task in per_task.values()) / scored if complete else None,
        "top10": 100.0 * sum(task["top10"] for task in per_task.values()) / scored if complete else None,
        "per_task": per_task,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", required=True, help="Model id sent to the endpoint.")
    parser.add_argument("--runs-path", type=Path, required=True, help="JSONL log; existing rows are skipped.")
    parser.add_argument("--score-path", type=Path, default=None, help="Where to write the score JSON.")
    parser.add_argument("--base-url", default=os.environ.get("OPENAI_BASE_URL"))
    parser.add_argument("--api-key-env", default="OPENAI_API_KEY")
    parser.add_argument("--task-ids", nargs="+", default=None, help="Run only these tasks.")
    parser.add_argument("--max-workers", type=int, default=10, help="Concurrent calls, as in the notebook.")
    parser.add_argument("--upstream-dir", type=Path, default=None)
    args = parser.parse_args()

    original = upstream.load(args.upstream_dir)
    client = OpenAI(base_url=args.base_url, api_key=os.environ[args.api_key_env])
    args.runs_path.parent.mkdir(parents=True, exist_ok=True)
    caller = original.caller(client, args.runs_path)
    caller.MODELS = {MODEL_KEY: args.model}

    done = logged(args.runs_path)
    pending = [
        (cls, record)
        for cls, key, record in original.records()
        if (MODEL_KEY, record["compound_id"]) not in done
        and (args.task_ids is None or Molecule(cls, int(float(key)), record).task_id in args.task_ids)
    ]
    print(f"{len(pending)} calls to run")
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.max_workers) as executor:
        for row in executor.map(lambda item: caller.run_and_log(item[1], MODEL_KEY, primary_class=item[0]), pending):
            print(f"{str(row['compound_id'])[:8]} {row['status']} {row['latency_s']:.0f}s", flush=True)

    result = score(original, args.runs_path, args.task_ids)
    score_path = args.score_path or args.runs_path.with_suffix(".score.json")
    score_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    if result["unfinished"]:
        print(f"{len(result['unfinished'])} calls unfinished; run the same command again to resume them.")
    if result["top1"] is not None:
        print(f"Top-1 {result['top1']:.2f}%  Top-10 {result['top10']:.2f}%  over {result['scored']}/{result['selected']} molecules")


if __name__ == "__main__":
    main()
