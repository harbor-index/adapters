# /// script
# requires-python = ">=3.12"
# dependencies = ["harbor==0.30.0"]
# ///
"""Recreate the registry archive layout locally, without publishing anything."""

import argparse
import tarfile
import tempfile
from pathlib import Path

from harbor.models.task.task import Task
from harbor.models.task.verifier_mode import resolve_verifier_environment_definition
from harbor.publisher.packager import Packager
from harbor.publisher.publisher import Publisher


def unpack_split(source: Path, destination: Path) -> None:
    tasks = sorted(source.resolve().iterdir())
    if not tasks:
        raise ValueError("Empty split")
    destination.mkdir(parents=True, exist_ok=False)
    seen = {}
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "task.tar.gz"
        for original in tasks:
            digest, files = Packager.compute_content_hash(original)
            Publisher._create_archive(original, files, archive)
            target = destination.resolve() / original.name
            with tarfile.open(archive) as package:
                package.extractall(target, filter="data")
            if Packager.compute_content_hash(target)[0] != digest:
                raise ValueError(f"Content changed after packaging {original.name}")
            task = Task(target)
            verifier = resolve_verifier_environment_definition(task.config, task.paths)
            if not verifier or verifier.bundled_tests:
                raise ValueError(f"Expected runtime test upload for {target.name}")

            for key in ("cpus", "memory_mb", "storage_mb", "gpus"):
                value = getattr(verifier.config, key)
                if value is None or value != getattr(task.config.environment, key):
                    raise ValueError(
                        f"Verifier resource mismatch for {target.name}: {key}"
                    )

            # The publisher zeros mtimes. Check for Docker build inputs with
            # identical path, size and mode but different bytes (harbor#3827).
            for path in (target / "environment").rglob("*"):
                if path.is_file():
                    stat = path.stat()
                    key = (path.relative_to(target), stat.st_size, stat.st_mode)
                    content = path.read_bytes()
                    if seen.setdefault(key, content) != content:
                        raise ValueError(f"Ambiguous Docker build input {path}")
    print(f"Verified {len(tasks)} packaged tasks in {destination}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path, help="A new output directory")
    args = parser.parse_args()
    unpack_split(args.source, args.destination)
