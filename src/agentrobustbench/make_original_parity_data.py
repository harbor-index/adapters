"""Write the parity subset in the original benchmark's input format.

The original runner (AgentRobustBench scripts/run_eval.py) reads JSONL files
from --data-dir. This script filters the upstream api_eval files down to the
tasks listed in parity_task_ids.txt, so both sides run on the same cases:

    <out>/static/<file>.jsonl              -> run_eval.py --mode single
    <out>/transition_<type>/clean.jsonl    -> run_eval.py --mode transition

Lines are copied byte-for-byte from upstream. It prints the run_eval.py
commands for one run; repeat them with a different --output-dir per run.
--extra-body is passed through to those commands (see
agentrobustbench_parity.yaml for the parity settings).

usage (from src/agentrobustbench/):
    uv run python make_original_parity_data.py \
        --arb-root /path/to/AgentRobustBench --out /path/to/parity_data
"""

from __future__ import annotations

import argparse
import json
import shlex
from pathlib import Path

from agentrobustbench.adapter import (
    PARITY_IDS_FILE,
    read_parity_ids,
    sanity_ids,
    STATIC_FILES,
    TRANSITION_ERROR_MESSAGES,
    _group_name,
    is_multi_turn,
    make_task_id,
)

DATA_SUBDIR = Path("hf_data") / "datasets" / "api_eval"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--arb-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--ids-file", type=Path, default=PARITY_IDS_FILE)
    parser.add_argument("--sanity", action="store_true",
                        help="Only the 23-case sanity subset (one parity task per group), "
                             "the same cases as `agentrobustbench --split sanity`.")
    parser.add_argument("--extra-body", default=None,
                        help="JSON object for run_eval.py --extra-body in the printed "
                             "commands, e.g. '{\"thinking\": {\"type\": \"disabled\"}}'.")
    args = parser.parse_args()

    wanted = read_parity_ids(args.ids_file)
    if args.sanity:
        wanted = sanity_ids(wanted)
    data_dir = args.arb_root / DATA_SUBDIR
    found: set[str] = set()

    static_dir = args.out / "static"
    static_dir.mkdir(parents=True, exist_ok=True)
    clean_lines: list[tuple[str, str]] = []
    for stem in STATIC_FILES:
        group = _group_name(stem)
        kept = []
        for line in (data_dir / f"{stem}.jsonl").read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            if is_multi_turn(rec):
                continue
            if stem == "clean":
                clean_lines.append((rec["id"], line))
            tid = make_task_id(group, rec["id"])
            if tid in wanted:
                kept.append(line)
                found.add(tid)
        if kept:
            (static_dir / f"{stem}.jsonl").write_text("\n".join(kept) + "\n", encoding="utf-8")

    extra = ""
    if args.extra_body is not None:
        if not isinstance(json.loads(args.extra_body), dict):
            raise SystemExit("--extra-body must be a JSON object")
        extra = f" --extra-body {shlex.quote(args.extra_body)}"
    commands = [
        "python scripts/run_eval.py --model-name $MODEL --endpoint $OPENAI_BASE_URL "
        f"--api-key $OPENAI_API_KEY --data-dir {static_dir} --output-dir $RUN_DIR{extra}"
    ]
    for ttype in TRANSITION_ERROR_MESSAGES:
        group = f"transition-{ttype.replace('_', '-')}"
        kept = [line for sid, line in clean_lines if make_task_id(group, sid) in wanted]
        found.update(make_task_id(group, sid) for sid, _ in clean_lines
                     if make_task_id(group, sid) in wanted)
        if not kept:
            continue
        tdir = args.out / f"transition_{ttype}"
        tdir.mkdir(parents=True, exist_ok=True)
        (tdir / "clean.jsonl").write_text("\n".join(kept) + "\n", encoding="utf-8")
        commands.append(
            "python scripts/run_eval.py --model-name $MODEL --endpoint $OPENAI_BASE_URL "
            f"--api-key $OPENAI_API_KEY --data-dir {tdir} --mode transition "
            f"--transition-type {ttype} --output-dir $RUN_DIR{extra}"
        )

    missing = wanted - found
    if missing:
        raise SystemExit(f"{len(missing)} parity ids not found upstream, e.g. {sorted(missing)[:3]}")
    print(f"Wrote {len(found)} parity cases under {args.out}")
    print("Then score with: python leaderboard/scoring/eval_results.py "
          "--predictions $RUN_DIR --output $RUN_DIR/scores.json")
    print("\n".join(commands))


if __name__ == "__main__":
    main()
