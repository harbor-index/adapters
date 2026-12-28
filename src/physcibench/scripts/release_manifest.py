"""Write or check the 155-task candidate manifest and Harbor trial locks."""

import argparse
import json
from pathlib import Path
import tomllib

from harbor.publisher.packager import Packager

from physcibench.adapter import SCOPE


def task_id(name: str) -> str:
    return name.rsplit("/", 1)[-1]


def read_lock(path: Path) -> dict[str, str]:
    lock = json.loads(path.read_text(encoding="utf-8"))
    result = {}
    for trial in lock["trials"]:
        task = trial["task"]
        name = task_id(task["name"])
        if name in result:
            raise ValueError(f"{path}: repeated task {name}")
        result[name] = task["digest"]
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--write", action="store_true", help="Create dataset.toml for a fresh candidate")
    parser.add_argument("--oracle-lock", action="append", type=Path, default=[])
    parser.add_argument("--parity-lock", action="append", type=Path, default=[])
    args = parser.parse_args()

    actual = {}
    for directory in sorted(args.dataset.glob("physci-*")):
        config = tomllib.loads((directory / "task.toml").read_text(encoding="utf-8"))
        if config["task"]["name"] != f"physcibench/{directory.name}":
            parser.error(f"Task directory/name mismatch: {directory}")
        digest, _ = Packager.compute_content_hash(directory)
        actual[directory.name] = f"sha256:{digest}"

    parity_ids = set(SCOPE["parity_task_ids"])
    if actual.keys() != set(SCOPE["release_task_ids"]) or not parity_ids <= actual.keys():
        parser.error("Candidate tasks do not match the frozen release scope.")

    manifest = args.dataset / "dataset.toml"
    if args.write:
        header = (
            '[dataset]\nname = "physcibench/physcibench"\n'
            'description = "PhySciBench release candidate with 155 tasks."\n'
            'keywords = []\n\n'
            '[[dataset.authors]]\nname = "Yigeng Jiang"\nemail = "yigengjiang@gmail.com"\n\n'
            '[[dataset.authors]]\nname = "Tengchao Yang"\n\n'
            '[[dataset.authors]]\nname = "Jiaxing Zhang"\nemail = "zjxing9972@gmail.com"\n'
        )
        with manifest.open("x", encoding="utf-8") as stream:
            stream.write(header)
            for name, digest in actual.items():
                stream.write(f'\n[[tasks]]\nname = "physcibench/{name}"\ndigest = "{digest}"\n')

    registered = tomllib.loads(manifest.read_text(encoding="utf-8"))
    tasks = registered["tasks"]
    expected = {task_id(task["name"]): task["digest"] for task in tasks}
    if "version" in registered["dataset"] or len(tasks) != len(expected) or expected != actual:
        parser.error("Manifest has a version key, duplicate entries, or tasks/digests that differ from disk.")
    print(f"{len(actual)}/{len(actual)} manifest digests match the candidate.")
    for scope, paths in ((actual.keys(), args.oracle_lock), (parity_ids, args.parity_lock)):
        for path in paths:
            if read_lock(path) != {name: actual[name] for name in scope}:
                parser.error(f"Task names or digests differ from the release manifest: {path}")
            print(f"{path}: {len(scope)}/{len(scope)} digests match the candidate.")


if __name__ == "__main__":
    main()
