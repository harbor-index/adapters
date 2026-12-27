"""Exercise active-filter retries with a v0.2.1 checkout and no reference search or model calls."""
import argparse
import tempfile
from pathlib import Path
from unittest.mock import patch

from embodiedlab.adapter import EmbodiedLabAdapter


def check(source: Path, root: Path) -> None:
    adapter = EmbodiedLabAdapter(root / "tasks", source_dir=source, task_ids=["active-filter"],
                                 no_oracle=True, cache_dir=root / "cache")
    task = adapter.output_dir / "active-filter"
    reference = root / "filter_astar.json"
    reference.write_text('{"fixture": {"A_ref_db": 1}}')
    installed = task / "tests" / "el" / "reference_cache" / reference.name

    def interrupt():
        with patch.object(adapter, "_prewarm", side_effect=KeyboardInterrupt):
            try:
                adapter.run()
            except KeyboardInterrupt:
                return
            raise AssertionError("expected to reach reference computation")

    interrupt()
    assert not list(adapter.output_dir.iterdir())
    with patch.object(adapter, "_prewarm", return_value=reference):
        assert adapter.run() == [task]
        assert installed.read_bytes() == reference.read_bytes()
        assert adapter.run() == []  # complete tasks are still skipped
    print("ok interrupted generation and retry")

    adapter.overwrite = True
    interrupt()
    assert list(adapter.output_dir.iterdir()) == [task]
    assert installed.read_bytes() == reference.read_bytes()
    print("ok interrupted overwrite kept the old task")

    adapter.overwrite = False
    installed.unlink()
    for contents in (None, "{", "{}"):
        if contents is not None:
            installed.write_text(contents)
        try:
            adapter.run()
        except ValueError as exc:
            assert "--task-ids active-filter --overwrite" in str(exc), exc
        else:
            raise AssertionError("skipped an incomplete task")
    adapter.overwrite = True
    with patch.object(adapter, "_prewarm", return_value=reference):
        assert adapter.run() == [task]
    assert installed.read_bytes() == reference.read_bytes()
    print("ok targeted recovery of a previously incomplete task")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        check(args.source, Path(tmp))
