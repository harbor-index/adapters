"""CLI: generate Last Translation Benchmark tasks for Harbor."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

from .adapter import SPLITS, LastTranslationAdapter, check_task_ids

log = logging.getLogger("last_translation")
# <repo>/datasets/last-translation when run from a checkout of the adapters repository
DEFAULT_OUTPUT = Path(__file__).resolve().parents[4] / "datasets" / "last-translation"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT, help="Where to write the task folders")
    ap.add_argument("--split", choices=list(SPLITS), default="full",
                    help="full = 907 LTBv1-eval items (all but the 4 excluded ones); parity = the 69-item parity sample; sanity = 6 items")
    ap.add_argument("--data-path", type=Path, default=None,
                    help="Local copy of data/v1.json (default: download the pinned revision from Hugging Face)")
    ap.add_argument("--limit", type=int, default=None, help="Only the first N selected items")
    ap.add_argument("--task-ids", nargs="+", default=None, help="Only these tasks (ltbv1-<id> or <id>)")
    ap.add_argument("--overwrite", action="store_true", help="Regenerate task folders that already exist and remove excluded ones")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    paths = LastTranslationAdapter(args.output_dir, split=args.split, data_path=args.data_path, limit=args.limit,
                                   task_ids=args.task_ids, overwrite=args.overwrite).run()
    check_task_ids(paths)
    log.info("Generated %d task(s) under %s", len(paths), args.output_dir.resolve())


if __name__ == "__main__":
    main()
