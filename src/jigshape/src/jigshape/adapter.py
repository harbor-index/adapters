"""Generate one Harbor task per instance in JigShape's public validation split."""

import hashlib
import json
import re
import shutil
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from string import Template

from huggingface_hub import hf_hub_download

REPO = "ShawnLi02/JigShape-Train"
REVISION = "636aee0513ce75488f455555d1ad8f595c5c5044"
INDEX_SHA256 = "da5f493ced151aba6d056fe489f3eaf2d3627ae08027a85a582a99c853387d33"
GRIDS = (4, 8, 12, 16)
ROOT = Path(__file__).parent
PROMPTS = json.loads((ROOT / "prompts.json").read_text(encoding="utf-8"))
# Each pair holds the SHA-256 of layout.png and ground_truth.json, in that order.
CHECKSUMS = json.loads((ROOT / "checksums.json").read_text(encoding="ascii"))


def read_file(path: str, digest: str, source_dir: Path | None) -> bytes:
    local = (
        source_dir / path
        if source_dir is not None
        else Path(hf_hub_download(REPO, path, repo_type="dataset", revision=REVISION))
    )
    data = local.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Checksum mismatch: {path}")
    return data


def load_ids(source_dir: Path | None) -> list[str]:
    index = json.loads(read_file("split_index.json", INDEX_SHA256, source_dir))[
        "splits"
    ]
    ids = index["validation"]
    if (
        len(ids) != 250
        or len(set(ids)) != 250
        or set(ids).intersection(index["train"])
        or set(ids).intersection(index["test"])
        or not all(re.fullmatch(r"[A-Za-z0-9_-]+", uid) for uid in ids)
    ):
        raise ValueError("Invalid or overlapping JigShape split")
    return ids


def parity_ids(ids: list[str]) -> set[str]:
    # Retain the same 25 source images across all four resolutions. Proportional
    # allocation (largest remainder) gives 1 DIV2K, 2 DIV8K, and 22 Unsplash.
    groups = defaultdict(list)
    for uid in ids:
        groups[uid.split("_", 1)[0]].append(uid)
    if {k: len(v) for k, v in groups.items()} != {
        "DIV2K": 12,
        "DIV8K": 16,
        "Unsplash": 222,
    }:
        raise ValueError("Unexpected validation source composition")

    def rank(uid):
        return hashlib.sha256(f"jigshape:{uid}".encode()).digest()

    quotas = {"DIV2K": 1, "DIV8K": 2, "Unsplash": 22}
    return {
        uid
        for group, members in groups.items()
        for uid in sorted(members, key=rank)[: quotas[group]]
    }


def prompts(n: int) -> tuple[str, str]:
    user = (
        PROMPTS["user"]
        .replace("NxN", f"{n}x{n}")
        .replace("N^2-1", str(n * n - 1))
        .replace("N^2", str(n * n))
    )
    return PROMPTS["system"], user


def validate_reference(data: dict, uid: str, n: int) -> dict:
    if (
        data["instance_id"] != uid
        or data["grid_size"] != n
        or data["n_pieces"] != n * n
    ):
        raise ValueError(f"Source identity mismatch for {uid} at {n}x{n}")
    positions = data["id_to_position"]
    edges = data["edge_signatures"]
    ids = {str(i) for i in range(n * n)}
    if (
        positions.keys() != ids
        or edges.keys() != ids
        or not all(
            isinstance(p, list)
            and len(p) == 2
            and all(type(x) is int and 0 <= x < n for x in p)
            for p in positions.values()
        )
    ):
        raise ValueError(f"Invalid piece IDs or coordinates for {uid}")
    board = {tuple(v): k for k, v in positions.items()}
    if len(board) != n * n:
        raise ValueError(f"Repeated position for {uid}")
    for (r, c), piece in board.items():
        for side, other, opposite in (
            ("top", (r - 1, c), "bottom"),
            ("left", (r, c - 1), "right"),
            ("right", (r, c + 1), "left"),
            ("bottom", (r + 1, c), "top"),
        ):
            edge = edges[piece][side]
            if other in board:
                valid = {edge, edges[board[other]][opposite]} == {"tab", "blank"}
            else:
                valid = edge == "flat"
            if not valid:
                raise ValueError(f"Invalid {side} edge on piece {piece} in {uid}")
    return {"grid_size": n, "id_to_position": positions, "edge_signatures": edges}


