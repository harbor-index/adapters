"""Choose the fixed parity subset: questions drawn from each category in proportion.

Each category gets the floor of size * n / 1000 questions, and the categories
with the largest remainders get one more (ties go to the earlier name). Within
a category, the questions are drawn with random.Random(seed), taking the
categories in name order. Both sides of the parity runs use the same file.

    python parity/make_subset.py <generated tasks dir> --out src/mmsi_bench/parity_subset.txt
"""

import argparse
import random
import tomllib
from collections import defaultdict
from pathlib import Path


def quotas(counts: dict[str, int], size: int) -> dict[str, int]:
    total = sum(counts.values())
    quota = {c: size * n // total for c, n in counts.items()}
    left = size - sum(quota.values())
    for c in sorted(counts, key=lambda c: (-(size * counts[c] % total), c))[:left]:
        quota[c] += 1
    return quota


def select_subset(categories: dict[int, str], size: int = 100, seed: int = 0) -> list[int]:
    by_category = defaultdict(list)
    for index, category in categories.items():
        by_category[category].append(index)
    quota = quotas({c: len(v) for c, v in by_category.items()}, size)
    rng = random.Random(seed)
    chosen = []
    for category in sorted(by_category):
        chosen += rng.sample(sorted(by_category[category]), quota[category])
    return sorted(chosen)


def read_categories(dataset_dir: Path) -> dict[int, str]:
    """metadata.source_index -> metadata.category, from each generated task.toml."""
    categories = {}
    for toml_path in sorted(Path(dataset_dir).glob("*/task.toml")):
        metadata = tomllib.loads(toml_path.read_text(encoding="utf-8"))["metadata"]
        categories[int(metadata["source_index"])] = metadata["category"]
    return categories


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dataset_dir", type=Path, help="the 1,000 generated tasks")
    parser.add_argument("--size", type=int, default=100)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    categories = read_categories(args.dataset_dir)
    if len(categories) != 1000:
        raise SystemExit(f"Expected 1,000 tasks in {args.dataset_dir}, found {len(categories)}")
    chosen = select_subset(categories, args.size, args.seed)
    args.out.write_text("".join(f"{i}\n" for i in chosen), encoding="utf-8")
    print(f"Wrote {len(chosen)} question indices to {args.out}")


if __name__ == "__main__":
    main()
