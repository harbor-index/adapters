"""Score a complete source round offline using the packaged Harbor verifier."""

import argparse
import json
import runpy
from collections import Counter
from pathlib import Path

import pyarrow.parquet as pq

from .adapter import TEMPLATE
from .source import source_ids


def score_round(parquet: Path, records: Path, split: str = "parity") -> dict:
    selected = source_ids(parquet, split)
    # Read only step indices for the trajectory length, not message contents.
    table = pq.ParquetFile(parquet).read(
        columns=[
            "question_ID",
            "history.list.element.step",
            "mistake_agent",
            "mistake_step",
        ]
    )
    references = {
        row["question_ID"]: {
            "question_ID": row["question_ID"],
            "predicted_role": row["mistake_agent"],
            "predicted_step": row["mistake_step"],
            "length": len(row["history"]),
        }
        for row in table.to_pylist()
        if row["question_ID"] in selected
    }
    score = runpy.run_path(str(TEMPLATE / "tests/score.py"))["score"]
    totals = Counter()
    seen = set()
    with records.open(encoding="utf-8") as stream:
        for line_no, line in enumerate(stream, 1):
            record = json.loads(line)
            if not isinstance(record, dict) or "prediction" not in record:
                raise ValueError(
                    f"Line {line_no}: expected a source record with prediction"
                )
            if record.get("split", "parity") != split:
                raise ValueError(f"Line {line_no}: unexpected split")
            qid = record.get("question_ID")
            if not isinstance(qid, str) or qid not in selected:
                raise ValueError(f"Line {line_no}: unknown question_ID")
            if qid in seen:
                raise ValueError(f"Line {line_no}: duplicate question_ID {qid}")
            seen.add(qid)
            # The outer ID selects the reference. Never repair the model's answer.
            totals.update(score(record["prediction"], references[qid]))
    if seen != selected:
        raise ValueError(
            f"Incomplete round: received {len(seen)} of {len(selected)} records"
        )
    return {
        "n": len(selected),
        "metrics": {k: v / len(selected) for k, v in totals.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parquet", type=Path, required=True)
    parser.add_argument("--split", choices=["sanity", "parity"], default="parity")
    parser.add_argument("--records", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = score_round(args.parquet, args.records, args.split)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
