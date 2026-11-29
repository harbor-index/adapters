"""Validate ID coverage, original prompts/inputs, and private-asset separation."""
import argparse
import hashlib
import json
from pathlib import Path
import tomllib
import pyarrow.parquet as pq
from wtm_bench.adapter import task_slug, source_sha256


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--tasks-dir", type=Path, required=True)
    p.add_argument("--upstream-dir", type=Path, required=True)
    p.add_argument("--bench-parquet", type=Path, required=True)
    args = p.parse_args()
    rows = pq.read_table(args.bench_parquet).to_pylist()
    expected = {task_slug(r["extra_info"]["task"]) for r in rows}
    actual = {x.name for x in args.tasks_dir.iterdir() if x.is_dir()}
    assert actual == expected and len(actual) == 150
    # Some degenerate target workbooks may equal an input; check only private-only hashes.
    target_hashes = {sha(args.upstream_dir / r["extra_info"]["gt_filepath"]) for r in rows}
    input_hashes = {sha(args.upstream_dir / r["extra_info"]["file_path"]) for r in rows}
    private_only = target_hashes - input_hashes
    names = set()
    for row in rows:
        info = row["extra_info"]
        task = args.tasks_dir / task_slug(info["task"])
        config = tomllib.loads((task / "task.toml").read_text(encoding="utf8"))
        assert config["verifier"]["environment_mode"] == "separate"
        assert config["task"]["name"] not in names
        names.add(config["task"]["name"])
        env = task / "environment"
        assert sha(env / "input.xlsx") == sha(args.upstream_dir / info["file_path"])
        assert sha(task / "tests/initial.xlsx") == sha(args.upstream_dir / info["initial_filepath"])
        assert sha(task / "tests/target.xlsx") == sha(args.upstream_dir / info["gt_filepath"])
        assert json.loads((env / "prompt.json").read_text(encoding="utf8")) == row["prompt"]
        original = "\n\n".join(m["content"] for m in row["prompt"])
        assert (task / "instruction.md").read_text(encoding="utf8").startswith(original)
        assert sha(task / "tests/scorer_v2.py") == source_sha256(args.upstream_dir / "grader/scorer_v2.py")
        assert sha(env / "executor.py") == source_sha256(args.upstream_dir / "python_tool_server/executor.py")
        for folder in [env, task / "solution"]:
            for file in folder.rglob("*"):
                if not file.is_file():
                    continue
                assert sha(file) not in private_only, file
                assert not any(x in file.name.lower() for x in ["target.xlsx", "scorer_v2", "rollout"]), file
        oracle = json.loads((task / "solution/operations.json").read_text(encoding="utf8"))
        for code in oracle["codes"]:
            compile(code, f"oracle:{info['task']}", "exec")
            assert not any(x in code for x in ["ExpectedWorkbook", "/tests/", "reward.txt", "base64.b64decode"]), info["task"]
    print("PASS: 150 exact IDs, unique names, unchanged prompts and inputs, pinned grader/executor, private assets separated")


if __name__ == "__main__":
    main()
