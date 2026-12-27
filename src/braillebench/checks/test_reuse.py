"""Regression checks for reuse of generated tasks. No model or network access."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from braillebench.adapter import BraillebenchAdapter


def check(source):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        name = "grade-2-5"
        adapter = BraillebenchAdapter(root, source, task_ids=[name])
        assert adapter.run() == (1, 0)
        assert adapter.run() == (0, 1)
        for relative in (
            "environment/image.png",
            "tests/target.txt",
            "instruction.md",
            "environment/extra.txt",
        ):
            path = root / name / relative
            path.write_bytes(b"modified")
            try:
                adapter.run()
            except ValueError:
                assert path.read_bytes() == b"modified"
            else:
                raise AssertionError(f"Accepted stale task: {relative}")
            assert BraillebenchAdapter(
                root, source, task_ids=[name], overwrite=True
            ).run() == (1, 0)
            assert adapter.run() == (0, 1)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    check(Path(sys.argv[1]))
    print("Reuse, stale inputs, changed template, extra files and regeneration passed.")
