"""Write the parity split in upstream format, for runs of the original benchmark.

    uv run python parity_subset.py --out parity-upstream [--source-dir <checkout>]
    eeg-bench run --scenario parity-upstream/scenarios/T2.jsonl --agent <agent.yaml> \
        --data-root <EEGAgentBenchmark data> --non-official

The files keep the upstream lines unchanged, so `eeg-bench run` finds the runtime
paths and answer keys next to the scenarios. The ids are the same 87 that
`eegagentbench --split parity` turns into Harbor tasks.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from eegagentbench.adapter import TASKS, check_commit, fetch_upstream, parity_ids, read_jsonl  # noqa: E402

DEFAULT_CACHE_DIR = Path.home() / ".cache" / "harbor-eegagentbench"

parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
parser.add_argument("--out", type=Path, required=True)
parser.add_argument("--source-dir", type=Path, default=None)
args = parser.parse_args()
if args.source_dir:
    check_commit(args.source_dir)
source = args.source_dir or fetch_upstream(DEFAULT_CACHE_DIR)

for task in TASKS:
    keys = read_jsonl(source / "benchmark" / "answer_keys" / f"{task}.jsonl")
    ids = parity_ids(task, {sid: json.loads(line)["gold"] for sid, line in keys.items()})
    for part in ("scenarios", "runtime", "answer_keys"):
        lines = read_jsonl(source / "benchmark" / part / f"{task}.jsonl")
        target = args.out / part / f"{task}.jsonl"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("".join(lines[sid] + "\n" for sid in ids), encoding="utf-8")
    print(f"{task}: {len(ids)} scenarios")
