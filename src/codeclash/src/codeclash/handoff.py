"""Fingerprint the native result tree without opening links or special files."""

import hashlib
import json
from pathlib import Path
import stat
import sys

HOST_RECEIPT = "codeclash-host-handoff.json"


def evidence_digest(root: Path) -> str:
    if not stat.S_ISDIR(root.lstat().st_mode):
        raise ValueError("Expected a regular CodeClash evidence directory")
    files = []
    for path in sorted(root.rglob("*")):
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            continue
        if not stat.S_ISREG(mode):
            raise ValueError("CodeClash evidence must contain regular files")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        files.append((path.relative_to(root).as_posix(), digest))
    return hashlib.sha256(json.dumps(files, separators=(",", ":")).encode()).hexdigest()


if __name__ == "__main__":
    root = Path(sys.argv[1])
    fingerprint = evidence_digest(root)
    run_id = json.loads((root / "runner-summary.json").read_bytes())["run_id"]
    print(json.dumps({"run_id": run_id, "evidence_sha256": fingerprint}))
