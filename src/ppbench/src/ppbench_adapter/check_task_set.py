"""Check a local Harbor dataset against a JSON list of PPBench task names."""

import argparse
import json
import tomllib
from pathlib import Path

PREFIX = "approximatelabs/ppbench__"


def task_directories(dataset: Path) -> dict[Path, str]:
    tasks = {}
    for directory in dataset.iterdir():
        config = directory / "task.toml"
        if not config.is_file():
            continue
        with config.open("rb") as file:
            name = tomllib.load(file).get("task", {}).get("name")
        if not isinstance(name, str) or not name:
            raise ValueError(f"Missing task name in {config}")
        tasks[directory] = name
    return tasks


def check_task_set(dataset: Path, names: list[str]) -> None:
    if not isinstance(names, list) or not all(
        isinstance(name, str) and name.startswith(PREFIX) for name in names
    ):
        raise ValueError("Expected a JSON array of PPBench task names")
    expected = {(name.rsplit("/", 1)[-1], name) for name in names}
    if len(expected) != len(names):
        raise ValueError("Duplicate task names in selection")
    actual = {(path.name, name) for path, name in task_directories(dataset).items()}
    if actual != expected:
        raise ValueError(
            f"Task set mismatch: missing {sorted(expected - actual)}, "
            f"unexpected {sorted(actual - expected)}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    try:
        names = json.loads(args.manifest.read_text(encoding="utf-8"))
        check_task_set(args.dataset, names)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Verified {len(names)} tasks against {args.manifest}")


if __name__ == "__main__":
    main()
