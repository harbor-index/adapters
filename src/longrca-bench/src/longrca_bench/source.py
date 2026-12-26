"""Run one All-at-once round directly from the pinned Full Parquet file."""

import argparse
import asyncio
import hashlib
import json
from collections import Counter
from pathlib import Path

import pyarrow.parquet as pq

from .adapter import SHA256, TEMPLATE, parity_ids
from .all_at_once import build_prompt, predict


def source_ids(parquet: Path, split: str = "parity") -> set[str]:
    """Verify Full and select the requested IDs without reading labels."""
    with parquet.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != SHA256["full"]:
            raise ValueError("Expected the pinned Full Parquet file")
    ids = pq.read_table(parquet, columns=["question_ID"])["question_ID"].to_pylist()
    selected = parity_ids(ids, split)
    counts = Counter(qid.split("__")[0] for qid in selected)
    expected = 12 if split == "parity" else 1
    if (
        len(counts) != 5
        or set(counts.values()) != {expected}
        or len(set(ids)) != len(ids)
    ):
        raise ValueError(
            f"Expected {expected} distinct questions per source across five sources"
        )
    return selected


def source_prompts(parquet: Path, split: str = "parity"):
    """Read just the selected inputs, without annotations or generated tasks."""
    selected = source_ids(parquet, split)
    template = (TEMPLATE / "instruction.md").read_text(encoding="utf-8")
    for batch in pq.ParquetFile(parquet).iter_batches(
        batch_size=16, columns=["question_ID", "history"]
    ):
        for row in batch.to_pylist():
            qid = row["question_ID"]
            if qid in selected:
                history = "\n".join(
                    json.dumps(m, ensure_ascii=False) for m in row["history"]
                )
                yield qid, build_prompt(template.replace("@ID@", qid), history)


async def run_round(parquet: Path, model: str, output: Path, split: str = "parity"):
    with output.open("x", encoding="utf-8") as f:
        for qid, prompt in source_prompts(parquet, split):
            prediction, metadata = await predict(model, prompt)
            # Record the question independently of any ID returned by the model.
            record = {
                "question_ID": qid,
                "model": model,
                "split": split,
                "prediction": prediction,
                **metadata,
            }
            print(json.dumps(record), file=f, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parquet", type=Path, required=True)
    parser.add_argument("--split", choices=["sanity", "parity"], default="parity")
    parser.add_argument("--model", required=True)
    parser.add_argument("--output", type=Path, required=True)
    asyncio.run(run_round(**vars(parser.parse_args())))
