"""Generate Harbor task directories from an OSWorld-V2 checkout.

The upstream task classes and assets are gated; the adapter reads them from a
local checkout the user has already populated (see README).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
TEMPLATE = HERE / "task-template"
ORACLES = HERE / "oracles"
CONTROLLER = HERE / "controller"
ORACLE_LIB = HERE / "oracle_lib"
ADAPTED_TASKS = HERE / "adapted_tasks.txt"

RELEASE = "osworld-v2.1"
CONTROLLER_IMAGE = os.environ.get("OSWORLD_V2_CONTROLLER_IMAGE", f"osworld-v2-controller:{RELEASE}")
DEFAULT_DISK_GB = 32
# For tasks whose instruction contains values generated when the task is loaded.
DYNAMIC_INSTRUCTION = ("The task for this session is in the file `/taskinfo/instruction.md`. "
                       "Read it before doing anything else.\n")

_DUMP = r"""
import json, sys
from task_loader import load_task_from_file
out = {}
for tid in sys.argv[1:]:
    t = load_task_from_file(f"evaluation_examples/task_class/task_{tid}.py")
    out[tid] = {"instruction": t.instruction, "volume_size": getattr(t, "volume_size", None)}
    if callable(getattr(t, "get_phases", None)):
        out[tid]["phases"] = [
            {k: p.get(k) for k in ("name", "instruction", "weight", "gate", "gate_min_score")}
            for p in t.get_phases()
        ]
