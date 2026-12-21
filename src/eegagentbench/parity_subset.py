"""Write the parity split in upstream format, for runs of the original benchmark.

    uv run python parity_subset.py --out parity-upstream [--source-dir <checkout>]

The ids are the ones `eegagentbench --split parity` turns into Harbor tasks. The
lines are the upstream ones with the two prompt changes of the adapter (a neutral
record id, and no dataset name in T6), so both sides send the same prompt.
files.txt lists the recordings these scenarios need. The README has the commands
that use these files.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from eegagentbench.adapter import TASKS, check_commit, fetch_upstream, hide_source, parity_ids, read_jsonl  # noqa: E402

DEFAULT_CACHE_DIR = Path.home() / ".cache" / "harbor-eegagentbench"

parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
parser.add_argument("--out", type=Path, required=True)
parser.add_argument("--source-dir", type=Path, default=None)
args = parser.parse_args()
if args.source_dir:
    check_commit(args.source_dir)
source = args.source_dir or fetch_upstream(DEFAULT_CACHE_DIR)

recordings = []
for task in TASKS:
    keys = read_jsonl(source / "benchmark" / "answer_keys" / f"{task}.jsonl")
    ids = parity_ids(task, {sid: json.loads(line)["gold"] for sid, line in keys.items()})
    for part in ("scenarios", "runtime", "answer_keys"):
        lines = read_jsonl(source / "benchmark" / part / f"{task}.jsonl")
        target = args.out / part / f"{task}.jsonl"
        target.parent.mkdir(parents=True, exist_ok=True)
        change = (lambda line: line) if part == "answer_keys" else (lambda line: hide_source(task, line))
        target.write_text("".join(change(lines[sid]) + "\n" for sid in ids), encoding="utf-8", newline="\n")
        if part == "runtime":
            recordings += [r["data_path"] for sid in ids for r in json.loads(lines[sid])["records"]]
    print(f"{task}: {len(ids)} scenarios")
(args.out / "files.txt").write_text("\n".join(recordings) + "\n", encoding="utf-8", newline="\n")
(args.out / "tools.yaml").write_text((source / "configs" / "tools.yaml").read_text(encoding="utf-8"),
                                     encoding="utf-8", newline="\n")
