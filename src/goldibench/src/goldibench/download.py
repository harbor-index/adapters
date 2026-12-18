"""Fetch and checksum the pinned public program-channel archives (no GUI data)."""
import argparse
import concurrent.futures
import hashlib
import json
import shutil
import tarfile
import time
import urllib.request
from pathlib import Path

REVISION = "08614d69faa8d15baaa1d7b87de0f2035b4aa2eb"
APPS = ("darktable", "rawtherapee", "gimp", "inkscape", "blender")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--data-dir", type=Path, required=True)
    p.add_argument("--proxy")
    p.add_argument("--workers", type=int, default=3)
    a = p.parse_args()
    a.data_dir.mkdir(parents=True, exist_ok=True)
    cache = a.data_dir / ".archives"
    cache.mkdir(exist_ok=True)
    base = f"https://huggingface.co/datasets/VanWang/GoldiBench/resolve/{REVISION}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler(
        {"http": a.proxy, "https": a.proxy} if a.proxy else {}))

    def fetch(url, dest):
        if dest.exists():
            return
        part = dest.with_suffix(dest.suffix + ".part")
        for attempt in range(4):
            try:
                with opener.open(url, timeout=180) as r, part.open("wb") as w:
                    shutil.copyfileobj(r, w, 1024 * 1024)
                part.replace(dest)
                return
            except Exception:
                if attempt == 3:
                    raise
                time.sleep(2 ** attempt)

    def archive(name):
        sha_file = cache / f"{name}.tar.sha256"
        fetch(f"{base}/archives/{name}.tar.sha256", sha_file)
        expected = sha_file.read_text().split()[0]
        done = cache / f"{name}.extracted.json"
        if done.exists() and json.loads(done.read_text())["sha256"] == expected:
            print(f"Already verified and extracted: {name}", flush=True)
            return {"archive": name, "sha256": expected}
        tar = cache / f"{name}.tar"
        print(f"Downloading {name}", flush=True)
        fetch(f"{base}/archives/{name}.tar", tar)
        with tar.open("rb") as f:
            actual = hashlib.file_digest(f, "sha256").hexdigest()
        if actual != expected:
            raise ValueError(f"Archive checksum mismatch: {name}")
        with tarfile.open(tar) as t:
            t.extractall(a.data_dir, filter="data")
        done.write_text(json.dumps({"sha256": actual}) + "\n")
        print(f"Verified and extracted {name}: {tar.stat().st_size} bytes", flush=True)
        return {"archive": name, "sha256": actual}

    names = ["sources", "assets", *(f"bench_b1_{app}" for app in APPS)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.workers) as pool:
        archives = list(pool.map(archive, names))
    tasks = []
    for app in APPS:
        folder = a.data_dir / f"bench_b1_{app}"
        frozen = json.loads((folder / "FROZEN").read_text())["tasks"]
        rows = [json.loads(s) for s in (folder / "tasks.jsonl").read_text().splitlines()]
        assert len(rows) == 100 and len({r["task_id"] for r in rows}) == 100
        for row in rows:
            program = folder / "tasks" / row["task_id"] / "program.json"
            assert hashlib.sha256(program.read_bytes()).hexdigest() == frozen[row["task_id"]]
            assert json.loads(program.read_text())["program"] == row["program"]
            source = Path(row["source_path"])
            assert not source.is_absolute() and ".." not in source.parts
            assert (a.data_dir / source).is_file(), source
            tasks.append({"app": app, "task_id": row["task_id"]})
    manifest = {"dataset": "VanWang/GoldiBench", "dataset_revision": REVISION,
                "channel": "program", "base_tasks": len(tasks),
                "archives": archives, "tasks": tasks}
    (a.data_dir / "program-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Verified {len(tasks)} program tasks", flush=True)


if __name__ == "__main__":
    main()
