"""Export the two Windows KiCad tasks from Agents' Last Exam v1.1."""

import hashlib
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
from dataclasses import dataclass
from functools import cache, lru_cache
from pathlib import Path, PureWindowsPath
from string import Template
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import urlopen

from .provenance import verify_reference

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


@cache
def _code_archive() -> dict[str, bytes]:
    """One streaming GitHub fallback per process, without REST credentials or quotas."""
    revision = SOURCES["revision"]
    url = f"https://codeload.github.com/rdi-berkeley/agents-last-exam/tar.gz/{revision}"
    prefix = f"agents-last-exam-{revision}/tasks/"
    wanted = set(SOURCES["common"])
    for task_id, spec in SOURCES["tasks"].items():
        wanted.update(f"{task_id}/{name}" for name in spec["code"])

    # Never unpack a repository onto the host. Retain only small allowlisted
    # source files; the same SHA-256 check applies to both download paths.
    files = {}
    with (
        urlopen(url, timeout=60) as stream,
        tarfile.open(fileobj=stream, mode="r|gz") as archive,
    ):
        for member in archive:
            if not member.name.startswith(prefix):
                continue
            name = member.name[len(prefix) :]
            if name not in wanted:
                continue
            if not member.isreg() or not 0 < member.size <= 1 << 20:
                raise ValueError(f"Unexpected archive member: {name}")
            with archive.extractfile(member) as entry:
                files[name] = entry.read()
            wanted.remove(name)
            if not wanted:
                break
    return files


@lru_cache(maxsize=32)
def _public_file(url: str, digest: str) -> bytes:
    try:
        with urlopen(url, timeout=60) as response:
            data = response.read()
    except HTTPError as exc:
        if not url.startswith(CODE + "/") or exc.code not in {502, 503, 504}:
            raise
        name = url.removeprefix(CODE + "/")
        try:
            data = _code_archive()[name]
        except KeyError as error:
            raise ValueError(f"Missing pinned ALE source: {name}") from error
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"SHA-256 mismatch for {url}")
    return data


def fetch(base: str, files: dict[str, str], dest: Path) -> None:
    """Copy only pinned, public files. Verify the Python sources before import."""
    for name, digest in files.items():
        data = _public_file(f"{base}/{quote(name)}", digest)
        path = dest / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def render(
    folder: Path, name: str, *, target: str | None = None, **values: str
) -> None:
    text = Template((TEMPLATE / name).read_text(encoding="utf-8")).substitute(values)
    path = folder / (target or name)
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
        selected = ids[: self.limit]
        # Validate the whole local selection before making network requests or
        # replacing an earlier export of the first task.
        for task_id in selected:
            self._validate_inputs(task_id)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        return [self._convert(task_id) for task_id in selected]

    def _validate_inputs(self, task_id: str) -> None:
        if self.oracle_dir:
            base = self.oracle_dir / task_id / "base/output"
            if not base.is_dir() or not any(p.is_file() for p in base.rglob("*")):
                raise ValueError(
                    f"Expected an independently prepared solution under {base}"
                )
            if (
                not base.resolve().is_relative_to(self.oracle_dir.resolve())
                or base.is_symlink()
                or any(p.is_symlink() for p in base.rglob("*"))
            ):
                raise ValueError(f"Solution must not contain symlinks: {base}")

        references = SOURCES["tasks"][task_id]["references"]
        if references:
            if not self.reference_dir:
                raise ValueError(
                    f"{task_id} requires an approved local --reference-dir"
                )
            for name, digest in references.items():
                verify_reference(self.reference_dir, name, digest)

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
        if self.reference_dir:
            for name in spec["references"]:
                dest = tests / "reference" / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(self.reference_dir / name, dest)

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
        shutil.copyfile(PACKAGE / "provenance.py", tests / "provenance.py")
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
        # A VM ID is not a Docker image. The alternate Windows CLI recipe
        # accepts a prepared KiCad base from the operator at build time.
        base = "ARG KICAD_BASE\nFROM ${KICAD_BASE}"
        if self.container_base:
            image_config = ""
            base = f"FROM {self.container_base}"
        render(folder, "environment/Dockerfile", base=base, workdir=workdir.as_posix())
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
            shutil.copytree(
                self.oracle_dir / task_id / "base/output", folder / "solution/output"
            )
            render(
                folder,
                "solution/replay.bat",
                target="solution/solve.bat",
                output=str(workdir / "output"),
            )
        elif task_id == PCB:
            render(folder, "solution/solve.bat", workdir=str(workdir))
            generator = "solution/build_mini_encabulator.py"
            shutil.copyfile(TEMPLATE / generator, folder / generator)
