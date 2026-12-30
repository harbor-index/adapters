"""Load and verify pinned SWE-Need data and evaluation helpers."""

import hashlib
import io
import json
import time
from http.client import IncompleteRead
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

import pyarrow.parquet as pq

DATASET_REV = "989b644be292a998911beddf7c9f6c38f54155b5"
PARQUET_SHA256 = "a252d99474e41a3787ffa5e56812c47ffc5dab5ba4af43ec204d8c1217f5a852"
PARQUET_URL = (
    f"https://huggingface.co/datasets/swe-need/swe-need-bench/resolve/{DATASET_REV}/"
    "data/test-00000-of-00001.parquet"
)
UPSTREAM_REV = "64da965800fbab9e33d13cf167c47dc5fc9407c2c1f5a01982b851fdc6ea905f"
UPSTREAM_URL = f"https://raw.githubusercontent.com/FudanSELab/swe-need/{UPSTREAM_REV}"
UPSTREAM_FILES = {
    "env/adapters.py": "5f5b04a9b5ea1ede06f3b531f3fe7571ecc9326d81446e89b912edbae8754d1a",
    "bin/pgcommon.py": "d3e954c49b758372fd742e3d055e89960d06c0cb8d7a27890fd3dd26cf10dd30",
    "solve/solve.py": "594caba4c79a10302eed9ef3735f73278a33df8866c08a23bf62ee04497da4b3",
    "solve/solve_inputs.py": "417b83527f5ff14a78fab8ba7824d96cbda70682d247752338c3f204c6c96243",
    "env/docker/run.sh": "ea19c00b67d331388a5a360f70aa04cc1787a89b5d68f671268a4f901e80dc2d",
    "LICENSE": "577c38730d30c37e6402e12549ca403eb85eee42a9aa619c7754a951029c712d",
}
IMAGE_LOCK = Path(__file__).with_name("images.v1.json")
LOCK_SHA256 = "d38a92a971eb5c728d7a71eefd948e94f4a6eda7b3acba725fec14b8896cafb9"
REGISTRY = "ghcr.io/fudanselab/swe-need-bench"


def _download(url: str) -> bytes:
    retries = 0
    while True:
        try:
            with urlopen(url, timeout=45) as response:
                return response.read(6_000_000)  # Largest pinned file is 5,566,410 bytes.
        except (URLError, TimeoutError, ConnectionError, IncompleteRead) as exc:
            if isinstance(exc, HTTPError) and exc.code < 500 and exc.code not in (408, 429):
                raise
            if retries == 2:
                raise
            time.sleep(2**retries)
            retries += 1


def _verified(path: Path, sha256: str, url: str | None = None) -> bytes:
    """Verify existing files on every use and publish only complete downloads."""
    if path.exists():
        url = None
    data = _download(url) if url is not None else path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise ValueError(f"SHA-256 mismatch for {path}. Expected {sha256}.")
    if url is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete_on_close=False) as tmp:
            tmp.write(data)
            tmp.close()
            staged = Path(tmp.name)
            if path.suffix == ".sh":
                staged.chmod(0o755)
            staged.replace(path)
    return data


def pins() -> dict[str, dict]:
    """Linux amd64 digests and runner fields from pg.profile.

    The image for valibot802v lacks this label. Its settings come from
    env/profiles.py at UPSTREAM_REV. Tasks sharing an image retain distinct IDs.
    """
    entries = json.loads(_verified(IMAGE_LOCK, LOCK_SHA256))
    return {entry["tag"]: entry for entry in entries}


def rows(cache: Path, parquet: Path | None = None, *, images: dict | None = None) -> dict[str, dict]:
    """Load all 101 test rows, keyed by instance ID even when two share an image."""
    path = parquet if parquet is not None else cache / DATASET_REV / "test.parquet"
    data = _verified(path, PARQUET_SHA256, PARQUET_URL if parquet is None else None)
    records = pq.ParquetFile(io.BytesIO(data)).read().to_pylist()
    if images is None:
        images = pins()
    result = {row["instance_id"]: row for row in records}
    if len(records) != 101 or len(result) != 101 or result.keys() != images.keys():
        raise ValueError("Expected 101 unique SWE-Need instances matching the image lock")
    for tag, row in result.items():
        if row["repo"] != images[tag]["repo"] or row["docker_image"] != f"{REGISTRY}:{tag}":
            raise ValueError(f"Image identity mismatch for {tag}")
    return result


def upstream(cache: Path, source: Path | None = None) -> Path:
    """Verify the exact native helper files consumed by this adapter."""
    root = source if source is not None else cache / UPSTREAM_REV
    for name, digest in UPSTREAM_FILES.items():
        url = f"{UPSTREAM_URL}/{name}" if source is None else None
        _verified(root / name, digest, url)
    return root
