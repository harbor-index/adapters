"""Package the upstream v1.2 builder's tasks without its host-local images."""

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path

import tomli_w

TEMPLATE = Path(__file__).with_name("task-template")
RUNTIME_IMAGES = {
    "agent": "localhost/blenderfacebench-runtime/agent:5.2.1",
    "codex": "localhost/blenderfacebench-runtime/agent:5.2.1-codex-0.162.1",
    "verifier": "localhost/blenderfacebench-runtime/verifier:5.2.1",
}
SOURCE_COMMIT = "20d8db469da1b7aff4e9f3b5854f3c92da025d8a"
SOURCE_SHA256 = "05dcc0005f97f11eab39a72d17a555bf94ad455bd826b41711d2d0629e8f3df3"
DATA_COMMIT = "2cb931214415061ad61e97ff53bd359b3a6c7e2a"
MANIFEST_SHA256 = "7fbdb87ae7b7dbd690daccdf960e02613f8b6a5fdacc373b44fadecca64e0578"
# Explicit v1.2 release scope. Do not expand it based on a user's existing cache.
SUPPORTED_IDS = frozenset(
    f"{domain}_{index:03d}"
    for domain, size in (("ict", 100), ("flame", 10), ("mpfb", 10))
    for index in range(size)
)
# Regenerated with USC-ICT/ICT-FaceKit@da5f95a607f5e6b37755b38d3385d7f2853732e5.
INIT_MANIFEST_SHA256 = (
    "78fda2aedf6a48cf5d54b44f4cbd25638b58eb4d9f37fbdf78fb687b1d838d70"
)
INIT_SCRIPTS_SHA256 = "0d17647a867857d3e13d29a9b426a11ffcb65f6577879590db79fa3d76f725d2"
RUNTIME = (
    "blenderfacebench/surface.py",
    "blenderfacebench/blender/worker.py",
    "images/blender/tools/jobs.py",
    "images/blender/tools/bench_preview.py",
)
SCORER = (
    "blenderfacebench/__init__.py",
    "blenderfacebench/geometry.py",
    "blenderfacebench/nearest.py",
    "blenderfacebench/surface.py",
    "blenderfacebench/blender/__init__.py",
    "blenderfacebench/blender/snapshot.py",
    "blenderfacebench/blender/passes.py",
)
# One identity from each consecutive block of ten in the paper's ICT100 cohort.
PARITY_IDS = tuple(f"ict_{i:03d}" for i in range(0, 100, 10))


def task_dockerfiles(split: str, prebuilt_runtime: bool) -> tuple[str, str]:
    """Keep Codex in the parity agent only, before any task-specific layers."""
    common = (TEMPLATE / "environment/Dockerfile").read_text()
    scoring = (TEMPLATE / "tests/Dockerfile").read_text()
    boundary = common.index("COPY runtime/")
    base, tools = common[:boundary], common[boundary:]
    if prebuilt_runtime:
        role = "codex" if split == "parity" else "agent"
        agent = f"FROM {RUNTIME_IMAGES[role]}\n{tools}"
        verifier = f"FROM {RUNTIME_IMAGES['verifier']}\n{tools}"
        scoring = scoring[scoring.index("COPY blenderfacebench/") :]
    else:
        if split == "parity":
            base += (TEMPLATE / "environment/codex.Dockerfile").read_text()
        agent = base + tools
        verifier = common
    # Mirror the files uploaded by the upstream builder. The runtime has already
    # been installed under /opt/bfb; do not expose the build recipe in /app.
    agent += "\nCOPY task.json /app/task.json\nCOPY reference/ /app/reference/\n"
    if split in {"easy", "parity"}:
        agent += "COPY submission/solution.py /app/submission/solution.py\n"
    return agent, verifier + scoring


def check_digest(path: Path, expected: str) -> None:
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError(f"Unexpected SHA256 for {path}; check the pinned revision")


