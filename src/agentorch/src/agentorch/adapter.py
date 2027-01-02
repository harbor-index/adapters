"""Generate one Global AgentOrch task per SOP with all its runtime variants."""

import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

UPSTREAM_REVISION = "bd503b9f9f6cfc5d897ca8372d829cbfe5d06ffe"
TEMPLATE = Path(__file__).with_name("task-template")
SUPPORT = Path("verification/evaluation_support")
RUNTIME_FILES = (
    Path("verification/backend.py"),
    Path("evaluation/full_eval.py"),
    Path("verification/backends/shared/src"),
    Path("verification/backends/simulated/src"),
    SUPPORT / "scoring_contract_registry.json",
)


def write_archive(root: Path, paths: list[Path], target: Path) -> None:
    def normalize(info: tarfile.TarInfo) -> tarfile.TarInfo | None:
        if "__pycache__" in Path(info.name).parts:
            return None
        if not (info.isreg() or info.isdir()):
            raise ValueError(f"Unexpected file type in AgentOrch checkout: {info.name}")
        info.uid = info.gid = info.mtime = 0
        info.uname = info.gname = ""
        info.mode = 0o755 if info.isdir() or info.mode & 0o111 else 0o644
        return info

    with (
        target.open("wb") as output,
        gzip.GzipFile(fileobj=output, filename="", mode="wb", mtime=0) as compressed,
        tarfile.open(fileobj=compressed, mode="w") as archive,
    ):
        for path in paths:
            if not (root / path).exists():
                raise FileNotFoundError(f"Missing AgentOrch fixture: {root / path}")
            archive.add(root / path, arcname=path.as_posix(), filter=normalize)


class AgentOrchAdapter:
    def __init__(
        self,
        benchmark_dir: Path,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        split: str = "full",
    ) -> None:
        self.checkout = benchmark_dir.resolve()
        self.benchmark = self.checkout / "benchmark"
        self.output_dir = output_dir
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.split = split

    def run(self) -> int:
        revision = subprocess.check_output(
            ["git", "-C", str(self.checkout), "rev-parse", "HEAD"], text=True
        ).strip()
        if revision != UPSTREAM_REVISION:
            raise ValueError(
                f"Expected AgentOrch {UPSTREAM_REVISION}, found {revision}"
            )

        manifest = json.loads((self.benchmark / "input/manifest.json").read_text())
        recipes = {}
        for row in manifest["recipes"]:
            recipe = str(row["recipe_id"])
            variants = row["variant_ids"]
            if (
                not re.fullmatch(r"[0-9]+", recipe)
                or not variants
                or not all(re.fullmatch(r"[0-9]{2,}", variant) for variant in variants)
            ):
                raise ValueError(
                    f"Invalid recipe or variant ID in AgentOrch manifest: {recipe}"
                )
            recipes[f"agentorch-{recipe}"] = (recipe, variants)
        if self.split == "full":
            cohort = list(recipes)
        else:
            cohorts = json.loads(Path(__file__).with_name("cohorts.json").read_text())
            cohort = [f"agentorch-{recipe}" for recipe in cohorts[self.split]]
        if self.task_ids is None:
            selected = cohort
        else:
            selected = list(
                dict.fromkeys(
                    identifier
                    if identifier.startswith("agentorch-")
                    else f"agentorch-{identifier}"
                    for identifier in self.task_ids
                )
            )
        unknown = set(selected) - (recipes.keys() & set(cohort))
        if unknown:
            raise ValueError(f"Unknown AgentOrch tasks: {', '.join(sorted(unknown))}")
        selected = selected[: self.limit]
        if not self.overwrite:
            selected = [
                name for name in selected if not (self.output_dir / name).exists()
            ]
        if not selected:
            return 0

        self.output_dir.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".agentorch-", dir=self.output_dir) as staging:
            stage = Path(staging)
            runtime = stage / "runtime.tar.gz"
            write_archive(self.benchmark, list(RUNTIME_FILES), runtime)
            references = stage / "references"
            subprocess.run(
                [
                    sys.executable,
                    str(TEMPLATE / "tests" / "evaluate.py"),
                    "generate",
                    str(self.benchmark),
                    str(references),
                    *(recipes[name][0] for name in selected),
                ],
                cwd=stage,
                check=True,
            )
            for name in selected:
                recipe, variants = recipes[name]
                self._write_task(stage, runtime, references, name, recipe, variants)
        return len(selected)

    def _write_task(
        self,
        stage: Path,
        runtime: Path,
        references: Path,
        name: str,
        recipe: str,
        variants: list[str],
    ) -> None:
        task = stage / name
        shutil.copytree(TEMPLATE, task)
        tests = task / "tests"
        plan = references / recipe
        for prompt in ("system", "user"):
            shutil.copyfile(
                plan / f"{prompt}.txt", task / "environment" / f"{prompt}.txt"
            )
        shutil.copyfile(plan / "plan.json", task / "solution" / "plan.json")
        (tests / "task.json").write_text(
            json.dumps({"recipe": recipe, "variants": variants})
        )
        config = task / "task.toml"
        config.write_text(config.read_text().replace("{task_id}", name))
        os.link(runtime, tests / "runtime.tar.gz")
        paths = [
            Path("input/recipes") / recipe / "PUBLIC_PACKAGE.json",
            *(
                SUPPORT / group / f"{recipe}.json"
                for group in ("canonical_ir", "workflow_groundtruth", "critic")
            ),
            Path("verification/dataset/input_recipes") / recipe,
            Path("verification/groundtruth/reference_outputs") / recipe,
        ]
        write_archive(self.benchmark, paths, tests / "fixtures.tar.gz")
        destination = self.output_dir / name
        if destination.exists():
            if not self.overwrite:
                return
            shutil.rmtree(destination)
        task.rename(destination)
