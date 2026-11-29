"""Add executable reference solutions to DevRev's original 14 native Harbor tasks."""

import hashlib
import shutil
import tempfile
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
DIGESTS = {
    "eng-l1-a": "1495b399a6f81442bb567dcaeba05140b78f0959a0c6aaa7720d6a00a9c0ac65",
    "eng-l1-b": "51ba3d83ba39b3ccaa918bce7480f8f9b2734c06290cafb611fd0f2c706b973f",
    "eng-l1-c": "0009671c5e009c401e741165e9eb31da2c58dcacb822f50e380f15beb7477607",
    "eng-l2-a": "825ba93cc8b500158aeb714dd51bb29650404b44ec97a67b2d3778730f3485b7",
    "eng-l2-b": "3a1127073b08413462cfa4b6aebbcb9712f80f84057b1ca4afef54c40dd61767",
    "sales-l1-a": "62786ec91532c5b1f85dd0e35b0d3124301b4559f09b440bcf80178598f74e0b",
    "sales-l2-a": "d7a6ade014fe8eefa3cd728f974e407f1c1c1b306f197dc9fc1d71ef17a7b4b4",
    "sales-l2-b": "c3f7d691977432787ce5040c9097bb07e4e3ad033aeb4ccfefc539784f38d7df",
    "sales-l2-c": "8568aa36a8a086e3bafd125e11e5e60c6ec6d437eaec11c039c21531df5f8c60",
    "sales-l2-d": "2b7de85cbc857a69c14e6a973b94bcbe2408fd2dcb9a597d5e2c5804debd482a",
    "support-l1-a": "7d7f2541f385cebb652747506d9a16d08827707c9efc17bd294990428943f4d8",
    "support-l1-b": "77fb0d831fa2a45950d69471811cc32a4901b5112f36083c1badc752fd1b4ef8",
    "support-l1-c": "26db20355cc8eee3c77f6168de4ee0317b11b233600feee4aeafa2e1767ebe41",
    "support-l2-a": "f07d23b85c0b71eafe180ff7b284a38ab93191bfe82e2593401e0bb6f912f6d8",
}
# These seven files constitute each published v1 task. The order and encoding
# match Harbor Packager.compute_content_hash on the original release.
FILES = (
    "README.md", "environment/Dockerfile", "instruction.md", "task.toml",
    "tests/criteria.yaml", "tests/test.sh", "tests/trajectory.json",
)


def task_digest(task):
    outer = hashlib.sha256()
    for name in FILES:
        content_hash = hashlib.sha256((task / name).read_bytes()).hexdigest()
        outer.update(f"{name}\0{content_hash}\n".encode())
    return outer.hexdigest()


def write_solution(sol, task_id):
    source = PACKAGE / "oracles"
    shutil.copy2(source / "crm.py", sol / "crm.py")
    standalone = source / (task_id.replace("-", "_") + ".py")
    if standalone.is_file():
        shutil.copy2(standalone, sol / "solve.py")
        return
    module = "sales" if task_id.startswith("sales-") else "operations"
    for dep in ("services", module):
        shutil.copy2(source / (dep + ".py"), sol / (dep + ".py"))
    function = {"support-l1-c": "aging", "support-l2-a": "sla"}.get(task_id)
    if function:
        entry = f"from {module} import {function}\n\nrun({function})\n"
    else:
        function = "sales" if module == "sales" else "engineering"
        entry = (f"from functools import partial\nfrom {module} import {function}\n\n"
                 f"run(partial({function}, task={task_id!r}))\n")
    (sol / "solve.py").write_text("from crm import run\n" + entry, encoding="utf-8", newline="\n")


class EnterpriseBenchAdapter:
    def __init__(self, source_dir, output_dir, limit=None, overwrite=False, task_ids=None):
        self.source_dir = Path(source_dir).resolve()
        self.output_dir = Path(output_dir).resolve()
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids

    def run(self):
        ids = list(DIGESTS) if self.task_ids is None else self.task_ids
        if len(set(ids)) != len(ids) or set(ids) - DIGESTS.keys():
            raise ValueError(f"Select unique task IDs from {', '.join(DIGESTS)}")
        if self.limit is not None and self.limit < 1:
            raise ValueError("--limit must be positive")
        ids = ids[:self.limit]
        if self.source_dir == self.output_dir or self.output_dir.is_relative_to(self.source_dir):
            raise ValueError("Choose an output directory outside the original release")
        for task_id in ids:
            if task_digest(self.source_dir / task_id) != DIGESTS[task_id]:
                raise ValueError(f"{task_id} differs from the published DevRev v1 task")
            dest = self.output_dir / task_id
            if dest.is_symlink() or (dest.exists() and not dest.is_dir()):
                raise ValueError(f"Unexpected output path: {dest}")
            if dest.exists():
                if not self.overwrite:
                    raise FileExistsError(f"{dest} already exists. Use --overwrite to regenerate.")
                # Replace only files this adapter owns. Preserve unrelated user files.
                managed = {*FILES, "solution/solve.sh", "solution/solve.py", "solution/crm.py",
                           "solution/operations.py", "solution/sales.py", "solution/services.py"}
                for item in dest.rglob("*"):
                    if item.is_symlink() or (item.is_file() and item.relative_to(dest).as_posix() not in managed):
                        raise ValueError(f"Refusing to replace unmanaged output: {item}")
        self.output_dir.mkdir(parents=True, exist_ok=True)
        for task_id in ids:
            dest = self.output_dir / task_id
            with tempfile.TemporaryDirectory(dir=self.output_dir, prefix=".enterprisebench-") as temp:
                staging = Path(temp) / "new"
                for name in FILES:
                    target = staging / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(self.source_dir / task_id / name, target)
                sol = staging / "solution"
                sol.mkdir()
                write_solution(sol, task_id)
                (sol / "solve.sh").write_bytes((PACKAGE / "task-template/solution/solve.sh")
                                               .read_bytes().replace(b"\r\n", b"\n"))
                (sol / "solve.sh").chmod(0o755)
                (staging / "tests/test.sh").chmod(0o755)
                backup = Path(temp) / "old"
                if dest.exists():
                    dest.rename(backup)
                try:
                    staging.rename(dest)
                except OSError:
                    if backup.exists():
                        backup.rename(dest)
                    raise
        return ids
