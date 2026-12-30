"""Map one upstream website project to one independently runnable Harbor task."""

from __future__ import annotations

import ast
import json
import re
import shutil
import tempfile
from pathlib import Path

from .input_files import sha256, verified_files
from .pins import DATASET_REVISION, LEVELS, RUNTIME_IMAGE, UPSTREAM_REVISION
from .sources import PACKAGE_DIR, catalog, check_upstream


def slug(row: dict) -> str:
    name = re.sub(r"[^a-z0-9]+", "-", row["task_name"].lower()).strip("-")
    return f"vision2web-{row['level']}-{name}"


def copy_tree(source: Path, destination: Path) -> None:
    for path in source.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"Refusing symlink in input tree: {path}")
    shutil.copytree(
        source,
        destination,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", "._*"),
    )


def load_prompts(upstream: Path) -> dict[str, str]:
    # Read the pinned literals without importing or executing source code.
    values = {}
    for node in ast.parse((upstream / "vision2web/inference/prompts.py").read_text()).body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    values[target.id] = ast.literal_eval(node.value)
    return {level: values[f"{level.upper()}_PROMPT"] for level in LEVELS}


def reference_hashes(site: Path) -> dict[str, str]:
    files = {}
    for path in sorted(site.rglob("*")):
        rel = path.relative_to(site)
        if path.is_symlink():
            raise ValueError(f"Refusing symlink in reference: {path}")
        if any(
            part in {".DS_Store", "__pycache__"} or part.startswith("._") or part.endswith(".pyc")
            for part in rel.parts
        ):
            continue
        if path.is_file():
            files[rel.as_posix()] = sha256(path)
    return files


def reference_inventory(root: Path, ids: list[str]) -> dict[str, dict[str, str]]:
    """Check every requested candidate before replacing any existing task."""
    receipt = root / "candidate-sources.json"
    expected = {}
    if receipt.exists():
        for row in json.loads(receipt.read_text()):
            task = row["task"]
            if task in expected or row["dataset_revision"] != DATASET_REVISION:
                raise ValueError(f"Duplicate or incompatible reference receipt for {task}")
            files = {f["path"]: f["sha256"] for f in row["candidate_files"]}
            if len(files) != len(row["candidate_files"]):
                raise ValueError(f"Duplicate reference file in receipt for {task}")
            expected[task] = files
    inventory = {}
    for task in ids:
        site = root / task
        if site.is_symlink() or site.parent.is_symlink() or not (site / "start.sh").is_file():
            raise ValueError(f"Expected a reference directory with start.sh for {task}")
        files = reference_hashes(site)
        if receipt.exists() and files != expected.get(task):
            raise ValueError(f"Reference files differ from download receipt for {task}")
        inventory[task] = files
    return inventory


