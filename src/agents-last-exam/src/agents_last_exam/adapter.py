"""Export the two Windows KiCad tasks from Agents' Last Exam v1.1."""

import hashlib
import json
import re
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from string import Template
from tempfile import TemporaryDirectory
from urllib.parse import quote
from urllib.request import urlopen

PACKAGE = Path(__file__).parent
TEMPLATE = PACKAGE / "task-template"
SOURCES = json.loads((PACKAGE / "sources.json").read_text(encoding="utf-8"))
CODE = f"https://raw.githubusercontent.com/rdi-berkeley/agents-last-exam/{SOURCES['revision']}/tasks"
DATA = (
    "https://huggingface.co/datasets/agents-last-exam/agents-last-exam-data"
    f"/resolve/{SOURCES['data_revision']}/tasks"
)
PCB = "engineering/pcb_layout_kicad_1"
NAV = "engineering/kicad_navswitch_library_integration_release_002"
ROOT = PureWindowsPath("C:/ale")


def fetch(base: str, files: dict[str, str], dest: Path) -> None:
    """Copy only pinned, public files. Verify the Python sources before import."""
    for name, digest in files.items():
        with urlopen(f"{base}/{quote(name)}", timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"SHA-256 mismatch for {name}")
        path = dest / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def render(folder: Path, name: str, **values: str) -> None:
    text = Template((TEMPLATE / name).read_text(encoding="utf-8")).substitute(values)
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        text, encoding="utf-8", newline="\r\n" if name.endswith(".bat") else "\n"
    )


@dataclass
class AgentsLastExamAdapter:
    output_dir: Path
    task_ids: list[str] | None = None
    limit: int | None = None
    overwrite: bool = False
    image: str | None = None
    container_base: str | None = None
    reference_dir: Path | None = None
    oracle_dir: Path | None = None

    def run(self) -> list[Path]:
        ids = self.task_ids or ([PCB, NAV] if self.reference_dir else [PCB])
        if len(set(ids)) != len(ids) or not set(ids) <= SOURCES["tasks"].keys():
            raise ValueError("Expected unique, supported ALE task IDs")
        if self.limit is not None and self.limit < 1:
            raise ValueError("--limit must be positive")
        if self.container_base and not re.fullmatch(
            r"[a-zA-Z0-9._:/@-]+", self.container_base
        ):
            raise ValueError("Invalid Windows container base image")
        self.output_dir.mkdir(parents=True, exist_ok=True)
        return [self._convert(task_id) for task_id in ids[: self.limit]]

    def _convert(self, task_id: str) -> Path:
        slug = "ale-" + task_id.replace("/", "-").replace("_", "-")
        target = self.output_dir / slug
        if target.is_symlink():
            raise ValueError(f"Refusing to replace symlink: {target}")
        if target.exists():
            if not self.overwrite:
                raise FileExistsError(f"{target} exists; use --overwrite to regenerate")
            existing = tomllib.loads((target / "task.toml").read_text(encoding="utf-8"))
            if existing.get("metadata", {}).get("ale_task") != task_id:
                raise ValueError(f"Not an export of {task_id}: {target}")

        # Don't destroy an earlier export on a bad reference path or failed download.
        with TemporaryDirectory(dir=self.output_dir) as tmp:
            folder = Path(tmp) / slug
            self._stage(folder, task_id, slug)
            if target.exists():
                shutil.rmtree(target)
            folder.rename(target)
        return target

    def _stage(self, folder: Path, task_id: str, slug: str) -> None:
        spec = SOURCES["tasks"][task_id]
        tests = folder / "tests"
        source = tests / "tasks" / task_id
        workdir = ROOT / task_id / "base"

        # Harbor sends tests/ only to the verifier. Never fetch gated references
        # or put them in the guest image, prompt, or agent-visible environment.
        for name in spec["references"]:
            if not self.reference_dir:
                raise ValueError(
                    f"{task_id} requires an approved local --reference-dir"
                )
            src = self.reference_dir / name
            if (
                self.reference_dir.resolve() not in src.resolve().parents
                or src.is_symlink()
            ):
                raise ValueError(f"Invalid verifier file: {src}")
            if not src.is_file() or not src.stat().st_size:
                raise ValueError(f"Missing verifier file: {src}")
            dest = tests / "reference" / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)

        fetch(CODE, SOURCES["common"], tests / "tasks")
        fetch(f"{CODE}/{task_id}", spec["code"], source)
        fetch(f"{DATA}/{task_id}/base", spec["inputs"], folder / "environment")
        card = json.loads((source / "task_card.json").read_text(encoding="utf-8"))
        if card["taskId"] != task_id:
            raise ValueError(f"Unexpected task ID: {card['taskId']}")

        case = {
            "name": source.name,
            "root": str(ROOT),
            "references": spec["references"],
        }
        (tests / "case.json").write_text(json.dumps(case, indent=2), encoding="utf-8")
        shutil.copyfile(TEMPLATE / "tests/verify.py", tests / "verify.py")
        render(folder, "tests/test.bat")

        render(folder, "environment/preflight.py")
        # The shorter task_card prompt omits some constraints and deliverables.
        # Use load() in a clean process, just as the generated verifier does.
        instruction = subprocess.check_output(
            [sys.executable, "-I", "-B", "-S", "verify.py", "--instruction"],
            cwd=tests,
        ).decode("utf-8")
        render(folder, "instruction.md", instruction=instruction.rstrip("\r\n"))

        image = self.image or card["vm"]["snapshot"]
        image_config = f"docker_image = {json.dumps(image, ensure_ascii=False)}"
        if self.container_base:
            # Harbor uploads environment/ to prebuilt VMs only when no Dockerfile exists.
            image_config = ""
            render(
                folder,
                "environment/Dockerfile",
                base=self.container_base,
                workdir=workdir.as_posix(),
            )
        render(
            folder,
            "task.toml",
            slug=slug,
            task_id=task_id,
            workdir=workdir.as_posix(),
            timeout=str(card["vm"]["timeout"]),
            image_config=image_config,
            revision=SOURCES["revision"],
            data_revision=SOURCES["data_revision"],
        )

        if self.oracle_dir:
            oracle = self.oracle_dir / task_id / "base/output"
            if not oracle.is_dir() or not any(p.is_file() for p in oracle.rglob("*")):
                raise ValueError(
                    f"Expected an independently prepared solution under {oracle}"
                )
            if oracle.is_symlink() or any(p.is_symlink() for p in oracle.rglob("*")):
                raise ValueError(f"Solution must not contain symlinks: {oracle}")
            shutil.copytree(oracle, folder / "solution/output")
            render(folder, "solution/solve.bat", output=str(workdir / "output"))
