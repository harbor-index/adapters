"""Install a complete selection only after rendering and checking every task."""

import shutil
import tempfile
import tomllib
from pathlib import Path


def _same_tree(current: Path, staged: Path) -> bool:
    # Check content even when file sizes and archive timestamps are identical.
    if {p.name for p in current.iterdir()} != {p.name for p in staged.iterdir()}:
        return False
    for expected in staged.iterdir():
        actual = current / expected.name
        if actual.is_symlink():
            return False
        if expected.is_dir():
            if not actual.is_dir() or not _same_tree(actual, expected):
                return False
        elif (
            not actual.is_file()
            or actual.stat().st_mode & 0o111 != expected.stat().st_mode & 0o111
            or actual.read_bytes() != expected.read_bytes()
        ):
            return False
    return True


def install_tasks(
    staged: Path, output: Path, *, overwrite: bool, full_split: bool
) -> tuple[int, int]:
    tasks = sorted(staged.iterdir())
    if full_split:
        selected = {task.name for task in tasks}
        for other in output.iterdir():
            if other.name not in selected and (other / "task.toml").exists():
                raise ValueError(
                    f"Unexpected task {other}. Use a fresh output directory."
                )

    changes = []
    for task in tasks:
        target = output / task.name
        if target.is_symlink() or (target.exists() and not target.is_dir()):
            raise ValueError(f"Expected a task directory at {target}")
        if target.exists():
            if not overwrite:
                if _same_tree(target, task):
                    continue
                raise ValueError(
                    f"{target} differs from the pinned generation. "
                    "Use a fresh directory or --overwrite to replace selected tasks."
                )
            config = target / "task.toml"
            if config.is_symlink() or not config.is_file():
                raise ValueError(f"Refusing to replace a non-task directory: {target}")
            current = tomllib.loads(config.read_text(encoding="utf-8"))
            expected = tomllib.loads((task / "task.toml").read_text(encoding="utf-8"))
            task_table = current.get("task")
            if (
                not isinstance(task_table, dict)
                or task_table.get("name") != expected["task"]["name"]
            ):
                raise ValueError(f"Refusing to replace a different task: {target}")
        changes.append(target)

    # Keep originals outside the temporary staging tree. If rollback itself
    # fails, the caller can still recover the remaining originals from backup.
    backup = Path(tempfile.mkdtemp(prefix=".previous-", dir=output))
    installed = []
    try:
        for target in changes:
            if target.exists():
                target.rename(backup / target.name)
            (staged / target.name).rename(target)
            installed.append(target)
    except BaseException:
        try:
            for target in reversed(installed):
                target.rename(staged / target.name)
            for original in backup.iterdir():
                original.rename(output / original.name)
            backup.rmdir()
        except OSError as exc:
            raise OSError(
                f"Rollback failed. Recover original tasks from {backup}"
            ) from exc
        raise
    shutil.rmtree(backup)
    return len(changes), len(tasks) - len(changes)