class Vision2WebAdapter:
    def __init__(
        self,
        output_dir: Path,
        dataset_dir: Path,
        upstream_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        split: str = "full",
        reference_dir: Path | None = None,
        runtime_image: str = RUNTIME_IMAGE,
        memory_mb: int = 8192,
        timeout_sec: int = 36000,
    ):
        if type(memory_mb) is not int or memory_mb <= 0:
            raise ValueError("memory_mb must be a positive integer")
        if type(timeout_sec) is not int or timeout_sec <= 0:
            raise ValueError("timeout_sec must be a positive integer")
        self.timeout_sec = timeout_sec
        self.output_dir = output_dir.resolve()
        self.dataset_dir = dataset_dir.resolve()
        self.upstream_dir = upstream_dir.resolve()
        self.limit, self.overwrite, self.task_ids = limit, overwrite, task_ids
        self.split, self.runtime_image, self.memory_mb = split, runtime_image, memory_mb
        self.reference_dir = reference_dir.resolve() if reference_dir else None

    def selected(self) -> list[dict]:
        rows = catalog()
        if len({slug(r) for r in rows}) != len(rows):
            raise ValueError("Sanitized task names collide")
        if self.split in ("references", "pilot", "parity", "historical-10"):
            plan = json.loads((PACKAGE_DIR / "data/parity_subset.json").read_text())
            if (
                plan["catalog_sha256"] != sha256(PACKAGE_DIR / "data/catalog.json")
                or plan["upstream_revision"] != UPSTREAM_REVISION
                or plan["dataset_revision"] != DATASET_REVISION
            ):
                raise ValueError("Selection does not match the pinned benchmark")
            frozen_ids = [r["id"] for r in plan["tasks"]]
            ids = {
                "pilot": plan["pilot_ids"],
                "references": plan["reference_calibration_ids"],
                "parity": frozen_ids,
                "historical-10": frozen_ids,
            }[self.split]
            lookup = {r["id"]: r for r in rows}
            if (
                not set(plan["pilot_ids"]) <= set(frozen_ids)
                or not set(ids) <= lookup.keys()
                or len(set(ids)) != len(ids)
            ):
                raise ValueError("Unknown or duplicate ID in frozen split")
            rows = [lookup[name] for name in ids]
        elif self.split in LEVELS:
            rows = [r for r in rows if r["level"] == self.split]
        elif self.split != "full":
            raise ValueError(f"Unknown split: {self.split}")
        if self.task_ids:
            aliases = {
                alias: r["id"] for r in rows for alias in [r["id"], slug(r), "zai-org/" + slug(r)]
            }
            unknown = sorted(set(self.task_ids) - aliases.keys())
            if unknown:
                raise ValueError(f"Unknown task IDs for split {self.split}: {unknown}")
            chosen = {aliases[name] for name in self.task_ids}
            rows = [r for r in rows if r["id"] in chosen]
        if self.limit is not None:
            if self.limit < 1:
                raise ValueError("--limit must be positive")
            rows = rows[: self.limit]
        return rows

    def _validate_project(self, row: dict) -> tuple[Path, dict[str, str]]:
        project = self.dataset_dir / row["level"] / row["task_name"]
        if not (project / "workflow.json").is_file():
            raise FileNotFoundError(f"Missing complete task inputs: {project}; use --download")
        workflows = json.loads((project / "workflow.json").read_text())
        if not isinstance(workflows, list) or len(workflows) != row["workflow_steps"]:
            raise ValueError(f"Workflow count differs from the pinned catalog: {row['id']}")
        cases = sum(
            bool(case.get("validations")) for wf in workflows for case in wf.get("content", [])
        )
        if cases != row["num_test_cases"]:
            raise ValueError(f"Functional denominator differs from the catalog: {row['id']}")
        if {p.name for p in (project / "prototypes").glob("*.jpg")} != set(row["prototypes"]):
            raise ValueError(f"Prototype inventory differs from the catalog: {row['id']}")
        requirement = {"frontend": "prompt.txt", "website": "prd.md"}.get(row["level"])
        if requirement and not (project / requirement).is_file():
            raise FileNotFoundError(project / requirement)
        if row["resources_count"] and not (project / "resources").is_dir():
            raise FileNotFoundError(project / "resources")
        return project, verified_files(project, row["id"])

    def run(self) -> list[Path]:
        trusted_files = check_upstream(self.upstream_dir)
        prompts = load_prompts(self.upstream_dir)
        projects = [(r, self._validate_project(r)) for r in self.selected()]
        if self.reference_dir:
            references = reference_inventory(self.reference_dir, [r["id"] for r, _ in projects])
        # Validate all selected inputs before writing anything; never silently skip tasks.
        for row, _ in projects:
            target = self.output_dir / slug(row)
            if target.exists() and not self.overwrite:
                raise FileExistsError(f"{target}; use --overwrite")
            if target.is_symlink():
                raise ValueError(f"Refusing symlink output: {target}")
        self.output_dir.mkdir(parents=True, exist_ok=True)
        written = []
        for row, (project, source_files) in projects:
            target = self.output_dir / slug(row)
            with tempfile.TemporaryDirectory(prefix=".vision2web-", dir=self.output_dir) as tmp:
                staged = Path(tmp) / "task"
                copy_tree(PACKAGE_DIR / "task-template", staged)
                (staged / "instruction.md").write_text(prompts[row["level"]])
                substitutions = {
                    "{{TASK_NAME}}": "zai-org/" + slug(row),
                    "{{LEVEL}}": row["level"],
                    "{{RUNTIME_IMAGE}}": self.runtime_image,
                }
                for path in [
                    staged / "task.toml",
                    staged / "environment/Dockerfile",
                    staged / "tests/Dockerfile",
                ]:
                    content = path.read_text()
                    for key, value in substitutions.items():
                        content = content.replace(key, value)
                    if path.name == "task.toml":
                        # Both phases must receive each limit. Leave build_timeout_sec intact.
                        for key, limit in (
                            ("memory_mb", self.memory_mb),
                            ("timeout_sec", self.timeout_sec),
                        ):
                            content, matches = re.subn(
                                rf"^{key} = [0-9]+$",
                                f"{key} = {limit}",
                                content,
                                flags=re.MULTILINE,
                            )
                            if matches != 2:
                                raise ValueError(f"Expected both {key} entries in task.toml")
                    path.write_text(content)
                shutil.copy2(PACKAGE_DIR / "metrics.py", staged / "tests/metrics.py")
                for name in ["prototypes", "resources", "prompt.txt", "prd.md"]:
                    source, dest = project / name, staged / "environment/input" / name
                    if source.is_dir():
                        copy_tree(source, dest)
                    elif source.is_file():
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(source, dest)
                trusted = staged / "tests/data" / row["level"] / row["task_name"]
                trusted.mkdir(parents=True)
                shutil.copy2(project / "workflow.json", trusted / "workflow.json")
                copy_tree(project / "prototypes", trusted / "prototypes")
                for relative in trusted_files:
                    dest = staged / "tests/upstream" / relative
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(self.upstream_dir / relative, dest)
                (staged / "tests/task.json").write_text(json.dumps(row, indent=2) + "\n")
                provenance = {
                    "task": row["id"],
                    "dataset_revision": DATASET_REVISION,
                    "upstream_revision": UPSTREAM_REVISION,
                    "source_files": source_files,
                    "instruction_sha256": sha256(staged / "instruction.md"),
                    "reference_status": "not supplied",
                }
                if self.reference_dir:
                    dest = staged / "solution/reference"
                    copy_tree(self.reference_dir / row["id"], dest)
                    actual = reference_hashes(dest)
                    if actual != references[row["id"]]:
                        raise ValueError(f"Copied reference differs for {row['id']}")
                    provenance["reference_status"] = "candidate supplied; not certified"
                    provenance["reference_files"] = actual
                (staged / "provenance.json").write_text(json.dumps(provenance, indent=2) + "\n")
                # macOS can store the two Home Instead images on a case-sensitive
                # input volume yet silently merge them on a different output volume.
                expected_names = set(source_files) - {"workflow.json"}
                copied_names = {
                    path.relative_to(staged / "environment/input").as_posix()
                    for path in (staged / "environment/input").rglob("*")
                    if path.is_file()
                }
                if copied_names != expected_names:
                    raise ValueError(
                        f"Output inventory mismatch for {row['id']}. "
                        "Use a case-sensitive output filesystem."
                    )
                if target.exists():
                    shutil.rmtree(target)
                staged.rename(target)
            written.append(target)
        return written