def write_task(name: str, n: int, uid: str, dest: Path, source_dir: Path | None):
    source_id = f"grid_{n}x{n}/{uid}"
    directory = f"validation/{source_id}"
    layout_sha, gt_sha = CHECKSUMS[name]
    layout = read_file(f"{directory}/layout.png", layout_sha, source_dir)
    if not layout.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError(f"Invalid layout: {source_id}")
    raw = read_file(f"{directory}/ground_truth.json", gt_sha, source_dir)
    reference = validate_reference(json.loads(raw), uid, n)
    system, question = prompts(n)
    answer = json.dumps(
        reference["id_to_position"], sort_keys=True, separators=(",", ":")
    )
    values = {
        "name": name,
        "source_id": source_id,
        "grid": n,
        "revision": REVISION,
        "system": system,
        "question": question,
        "answer": answer,
    }
    shutil.copytree(
        ROOT / "task-template",
        dest,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    for filename in ("task.toml", "instruction.md", "solution/solve.sh"):
        path = dest / filename
        path.write_text(
            Template(path.read_text(encoding="utf-8")).substitute(values),
            encoding="utf-8",
            newline="\n",
        )
    env = dest / "environment"
    (env / "layout.png").write_bytes(layout)
    (env / "system.txt").write_bytes(system.encode())
    (env / "question.txt").write_bytes(question.encode())
    (dest / "tests/reference.json").write_text(
        json.dumps(reference, sort_keys=True) + "\n", encoding="ascii"
    )


class JigShapeAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        split: str = "full",
        source_dir: Path | None = None,
    ):
        self.output_dir = output_dir
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.split = split
        self.source_dir = source_dir

    def _selection(self):
        if self.split not in ("full", "validation", "parity") or (
            self.limit is not None and self.limit < 1
        ):
            raise ValueError("Expected full, validation or parity and a positive limit")
        ids = load_ids(self.source_dir)
        selected = parity_ids(ids) if self.split == "parity" else set(ids)
        targets = {
            f"g{n:02d}-{i:04d}": (n, uid)
            for n in GRIDS
            for i, uid in enumerate(ids, 1)
            if uid in selected
        }
        aliases = {f"grid_{n}x{n}/{uid}": name for name, (n, uid) in targets.items()}
        names = (
            [aliases.get(v, v) for v in self.task_ids]
            if self.task_ids
            else list(targets)
        )
        if len(set(names)) != len(names):
            raise ValueError("Duplicate task IDs")
        if unknown := set(names) - targets.keys():
            raise ValueError(f"Unknown IDs for {self.split}: {sorted(unknown)}")
        return {k: targets[k] for k in names[: self.limit]}

    def run(self) -> int:
        targets = self._selection()
        self.output_dir.mkdir(parents=True, exist_ok=True)
        for child in self.output_dir.iterdir():
            if child.name == "dataset.toml" or child.name.startswith("."):
                continue
            cfg = child / "task.toml"
            if (
                not self.overwrite
                or child.name not in targets
                or child.is_symlink()
                or not cfg.is_file()
                or cfg.is_symlink()
                or f'name = "jigshape/{child.name}"'
                not in cfg.read_text(encoding="utf-8")
            ):
                raise FileExistsError(
                    f"Refusing to replace {child}. Use --overwrite only for generated tasks."
                )
        with tempfile.TemporaryDirectory(dir=self.output_dir) as tmp:
            staging = Path(tmp)

            def generate(name):
                n, uid = targets[name]
                write_task(name, n, uid, staging / name, self.source_dir)

            # Bound network requests. Complete and validate all tasks before replacement.
            with ThreadPoolExecutor(max_workers=4) as pool:
                for _ in pool.map(generate, targets):
                    pass
            for name in targets:
                dest = self.output_dir / name
                if dest.exists():
                    shutil.rmtree(dest)
                (staging / name).rename(dest)
        return len(targets)
