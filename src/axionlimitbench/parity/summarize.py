import json
import math
import os
import statistics
import sys
from pathlib import Path

from settings import IDS, MODEL, VERSION, patched_driver


def original_score(directory, paper, entries):
    from scorer.evaluate import compute_all_metrics

    prediction = json.loads((directory / f"{paper}.json").read_bytes())
    meta = prediction["meta"]
    if (
        prediction.get("error")
        or prediction.get("status") == "error"
        or meta["cli_is_error"]
        or meta["timed_out"]
        or meta["leak_suspect"]
        or meta["models_billed"] != [MODEL]
    ):
        raise ValueError(f"Incomplete or unexpected original trial in {directory}")
    result = compute_all_metrics(entries, [prediction] * len(entries))
    (row,) = result["per_paper"]
    residual = (row.get("interp_metrics") or {}).get("median_residual_dex")
    return int(
        row.get("comparison_status") == "compared"
        and residual is not None
        and math.isfinite(residual)
        and residual <= math.log10(1.1)
    )


def harbor_score(directory):
    (result_file,) = directory.glob("*__*/result.json")
    result = json.loads(result_file.read_bytes())
    if (
        result["exception_info"]
        or not result["reward_valid"]
        or result["agent_info"]["version"] != VERSION
        or result["verifier_environment_mode"] != "separate"
    ):
        raise ValueError(f"Incomplete or unexpected Harbor trial in {directory}")
    return result["verifier_result"]["rewards"]["reward"]


def summarize(repo, output):
    patched_driver(repo)
    os.environ["AAL_EXCLUDE_PROJECTIONS"] = "1"
    sys.path.insert(0, str(repo))
    from scorer.ground_truth import load_ground_truth

    references = {}
    for entry in load_ground_truth():
        if not entry.is_projection:
            references.setdefault(entry.arxiv_id, []).append(entry)
    for side in ("original", "harbor"):
        rates = []
        for run in (1, 2, 3):
            wins = 0
            for key in IDS:
                paper = key.replace("-", ".")
                path = output / f"run{run}" / side / key
                if side == "original":
                    wins += original_score(path, paper, references[paper])
                else:
                    wins += harbor_score(path)
            rates.append(100 * wins / len(IDS))
            print(f"{side} run {run}: {wins:g}/{len(IDS)}")
        sem = statistics.stdev(rates) / math.sqrt(len(rates))
        print(f"{side}: {statistics.mean(rates):.2f} ± {sem:.2f}%")


if __name__ == "__main__":
    summarize(Path(os.environ["UPSTREAM"]).resolve(), Path(os.environ["PARITY_OUTPUT"]).resolve())
