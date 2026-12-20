"""Fit a weak residue-frequency baseline using training rows only; not an oracle."""

import csv
import json
import shutil
from collections import Counter
from pathlib import Path


def train(inputs: Path, output: Path) -> dict:
    validation = set((inputs / "valid_clusters.txt").read_text().split())
    counts = Counter({residue: 1 for residue in "ACDEFGHIKLMNPQRSTVWY"})
    rows_used = 0
    with (inputs / "list.csv").open(newline="") as source:
        for row in csv.DictReader(source):
            if row["CLUSTER"] in validation:
                continue
            counts.update(residue for residue in row["SEQUENCE"] if residue in counts)
            rows_used += 1
    if not rows_used:
        raise ValueError("No training rows")
    output.mkdir(parents=True, exist_ok=True)
    checkpoint = {
        "kind": "from-scratch-unigram-baseline",
        "counts": dict(counts),
        "training_rows": rows_used,
        "validated_oracle": False,
    }
    (output / "model.pt").write_text(json.dumps(checkpoint, indent=4))
    shutil.copyfile(
        Path(__file__).with_name("model_interface.py"), output / "model_interface.py"
    )
    return checkpoint


if __name__ == "__main__":
    train(Path("/workspace/benchmark_inputs"), Path("/workspace/outputs"))