def check_initialization(root: Path, ids: list[str]) -> None:
    # Pin provenance and all 120 supported entries, independent of key order or
    # whether the local manifest also lists out-of-scope identities.
    manifest = json.loads((root / "manifest.json").read_text())
    entries = manifest.get("samples", {})
    if not SUPPORTED_IDS.issubset(entries) or not SUPPORTED_IDS.issuperset(ids):
        raise ValueError("Expected all 120 supported identities in init manifest.json")
    samples = {name: entries[name] for name in SUPPORTED_IDS}
    manifest["samples"] = samples
    canonical = json.dumps(manifest, sort_keys=True).encode()
    if hashlib.sha256(canonical).hexdigest() != INIT_MANIFEST_SHA256:
        raise ValueError("Unexpected SHA256 for initialization manifest.json")
    for sample in ids:
        check_digest(root / sample / "init_mesh.npz", samples[sample]["sha256"])
    # Upstream hashes meshes only, so pin the executable scripts separately.
    digest = hashlib.sha256()
    for sample in sorted(SUPPORTED_IDS):
        with (root / sample / "init_solution.py").open("rb") as stream:
            digest.update(hashlib.file_digest(stream, "sha256").digest())
    if digest.hexdigest() != INIT_SCRIPTS_SHA256:
        raise ValueError(
            "Unexpected initialization scripts; rebuild the pinned 120-identity mean-face set"
        )


def check_source(repo: Path) -> None:
    # Hash the exact files consumed, so a source archive works without Git metadata.
    paths = {*RUNTIME, *SCORER, "scripts/build_tasks.py", "images/verifier/grade.py"}
    digest = hashlib.sha256()
    for path in sorted(paths):
        digest.update(hashlib.sha256((repo / path).read_bytes()).digest())
    if digest.hexdigest() != SOURCE_SHA256:
        raise ValueError(f"Unexpected benchmark sources; use commit {SOURCE_COMMIT}")


def select_ids(
    available: list[str], split: str, task_ids: list[str] | None, limit: int | None
) -> list[str]:
    if split not in ("default", "easy", "parity"):
        raise ValueError(f"Unknown split: {split}")
    if limit is not None and limit < 1:
        raise ValueError("--limit must be positive")
    allowed = (
        PARITY_IDS
        if split == "parity"
        else [s for s in available if s in SUPPORTED_IDS]
    )
    if task_ids:
        ids = [name.removeprefix("easy-").replace("-", "_") for name in task_ids]
        if split == "default" and any(name.startswith("easy-") for name in task_ids):
            raise ValueError("Use --split easy for easy tasks")
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate task IDs")
        if not SUPPORTED_IDS.issuperset(ids):
            raise ValueError("Only ICT, FLAME and MPFB v1.2 tasks are supported")
        unknown = set(ids) - set(allowed)
        if unknown:
            raise ValueError(f"Unknown tasks in {split}: {sorted(unknown)}")
    else:
        ids = list(allowed)
    ids = ids[:limit]
    if not ids or not set(ids).issubset(available):
        raise ValueError(
            "Missing data for the requested split; fetch it with --with-private"
        )
    return ids


