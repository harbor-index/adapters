"""Compare the generated grader against recorded CLI scores, without model calls."""

import json
import sys
from hashlib import sha256
from pathlib import Path

from check_generated import OlymMathAdapter


def main():
    upstream, tasks, receipts = map(Path, sys.argv[1:4])
    adapter = OlymMathAdapter(tasks, upstream)
    scope = adapter.parity_rows() if sys.argv[4] == "parity" else adapter.full_rows()
    expected = {
        (arm, r, row.task_id): row.answer
        for arm in ("original", "harbor")
        for r in range(1, int(sys.argv[5]) + 1)
        for row in scope
    }
    sys.path.insert(0, str(tasks / scope[0].task_id / "tests"))
    from grade import grade

    seen = set()
    for path in receipts.rglob("*.json"):
        if path.name not in ("original.json", "harbor.json"):
            continue
        for uid, entry in json.loads(path.read_text(encoding="utf-8")).items():
            key = (entry["arm"], entry["round"], uid)
            assert key in expected and key not in seen, key
            seen.add(key)
            prompt = (tasks / uid / "instruction.md").read_bytes()
            assert sha256(prompt).hexdigest() == entry["prompt_sha256"], key
            assert grade(entry["response"], expected[key]) == entry["score"], key
    assert seen == expected.keys(), expected.keys() - seen
    print(f"Matched all {len(seen)} prompt hashes and scores.")


if __name__ == "__main__":
    main()
