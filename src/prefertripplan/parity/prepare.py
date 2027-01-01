"""Check out the pinned original benchmark for the parity runs.

Creates WORK/upstream (the repository at the pinned commit, with the travel database) and
WORK/dataset (only the parity rows, in the directory layout the upstream --dataset flag takes).

Usage: python parity/prepare.py WORK
"""

import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

from prefertripplan import upstream

REPOSITORY = "https://github.com/UKPLab/arxiv2026-prefertripplan"
DATABASE_SHA256 = "f518d3b8ccd368809a07c7f0f7f710da15190c599a993b1e7dba9cdd4e778bfe"
PACKAGE = Path(upstream.__file__).parent
CARD = """---
configs:
- config_name: default
  data_files:
  - split: test
    path: test.jsonl
---
"""


def main() -> None:
    work = Path(sys.argv[1]).resolve()
    checkout, dataset = work / "upstream", work / "dataset"
    if not (checkout / ".git").is_dir():
        subprocess.run(["git", "clone", "-q", REPOSITORY, str(checkout)], check=True)
    subprocess.run(
        ["git", "-C", str(checkout), "checkout", "-q", upstream.CODE_COMMIT], check=True
    )
    if not (checkout / "database").exists():
        url = f"{upstream.endpoint()}/{upstream.DATA_PATH}/database.zip"
        archive = zipfile.ZipFile(io.BytesIO(upstream.fetch(url, DATABASE_SHA256)))
        archive.extractall(checkout / "database")
    ids = set(json.loads((PACKAGE / "parity_ids.json").read_text())["ids"])
    rows = [r for r in upstream.load_split("test") if r["id"] in ids]
    dataset.mkdir(exist_ok=True)
    (dataset / "README.md").write_text(CARD)
    (dataset / "test.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    print(f"{len(rows)} parity rows; original benchmark in {checkout}")


if __name__ == "__main__":
    main()