@dataclass
class BlenderFaceBenchAdapter:
    output_dir: Path
    repo_path: Path
    data: Path | None = None
    init_dir: Path | None = None
    split: str = "default"
    limit: int | None = None
    overwrite: bool = False
    task_ids: list[str] | None = None
    prebuilt_runtime: bool = False

    def _inputs(self, data: Path) -> list[str]:
        hub = json.loads((data / "hub.json").read_text())
        if not hub.get("private") or hub["commit"] != DATA_COMMIT:
            raise ValueError(
                "Fetch VectorZhao/BlenderFaceBench v1.2 with --with-private"
            )
        manifest = data / ".hub" / DATA_COMMIT / "manifest.json"
        check_digest(manifest, MANIFEST_SHA256)
        samples = json.loads(manifest.read_text())["samples"]
        if not set(hub["samples"]).issubset(samples) or len(set(hub["samples"])) != len(
            hub["samples"]
        ):
            raise ValueError("Unexpected IDs in hub.json")
        ids = select_ids(hub["samples"], self.split, self.task_ids, self.limit)
        for sample in ids:
            for rel, digest in samples[sample]["files"].items():
                part, path = rel.split("/", 1)
                if part == "public" or rel in {
                    "private/gt.json",
                    "private/gt.blend",
                    "private/evaluation_mesh.npz",
                }:
                    check_digest(data / part / sample / path, digest)
        return ids

    def _package(self, task: Path, name: str) -> None:
        config = tomllib.loads((task / "task.toml").read_text())
        template = tomllib.loads((TEMPLATE / "task.toml").read_text())
        config.pop("schema_version")
        config["environment"].pop("docker_image")
        fields = template.pop("task")
        fields["name"] = fields["name"].format(task_id=name)
        config["task"].update(fields)
        config["metadata"].update(
            split="default" if self.split == "default" else "easy", difficulty="hard"
        )
        (task / "task.toml").write_text(tomli_w.dumps({**template, **config}))

        # Keep the exact camera-specific prompt (including the easy suffix) and
        # launcher emitted by the pinned builder. Never package the mesh itself
        # in the public solution template.
        prompt = (task / "instruction.md").read_text()
        rendered = (
            (TEMPLATE / "instruction.md")
            .read_text()
            .format(upstream_instruction=prompt.removesuffix("\n"))
        )
        if rendered != prompt:
            raise ValueError(
                f"Instruction template changes the upstream prompt: {name}"
            )
        launcher = Path("solution/solve.sh")
        if (task / launcher).read_bytes() != (TEMPLATE / launcher).read_bytes():
            raise ValueError(f"Oracle launcher differs from upstream: {name}")

        # Use explicit allowlists: never copy a checkout, a cache or GT into the agent.
        agent, tests = task / "environment", task / "tests"
        agent_file, verifier_file = task_dockerfiles(self.split, self.prebuilt_runtime)
        for context in (agent, tests):
            runtime = context / "runtime"
            runtime.mkdir()
            for path in RUNTIME:
                source = self.repo_path / path
                shutil.copyfile(source, runtime / source.name)
            shutil.copyfile(self.repo_path / "LICENSE", runtime / "LICENSE")
        (agent / "Dockerfile").write_text(agent_file)
        for module in SCORER:
            dest = tests / module
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.repo_path / module, dest)
        shutil.copyfile(self.repo_path / "images/verifier/grade.py", tests / "grade.py")
        (tests / "Dockerfile").write_text(verifier_file)
        shutil.copyfile(
            Path(__file__).with_name("validation.py"), tests / "validation.py"
        )
        wrapper = (TEMPLATE / "tests/test.sh").read_text()
        (tests / "test.sh").write_text(
            wrapper.replace("@SPLIT@", config["metadata"]["split"])
        )

    def run(self) -> None:
        builder = self.repo_path / "scripts/build_tasks.py"
        check_source(self.repo_path)
        data = self.data or self.repo_path / "data"
        ids = self._inputs(data)
        prefix = "" if self.split == "default" else "easy-"
        targets = {s: self.output_dir / (prefix + s.replace("_", "-")) for s in ids}
        self.output_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        # --overwrite replaces matching tasks only. Never silently leave legacy
        # FaceScape tasks in a directory that a user might publish as a whole.
        for path in self.output_dir.iterdir():
            if path.name.removeprefix("easy-").replace("-", "_").startswith("fs_pub_"):
                raise ValueError(
                    "Legacy FaceScape output detected; use a fresh --output-dir"
                )
        for target in targets.values():
            if target.is_symlink():
                raise ValueError(f"Refusing to replace symlink: {target}")
            if target.exists():
                if not self.overwrite:
                    raise FileExistsError(
                        f"{target} exists; pass --overwrite to regenerate"
                    )
                old = tomllib.loads((target / "task.toml").read_text())
                if old["task"]["name"] != f"blenderfacebench/{target.name}":
                    raise ValueError(f"Not a matching BlenderFaceBench task: {target}")

        # The upstream builder removes existing directories. Only give it fresh staging
        # space; publish tasks after every requested sample was built and packaged.
        with tempfile.TemporaryDirectory(dir=self.output_dir) as tmp:
            stage = Path(tmp)
            cmd = [
                sys.executable,
                "-I",
                str(builder),
                "--data",
                str(data),
                "--out",
                tmp,
                "--samples",
                *ids,
            ]
            if prefix:
                init = self.init_dir or self.repo_path / "init-mean-face"
                check_initialization(init, ids)
                cmd.extend(["--init-dir", str(init)])
            try:
                subprocess.run(cmd, check=True)
            except subprocess.CalledProcessError as exc:
                raise ValueError(
                    "Original task builder failed; see its output above"
                ) from exc
            for sample, target in targets.items():
                self._package(stage / sample, target.name)
            for sample, target in targets.items():
                new = stage / sample
                new.chmod(0o700)
                backup = stage / f"previous-{sample}"
                if target.exists():
                    if not self.overwrite:
                        raise FileExistsError(target)
                    target.rename(backup)
                try:
                    new.rename(target)
                except OSError:
                    if backup.exists():
                        backup.rename(target)
                    raise
        print(f"Generated {len(ids)} private {self.split} tasks in {self.output_dir}")
