"""Select public agent-visible chains for the independent GPU oracle."""

import csv
import hashlib
import json
from pathlib import Path


def select_rows(inputs: Path, limit: int = 8192, validation_limit: int = 256) -> dict:
    validation = set((inputs / "valid_clusters.txt").read_text().split())
    candidates = {}
    with (inputs / "list.csv").open(newline="") as source:
        for row in csv.DictReader(source):
            sequence, chain = row["SEQUENCE"], row["CHAINID"]
            if not 40 <= len(sequence) <= 512 or not set(sequence) <= set(
                "ACDEFGHIKLMNPQRSTVWY"
            ):
                continue
            path = inputs / "pdb" / chain[1:3] / f"{chain}.pt"
            if not path.is_file():
                continue
            key = hashlib.sha256(f"37:{chain}".encode()).digest()
            cluster = row["CLUSTER"]
            if cluster not in candidates or key < candidates[cluster][0]:
                candidates[cluster] = (key, row)
    order = sorted(
        candidates, key=lambda c: hashlib.sha256(f"37:{c}".encode()).digest()
    )
    valid = [candidates[c][1] for c in order if c in validation][:validation_limit]
    heldout_pdbs = {r["CHAINID"][:4] for r in valid}
    train = [
        candidates[c][1]
        for c in order
        if c not in validation and candidates[c][1]["CHAINID"][:4] not in heldout_pdbs
    ][:limit]
    return {"train": train, "valid": valid}


def main() -> None:
    import torch

    inputs = Path("/workspace/benchmark_inputs")
    output = Path("/workspace/reference-training-data")
    selected = select_rows(inputs)
    alphabet = "ACDEFGHIKLMNPQRSTVWY"
    dataset = {"train": [], "valid": []}
    for split, rows in selected.items():
        for row in rows:
            chain = row["CHAINID"]
            data = torch.load(
                inputs / "pdb" / chain[1:3] / f"{chain}.pt",
                map_location="cpu",
                weights_only=False,
            )
            xyz = data["xyz"][:, :4].float()
            mask = data["mask"][:, :4].bool().all(-1) & torch.isfinite(xyz).all(
                dim=(1, 2)
            )
            if (
                len(data["seq"]) != len(xyz)
                or not mask.any()
                or not 40 <= len(data["seq"]) <= 512
                or not set(data["seq"]) <= set(alphabet)
            ):
                continue
            dataset[split].append(
                {
                    "id": chain,
                    "cluster": row["CLUSTER"],
                    "xyz": torch.nan_to_num(xyz),
                    "mask": mask,
                    "sequence": torch.tensor([alphabet.index(r) for r in data["seq"]]),
                }
            )
    if not all(dataset.values()):
        raise ValueError(
            "The GPU oracle requires nonempty training and validation subsets"
        )
    assert not {r["cluster"] for r in dataset["train"]} & {
        r["cluster"] for r in dataset["valid"]
    }
    assert not {r["id"][:4] for r in dataset["train"]} & {
        r["id"][:4] for r in dataset["valid"]
    }
    output.mkdir()
    torch.save(dataset, output / "dataset.pt")
    with (output / "dataset.pt").open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    manifest = {
        "dataset_sha256": digest,
        "train_chains": len(dataset["train"]),
        "validation_chains": len(dataset["valid"]),
        "cluster_overlap": 0,
        "pdb_overlap": 0,
        "scope": "Agent-visible single-chain subset; independent GPU oracle",
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=4) + "\n")
    print(json.dumps(manifest, indent=4), flush=True)


if __name__ == "__main__":
    main()
