#!/usr/bin/env python3
"""
Generate the stratified parity subset for DataSpace.

Strata are (has video, question language) over the 60 public-reference tasks.
Each stratum gets a proportional share of the sample (largest-remainder
rounding, so the total is exact), drawn with a fixed seed.

Usage:
    uv run python generate_parity_sample.py --benchmark-root /path/to/DataSpace-Benchmark
"""

import argparse
import random
from collections import defaultdict
from pathlib import Path

from dataspace.adapter import DEFAULT_CACHE_DIR, DataSpaceAdapter

RANDOM_SEED = 42
TARGET_SAMPLE_SIZE = 20
OUTPUT_PATH = (
    Path(__file__).resolve().parent / "src" / "dataspace" / "parity_task_ids.txt"
)


def allocate(sizes: dict[tuple[str, str], int], sample_size: int) -> dict:
    total = sum(sizes.values())
    quotas = {k: sample_size * n / total for k, n in sizes.items()}
    counts = {k: int(q) for k, q in quotas.items()}
    remaining = sample_size - sum(counts.values())
    for key in sorted(quotas, key=lambda k: (counts[k] - quotas[k], k))[:remaining]:
        counts[key] += 1
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--benchmark-root", type=Path, default=None)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR)
    parser.add_argument("--sample-size", type=int, default=TARGET_SAMPLE_SIZE)
    parser.add_argument("--seed", type=int, default=RANDOM_SEED)
    parser.add_argument("--output", type=Path, default=OUTPUT_PATH)
    args = parser.parse_args()

    adapter = DataSpaceAdapter(
        Path("."), benchmark_root=args.benchmark_root, cache_dir=args.cache_dir
    )
    tasks = adapter._load_tasks(adapter._resolve_benchmark_root())

    strata: dict[tuple[str, str], list[str]] = defaultdict(list)
    for task in tasks:
        video = "video" if "video" in task.modalities else "no-video"
        strata[(video, task.question_language)].append(task.task_id)

    rng = random.Random(args.seed)
    counts = allocate({k: len(v) for k, v in strata.items()}, args.sample_size)
    sampled: list[str] = []
    for key in sorted(strata):
        sampled.extend(rng.sample(sorted(strata[key]), counts[key]))
    sampled.sort(key=lambda t: int(t.removeprefix("task_")))

    lines = [
        "# DataSpace parity subset",
        f"# {len(sampled)} of {len(tasks)} public-reference tasks",
        "# Strata: (has video, question language); proportional allocation with",
        f"# largest-remainder rounding; random seed {args.seed}.",
        "# Regenerate: uv run python generate_parity_sample.py --benchmark-root <path>",
        "#",
    ]
    for key in sorted(strata):
        lines.append(f"#   {key[0]:<8} {key[1]}: {counts[key]:2d}/{len(strata[key]):2d}")
    lines.append("#")
    lines.extend(sampled)
    args.output.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
