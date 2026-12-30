"""Convert the complete release, keeping answers and verifier assets out of the build."""

import json
import re
import shutil
import tempfile
import tomllib
from pathlib import Path, PurePosixPath

from . import release
from .bases import prepare_base
from .evaluator import Evaluator

DEFAULT_OUTPUT = Path("datasets/swe-need")
PACKAGE = Path(__file__).parent
TEMPLATE = PACKAGE / "task-template"
PYTHON = (
    "python:3.12.12-slim-bookworm@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c"
)


def verifier_setup(row: dict) -> str:
    """Prepare the unprivileged build account before the candidate diff is applied."""
    if row["language"] == "go":
        # The dependency cache ships under /root. Tests still run with -count=1.
        return (PACKAGE / "runtime/go-cache.sh").read_text()
    if row["repo"] == "vitest-dev/vitest":
        # npx sets the executable bit on this workspace binary before launching.
        return "chown -h 65534:65534 /src/packages/vitest/vitest.mjs\n"
    if row["repo"] == "rhaiscript/rhai":
        # Rhai build.rs regenerates this tracked file even on an unchanged base.
        return "chown -h 65534:65534 /src/src/config/hashing_env.rs\n"
    return ""


def render(path: Path, **values: str) -> None:
    text = re.sub(r"\{\{(\w+)\}\}", lambda m: values[m[1]], path.read_text())
    path.write_text(text, encoding="utf-8")


def _overlay(folder: Path, files: dict) -> None:
    for name, content in files.items():
        path = PurePosixPath(name)
        if (
            not path.parts
            or path.is_absolute()
            or str(path) != name
            or "\\" in name
            or {".git", ".."}.intersection(path.parts)
        ):
            raise ValueError(f"Unsafe overlay entry {name!r}")
        dest = folder / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("x", encoding="utf-8") as handle:
            handle.write(content)


def select(available: dict, requested: list[str] | None, limit: int | None) -> list[str]:
    if limit is not None and limit < 1:
        raise ValueError("--limit must be positive")
    tags = (
        sorted(available)
        if requested is None
        else [part.strip() for arg in requested for part in arg.split(",")]
    )
    if not tags or not all(tags):
        raise ValueError("Empty task ID or selection")
    seen = set()
    for tag in tags:
        if tag not in available:
            raise ValueError(f"Unknown task ID: {tag}")
        if tag in seen:
            raise ValueError(f"Duplicate task ID: {tag}")
        seen.add(tag)
    return tags[:limit]


def check_output(output: Path, tags: list[str], overwrite: bool) -> None:
    """Check all destinations before fetching sources or replacing the first task."""
    if output.is_symlink() or (output.exists() and not output.is_dir()):
        raise ValueError(f"Expected a real output directory: {output}")
    if (output / "task.toml").is_file():
        raise ValueError(f"Output directory is already a task: {output}")
    for tag in tags:
        target = output / tag
        if target.is_symlink():
            raise ValueError(f"Refusing task symlink: {target}")
        if not target.exists():
            continue
        if not overwrite:
            raise FileExistsError(f"Task already exists: {target}. Use --overwrite to replace it.")
        marker = target / "task.toml"
        if not target.is_dir() or marker.is_symlink() or not marker.is_file():
            raise ValueError(f"Missing or unsafe task manifest: {marker}")
        with marker.open("rb") as handle:
            previous = tomllib.load(handle)
        task, metadata = previous.get("task"), previous.get("metadata")
        if (
            not isinstance(task, dict)
            or task.get("name") != f"swe-need/{tag}"
            or not isinstance(metadata, dict)
            or metadata.get("source_id") != tag
            or metadata.get("dataset_revision") != release.DATASET_REV
        ):
            raise ValueError(f"Refusing to replace unrelated task: {target}")


class SweNeedAdapter:
    def __init__(
        self,
        cache: Path,
        parquet: Path | None = None,
        upstream: Path | None = None,
        *,
        output_dir: Path = DEFAULT_OUTPUT,
        task_ids: list[str] | None = None,
        limit: int | None = None,
        overwrite: bool = False,
    ):
        self.output_dir = output_dir
        self.overwrite = overwrite
        self.pins = release.pins()
        self.tags = select(self.pins, task_ids, limit)
        check_output(self.output_dir, self.tags, self.overwrite)
        self.cache = cache.resolve()
        inputs = [path.resolve() for path in (cache, parquet, upstream) if path is not None]
        for tag in self.tags:
            target = (self.output_dir / tag).resolve()
            if any(path.is_relative_to(target) for path in inputs):
                raise ValueError(f"Keep the cache and source inputs outside the generated task: {target}")
        self.rows = release.rows(self.cache, parquet, images=self.pins)
        self.source = release.upstream(self.cache, upstream)
        self.evaluator = Evaluator(self.source)

    def run(self) -> None:
        for tag in self.tags:
            print(self._generate(tag), flush=True)

    def _generate(self, tag: str) -> Path:
        output = self.output_dir
        row, pin = self.rows[tag], self.pins[tag]
        target = output / tag
        archive = prepare_base(row["repo"], row["base_commit"], self.cache, tag)
        output.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=output) as tmp:
            staged = Path(tmp) / tag
            shutil.copytree(TEMPLATE, staged)
            self._write(staged, row, pin, archive)
            # The destination may have changed while sources were downloading.
            check_output(output, [tag], self.overwrite)
            old = Path(tmp) / "old"
            if target.exists():
                target.rename(old)
            try:
                staged.rename(target)
            except OSError:
                if old.exists():
                    old.rename(target)
                raise
        return target

    def _write(self, folder: Path, row: dict, pin: dict, archive: Path) -> None:
        source = self.source
        render(folder / "instruction.md", prompt=self.evaluator.preamble + row["problem_statement"])
        render(
            folder / "task.toml",
            tag=pin["tag"],
            repo=row["repo"],
            language=row["language"],
            base_commit=row["base_commit"],
            digest=pin["digest"],
            dataset_revision=release.DATASET_REV,
            evaluator_revision=release.UPSTREAM_REV,
        )
        env = folder / "environment"
        needs_python = row["language"] in ("go", "rust")
        render(
            env / "Dockerfile",
            image=release.REGISTRY + "@" + pin["digest"],
            runtime_stage=f"FROM --platform=linux/amd64 {PYTHON} AS pytools\n" if needs_python else "",
            runtime_copy="COPY --from=pytools /usr/local/ /opt/swe-python/\n" if needs_python else "",
        )
        shutil.copyfile(archive, env / "base.tar.gz")
        shutil.copyfile(source / "env/docker/run.sh", env / "run.sh")
        shutil.copyfile(source / "LICENSE", env / "LICENSE")
        (folder / "solution/reference.patch").write_text(row["reference_patch"], encoding="utf-8")
        tests = folder / "tests"
        render(tests / "test.sh", setup=verifier_setup(row))
        overlay = json.loads(row["hidden_tests"])
        spec = self.evaluator.spec(row, pin, archive, overlay)
        _overlay(tests / "overlay", overlay)
        (tests / "spec.json").write_text(json.dumps(spec, sort_keys=True, indent=2) + "\n")
        (tests / "native.py").write_text(self.evaluator.native)
        shutil.copyfile(source / "env/adapters.py", tests / "adapters.py")
        shutil.copyfile(PACKAGE / "runtime/grade.py", tests / "grade.py")
        shutil.copyfile(source / "LICENSE", tests / "LICENSE")
