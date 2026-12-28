"""Generate fixed upstream Easy controls, outside the Hard200 dataset."""

import argparse
import json
import subprocess
from pathlib import Path

from railbound.adapter import CONFIG, REV, generate, upstream_modules


def select(levels, group="control"):
    def key(path):
        level = json.loads(path.read_bytes())
        board = level["board"]
        return (
            level["tracks"] + level["semaphores"],
            len(board) * len(board[0]),
            path.stem,
        )

    ranked = sorted(levels.glob("*.json"), key=key)
    if group == "spread":
        selected = [ranked[len(ranked) * q // 10] for q in (1, 3, 5, 7, 9)]
        expected = ["e-cf0053", "e-dc0039", "e-lg0180", "e-se0185", "e-se0196"]
    else:
        selected = ranked[:5]
        expected = ["e-bf0013", "e-sm0001", "e-sm0006", "e-sm0009", "e-sm0014"]
    ids = sorted(p.stem.lower() for p in selected)
    if len(ranked) != 598 or ids != expected:
        raise ValueError(f"Unexpected positive controls: {ids}")
    return ids


def build(src, out, group="control"):
    out.mkdir(parents=True, exist_ok=False)
    with upstream_modules(src):
        for slug in select(src / "levels/extended/easy", group):
            generate(
                src,
                out / slug,
                slug,
                CONFIG.replace("{slug}", slug),
                False,
                split="extended/easy",
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "group", choices=("control", "spread"), nargs="?", default="control"
    )
    group = parser.parse_args().group
    src = Path("upstream").resolve()
    if (
        subprocess.check_output(
            ["git", "-C", str(src), "rev-parse", "HEAD"], text=True
        ).strip()
        != REV
    ):
        raise ValueError(f"Expected upstream {REV}")
    build(src, Path("tasks") / group, group)
