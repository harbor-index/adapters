"""Assemble an ALE 2.0 offline bundle from one local export and pinned wheels."""

import argparse
import hashlib
import json
import shutil
import subprocess
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def runtime_wheels(wheelhouse: Path, lock: str) -> list[Path]:
    """Never include an unrelated wheel or a package from the builder's environment."""
    remaining = {
        line.split("--hash=sha256:")[1]: line.split()[0]
        for line in lock.splitlines()
        if line.strip() and not line.startswith("#")
    }
    matches = []
    for wheel in sorted(wheelhouse.glob("*.whl")):
        if not wheel.is_symlink() and (digest := sha256(wheel)) in remaining:
            remaining.pop(digest)
            matches.append(wheel)
    if remaining:
        raise ValueError(
            f"Missing or mismatched wheels: {', '.join(remaining.values())}"
        )
    return matches


def export_files(task: Path) -> list[Path]:
    """Only ship the public files used by this exporter, never arbitrary local state."""
    config = tomllib.loads((task / "task.toml").read_text(encoding="utf-8"))
    case = json.loads((task / "tests/case.json").read_text(encoding="utf-8"))
    sources = json.loads(
        (ROOT / "src/agents_last_exam/sources.json").read_text(encoding="utf-8")
    )
    task_id = config["metadata"]["ale_task"]
    spec = sources["tasks"][task_id]
    if spec["references"] or case["references"] or (task / "tests/reference").exists():
        raise ValueError("Do not redistribute exports containing gated references")
    if task.is_symlink() or any(f.is_symlink() for f in task.rglob("*")):
        raise ValueError("Symlinks are not supported in a bundle")
    if not config["environment"].get("docker_image"):
        raise ValueError("Offline VM bundles require image mode, not container replay")
    names = [
        "task.toml",
        "instruction.md",
        "environment/preflight.py",
        "environment/Dockerfile",
        "tests/provenance.py",
        "tests/case.json",
        "tests/test.bat",
        "tests/verify.py",
    ]
    # Ignore debug logs, job files and credentials even if left inside the export.
    pinned = {
        **{f"environment/{k}": v for k, v in spec["inputs"].items()},
        **{f"tests/tasks/{k}": v for k, v in sources["common"].items()},
        **{f"tests/tasks/{task_id}/{k}": v for k, v in spec["code"].items()},
    }
    for name, expected in pinned.items():
        if sha256(task / name) != expected:
            raise ValueError(f"Changed upstream file: {name}")
    names.append("solution/solve.bat")
    if (task / "solution/output").is_dir():
        # Do not publish the rest of a local operator's solution directory.
        names.extend(f"solution/output/{name}" for name in spec["oracle_outputs"])
    else:
        names.append("solution/build_mini_encabulator.py")
    for name in names:
        if not (task / name).is_file():
            raise ValueError(f"Incomplete VM export: {name}")
    return [task / name for name in [*names, *pinned]]


def build(task: Path, wheelhouse: Path, output: Path) -> None:
    members = export_files(task)
    if output.resolve().is_relative_to(task.resolve()):
        raise ValueError("Write the ZIP outside the task tree")
    lock = (ROOT / "harbor-runtime.lock").read_text(encoding="utf-8")
    wheels = runtime_wheels(wheelhouse, lock)
    with TemporaryDirectory() as temp:
        subprocess.run(
            ["uv", "build", "--wheel", "--out-dir", temp], cwd=ROOT, check=True
        )
        (adapter,) = Path(temp).glob("*.whl")
        dist, version, *_ = adapter.name.split("-")
        lock += f"{dist}=={version} --hash=sha256:{sha256(adapter)}\n"
        manifest = {
            "format": "2.0",
            "task": task.name,
            "task_config_sha256": sha256(task / "task.toml"),
            "adapter": adapter.name,
            "runtime_lock_sha256": hashlib.sha256(lock.encode()).hexdigest(),
            "host": "linux-x86_64-cp312",
        }
        archive = Path(temp) / "bundle.zip"
        with ZipFile(
            archive, "w", compression=ZIP_DEFLATED, strict_timestamps=False
        ) as bundle:
            bundle.write(ROOT / "OFFLINE.md", "README.md")
            bundle.writestr("VERSION.json", json.dumps(manifest, indent=2))
            bundle.writestr("harbor-runtime.lock", lock)
            bundle.write(ROOT / "run_agents-last-exam.yaml", "job.example.yaml")
            for wheel in [*wheels, adapter]:
                bundle.write(wheel, f"wheels/{wheel.name}")
            with ZipFile(adapter) as built:
                for name in built.namelist():
                    if (
                        name == "agents_last_exam/__init__.py"
                        or name.startswith("agents_last_exam/runtime/")
                    ) and not name.endswith("/"):
                        bundle.writestr("plugin/" + name, built.read(name))
            for path in sorted(members):
                bundle.write(
                    path,
                    f"datasets/agents-last-exam/{task.name}/{path.relative_to(task).as_posix()}",
                )

        with output.open("xb") as dest, archive.open("rb") as source:
            shutil.copyfileobj(source, dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", required=True, type=Path)
    parser.add_argument("--wheelhouse", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    build(args.task, args.wheelhouse, args.output)
