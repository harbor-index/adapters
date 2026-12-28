from pathlib import Path
import json
import os

ROOT = Path(__file__).resolve().parent
INSTALL = [
    (ROOT / "artifacts/codex.tgz", "/tmp/ads-pinned.tgz"),
    (ROOT / "common.py", "/tmp/ads-common.py"),
    (ROOT / "configs/codex.toml", "/tmp/ads-common.toml"),
    (ROOT / "install.py", "/tmp/ads-install.py"),
]
SETUP = ["python3", "-I", "-S", "/tmp/ads-install.py"]
AGENT = ["python3", "-I", "-S", "/tmp/ads-common.py"]


def _open_unique_proof(raw_target: str):
    """Create parent directories and open a unique proof path without overwriting earlier tasks."""
    target = Path(raw_target)
    is_dir = raw_target.endswith(os.sep) or (os.altsep and raw_target.endswith(os.altsep)) or (
        target.exists() and target.is_dir()
    ) or target.suffix == ""
    if is_dir:
        target.mkdir(parents=True, exist_ok=True)
        index = 1
        while True:
            candidate = target / f"proof-{index:03d}.json"
            try:
                return candidate.open("x")
            except FileExistsError:
                index += 1
    target.parent.mkdir(parents=True, exist_ok=True)
    stem, suffix = target.stem, target.suffix
    index = 1
    while True:
        candidate = target if index == 1 else target.with_name(f"{stem}-{index}{suffix}")
        try:
            return candidate.open("x")
        except FileExistsError:
            index += 1


def record(out):
    proof = json.loads(out.strip().splitlines()[-1])
    raw_target = os.environ.get("ADS_PROOF")
    if raw_target:
        with _open_unique_proof(raw_target) as f:
            print(json.dumps(proof, indent=2, sort_keys=True), file=f)
    return proof
