"""Compare generated inputs against Full locally, without loading labels or a model."""

import argparse
import hashlib
import json
import tomllib
from pathlib import Path

from .adapter import slug
from .all_at_once import build_prompt
from .source import source_prompts


def check_inputs(parquet: Path, tasks: Path, split: str = "parity", tokenizer=None):
    """Return reproducible input sizes and hashes. Never print trajectory contents."""
    pending = {p.parent.name for p in tasks.glob("*/task.toml")}
    rows = []
    for qid, original in source_prompts(parquet, split):
        name = slug(qid)
        if name not in pending:
            raise ValueError(f"Missing task for {qid}")
        pending.remove(name)
        task = tasks / name
        config = tomllib.loads((task / "task.toml").read_text(encoding="utf-8"))
        if (
            config["metadata"]["question_id"] != qid
            or config["task"]["name"] != f"longrca-bench/{name}"
        ):
            raise ValueError(f"Task identity mismatch for {qid}")
        prompt = build_prompt(
            (task / "instruction.md").read_text(encoding="utf-8"),
            (task / "environment/history.jsonl").read_text(encoding="utf-8"),
        )
        if prompt != original:
            raise ValueError(f"Prompt mismatch for {qid}")
        data = prompt.encode()
        row = {
            "question_ID": qid,
            "utf8_bytes": len(data),
            "prompt_sha256": hashlib.sha256(data).hexdigest(),
        }
        if tokenizer is not None:
            row["content_tokens"] = len(
                tokenizer.encode(prompt, add_special_tokens=False).ids
            )
        rows.append(row)
    if pending:
        raise ValueError(f"Found {len(pending)} extra tasks outside {split}")
    return {"split": split, "n": len(rows), "inputs": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parquet", type=Path, required=True)
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--split", choices=["sanity", "parity"], default="parity")
    parser.add_argument(
        "--tokenizer-json",
        type=Path,
        help="Optional local Hugging Face tokenizer.json for content counts, excluding chat formatting and output tokens. Requires tokenizers.",
    )
    args = parser.parse_args()
    tokenizer = None
    if args.tokenizer_json:
        from tokenizers import Tokenizer

        tokenizer = Tokenizer.from_file(str(args.tokenizer_json))
        tokenizer.no_truncation()
        tokenizer.no_padding()
    report = check_inputs(args.parquet, args.tasks, args.split, tokenizer)
    if tokenizer is not None:
        report["tokenizer_sha256"] = hashlib.sha256(
            args.tokenizer_json.read_bytes()
        ).hexdigest()
    print(json.dumps(report))


if __name__ == "__main__":
    main()