print("@@" + json.dumps(out))
"""

_UPSTREAM_EXCLUDES = [".venv", "docker_vm_data", "cache", ".git", "*.pdf", "__pycache__",
                      "evaluation_examples/task_class", "results", "logs"]


def _default_osworld_root() -> Path:
    return Path(os.environ.get("OSWORLD_V2_ROOT", "OSWorld-V2")).resolve()


class OSWorldV2Adapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        osworld_root: Path | None = None,
        qcow2_path: Path | None = None,
        website_host_suffix: str | None = None,
    ):
        self.output_dir = Path(output_dir).resolve()
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.osworld_root = Path(osworld_root).resolve() if osworld_root else _default_osworld_root()
        default_qcow2 = os.environ.get(
            "OSWORLD_V2_QCOW2", str(self.osworld_root / "docker_vm_data" / "osworld-v2-ubuntu-x86.qcow2"))
        self.qcow2_path = Path(qcow2_path or default_qcow2).resolve()
        # Host suffix of the mocked-website deployment (upstream's WEBSITE_HOST_SUFFIX).
        self.website_host_suffix = website_host_suffix or os.environ.get("WEBSITE_HOST_SUFFIX", "")

    def run(self) -> list[Path]:
        self._check_inputs()
        ids = self.task_ids or self.available_task_ids()
        unknown = [t for t in ids if not (self.task_class_dir / f"task_{t}.py").is_file()]
        if unknown:
            raise SystemExit(f"no task class in {self.task_class_dir} for: {' '.join(unknown)}")
        if self.limit:
            ids = ids[: self.limit]
        self.output_dir.mkdir(parents=True, exist_ok=True)
        return self.generate(ids)

    def _check_inputs(self) -> None:
        """Fail with the missing piece named, before anything is written."""
        if not self.task_class_dir.is_dir():
            raise SystemExit(f"{self.task_class_dir} not found: point --osworld-root at a checkout of "
                             f"{RELEASE} with the gated task classes downloaded (see README)")
        if not self.assets_dir.is_dir():
            raise SystemExit(f"{self.assets_dir} not found: download the task assets first (see README)")
        if not self.qcow2_path.is_file():
            raise SystemExit(f"VM image {self.qcow2_path} not found: set --qcow2-path (see README)")

    @property
    def task_class_dir(self) -> Path:
        return self.osworld_root / "evaluation_examples" / "task_class"

    @property
    def assets_dir(self) -> Path:
        return self.osworld_root / "cache" / "osworld_v2_assets"

    def available_task_ids(self) -> list[str]:
        """The adapted set: tasks listed in adapted_tasks.txt that exist in the checkout.
        Exclusions and their reasons are in the README. --task-ids can name any task."""
        adapted = set(ADAPTED_TASKS.read_text().split())
        present = {p.stem.removeprefix("task_") for p in self.task_class_dir.glob("task_*.py")}
        return sorted(adapted & present)

    def load_metadata(self, task_ids: list[str]) -> dict[str, dict]:
        """Load each task class with upstream's own loader, in upstream's environment."""
        # Some tasks generate values (credentials, ids) each time the task file is loaded and
        # put them in the instruction. Load twice: where the two instructions differ, the text
        # the agent needs only exists at run time, in the controller.
        first, second = self._dump(task_ids), self._dump(task_ids)
        for tid, rec in first.items():
            rec["dynamic_instruction"] = rec["instruction"] != second[tid]["instruction"]
        return first

    def _dump(self, task_ids: list[str]) -> dict[str, dict]:
        try:
            res = subprocess.run(["uv", "run", "--frozen", "python", "-c", _DUMP, *task_ids],
                                 cwd=self.osworld_root, capture_output=True, text=True,
                                 env={**os.environ, "PYTHONPATH": str(self.osworld_root),
                                      "WEBSITE_HOST_SUFFIX": self.website_host_suffix or "unset.invalid"})
        except FileNotFoundError as exc:
            raise SystemExit("`uv` is needed to load the task classes in the checkout's environment") from exc
        line = next((l for l in res.stdout.splitlines() if l.startswith("@@")), None)
        if res.returncode != 0 or line is None:
            raise RuntimeError(f"could not load task classes:\n{res.stderr[-2000:]}")
        return json.loads(line[2:])

    def build_controller_image(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ctx = Path(tmp)
            cmd = ["rsync", "-a"]
            for pat in _UPSTREAM_EXCLUDES:
                cmd += ["--exclude", pat]
            subprocess.run(cmd + [f"{self.osworld_root}/", str(ctx / "osworld/")], check=True)
            for name in ("Dockerfile", "daemon.py", "checked_setup.py"):
                shutil.copy(CONTROLLER / name, ctx / name)
            subprocess.run(["docker", "build", "-t", CONTROLLER_IMAGE, str(ctx)], check=True)

    def generate(self, task_ids: list[str]) -> list[Path]:
        meta = self.load_metadata(task_ids)
        return [self._generate_one(tid, meta[tid]) for tid in task_ids]

    def _generate_one(self, tid: str, meta: dict) -> Path:
        out = self.output_dir / f"osworld-v2__{tid}"
        if out.exists():
            if not self.overwrite:
                return out
            shutil.rmtree(out)
        shutil.copytree(TEMPLATE, out)

        disk = meta["volume_size"] or DEFAULT_DISK_GB
        values = {
            "task_id": tid,
            "task_file": f"task_{tid}.py",
            "controller_image": CONTROLLER_IMAGE,
            "disk_size": disk,
            "qcow2_path": str(self.qcow2_path),
            "health_retries": 360,
            "website_host_suffix": self.website_host_suffix,
            "build_timeout": 5400.0,
            "instruction": (DYNAMIC_INSTRUCTION if meta.get("dynamic_instruction")
                            else meta["instruction"].rstrip() + "\n"),
        }
        for rel in ["task.toml", "instruction.md", "environment/docker-compose.yaml",
                    "environment/controller/Dockerfile"]:
            p = out / rel
            p.write_text(self._fill(p.read_text(), values))

        ctl = out / "environment" / "controller"
        # The task class plus the shared modules task classes import from the same package.
        (ctl / "task").mkdir()
        for src in [self.task_class_dir / f"task_{tid}.py",
                    *(p for p in self.task_class_dir.glob("*.py") if not p.name.startswith("task_"))]:
            shutil.copy(src, ctl / "task" / src.name)
        (ctl / "assets").mkdir()
        # A task's files are under assets/task_<id>/. Copy any other asset folder the task
        # class passes to upstream's asset() as well.
        task_source = (self.task_class_dir / f"task_{tid}.py").read_text()
        named = re.findall(r"""asset\(\s*f?["'](task_\d{3}\w*)""", task_source)
        for name in sorted({f"task_{tid}", *named}):
            if (self.assets_dir / name).is_dir():
                shutil.copytree(self.assets_dir / name, ctl / "assets" / name)

        if meta.get("phases"):
            self._write_steps(tid, out, meta["phases"], values)
        else:
            self._write_oracle(ORACLES, tid, out / "solution")
        return out

    @staticmethod
    def _fill(text: str, values: dict) -> str:
        for k, v in values.items():
            text = text.replace("{" + k + "}", str(v))
        return text

    def _write_steps(self, tid: str, out: Path, phases: list[dict], values: dict) -> None:
        """A multi-phase task becomes one step per phase. Each step's reward is upstream's
        running total of phase scores, so the last executed step carries the task's score,
        and a step's `min_reward` reproduces upstream's gate on that phase."""
        (out / "instruction.md").unlink()
        shutil.rmtree(out / "solution")
        toml = (out / "task.toml").read_text()
        toml = toml.replace('version = "1.0"\n', 'version = "1.0"\nmulti_step_reward_strategy = "final"\n', 1)
        reached = 0.0
        for n, phase in enumerate(phases, start=1):
            gate, weight = phase.get("gate_min_score"), phase.get("weight")
            if phase.get("gate") or (gate is not None and gate != weight):
                raise NotImplementedError(
                    f"task {tid} phase {n}: only gates equal to the phase's full weight can be "
                    "expressed as a threshold on the running total")
            step = out / "steps" / f"phase-{n}"
            step.mkdir(parents=True)
            (step / "instruction.md").write_text(self._fill(
                (TEMPLATE / "instruction.md").read_text(),
                {**values, "instruction": phase["instruction"].rstrip() + "\n"}))
            self._write_oracle(ORACLES / tid, f"phase-{n}", step / "solution")
            toml += f'\n[[steps]]\nname = "phase-{n}"\n'
            if gate is not None:
                reached = round(reached + gate, 4)
                toml += f"min_reward = {reached}\n"
        (out / "task.toml").write_text(toml)

    def _asset(self, rel: str) -> Path:
        path = self.assets_dir / rel
        if not path.is_file():
            raise FileNotFoundError(f"asset {rel} is missing from {self.assets_dir}; download the task assets again")
        return path

    def _write_oracle(self, oracles: Path, name: str, sol: Path) -> None:
        # Two oracle forms live in oracles/ (for a multi-phase task, in oracles/<id>/, one per phase):
        #   <name>.json  gold files from the assets, uploaded to the paths the scorer reads;
        #   <name>/      a scripted oracle: solve.sh plus its files, and an optional
        #                assets.txt naming asset files to copy into solution/files/.
        sol.mkdir(exist_ok=True)
        script_dir = oracles / name
        if script_dir.is_dir():
            shutil.copytree(script_dir, sol, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("assets.txt", "__pycache__"))
            shutil.copy(ORACLE_LIB / "vm.py", sol / "vm.py")
            wanted = script_dir / "assets.txt"
            if wanted.exists():
                (sol / "files").mkdir(exist_ok=True)
                for rel in wanted.read_text().split():
                    shutil.copy(self._asset(rel), sol / "files" / Path(rel).name)
            (sol / "solve.sh").chmod(0o755)
            return
        spec_path = oracles / f"{name}.json"
        lines = ["#!/bin/bash", "set -euo pipefail", 'here="$(cd "$(dirname "$0")" && pwd)"']
        if not spec_path.exists():
            lines += ['echo "no oracle defined for this task" >&2', "exit 1"]
        else:
            spec = json.loads(spec_path.read_text())
            (sol / "files").mkdir()
            for i, up in enumerate(spec.get("uploads", [])):
                fname = f"{i:02d}_{Path(up['asset']).name}"
                shutil.copy(self._asset(up["asset"]), sol / "files" / fname)
                lines.append(
                    f"curl -sf -F 'file_path={up['vm_path']}' -F \"file_data=@${{here}}/files/{fname}\" "
                    "http://vm:5000/setup/upload"
                )
        script = sol / "solve.sh"
        script.write_text("\n".join(lines) + "\n")
        script.chmod(0o755)
