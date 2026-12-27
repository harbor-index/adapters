"""Generate Harbor tasks from TestSuiteBench (eth-sri/testsuitebench).

Each TestSuiteBench task pairs the specification of a real CLI tool (taken from
ProgramBench) with its reference executable and a set of mutants. The agent
writes a test suite from the specification alone; the suite is scored by its
mutation score (fraction of mutants killed by tests that pass on the reference
executable).

Inputs, all pinned:

* the upstream GitHub repository (specifications, skipped-test and
  skipped-mutant lists, ProgramBench task metadata, per-task runtime deps);
* ``eth-sri/tsb-mutants`` (mutant manifests; mutant binaries are baked into
  the verifier image at build time);
* ``eth-sri/tsb-reference_tests`` (reference suite, bundled into
  ``solution/`` for the oracle);
* ``eth-sri/tsb-reference_impl`` (reference executable, baked into the
  verifier image at build time).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import subprocess
import tarfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import yaml

log = logging.getLogger(__name__)

UPSTREAM_REPO_URL = "https://github.com/eth-sri/testsuitebench.git"
UPSTREAM_COMMIT = "583d2eb1ffa19f3aa0c04b7455fd13d846b4c8d9"

HF_MUTANTS_REPO = "eth-sri/tsb-mutants"
HF_MUTANTS_REVISION = "5224e73a86c0ab9b17a1190417149687526957dc"
HF_REFERENCE_TESTS_REPO = "eth-sri/tsb-reference_tests"
HF_REFERENCE_TESTS_REVISION = "a56e9b3d392f4ab614a828cff8dae3f864e40316"
HF_REFERENCE_IMPL_REPO = "eth-sri/tsb-reference_impl"
HF_REFERENCE_IMPL_REVISION = "d663754bebabc5f49b27804435582e9de73412ff"

DOCKER_ORG = "programbench"
CLEANROOM_TAG = "task_cleanroom"

# Upstream evaluation settings (scripts/eval/run_agents.sh, *_eval.sh,
# programbench/constants.py at UPSTREAM_COMMIT).
AGENT_TIMEOUT_SEC = 21600  # default_test_timeout
RUN_TIMEOUT_SEC = 3600  # per executable under test ("run_tests" step)
SUBPROCESS_TIMEOUT_SEC = 300  # PROGRAMBENCH_SUBPROCESS_TIMEOUT
REFERENCE_TRIALS = 3  # --reference-trials 3
DOCKER_CPUS = 2  # --docker-cpus 2

DEFAULT_ALLOWED_HOSTS = ["api.anthropic.com", "api.openai.com"]
SUPPORT_RESERVED_NAMES = {"build.sh", "compile.sh", "executable", "executable_cov", "executable_nocov", "run.sh"}

TEMPLATE_DIR = Path(__file__).parent / "task-template"
PARITY_IDS_FILE = Path(__file__).parent / "parity_task_ids.txt"


def harbor_task_id(instance_id: str) -> str:
    """Stable, registry-safe task name (same scheme as the programbench adapter)."""
    return instance_id.lower().replace("__", "--")


def cleanroom_image(instance_id: str) -> str:
    return f"{DOCKER_ORG}/{instance_id.replace('__', '_1776_')}:{CLEANROOM_TAG}"


def test_function_name(name: str) -> str:
    return re.split(r"\[| \(", name, maxsplit=1)[0].partition("@")[0]


def hf_url(repo: str, revision: str, path: str) -> str:
    return f"https://huggingface.co/datasets/{repo}/resolve/{revision}/{urllib.request.quote(path)}"


def download(url: str, dest: Path, *, attempts: int = 5) -> Path:
    if dest.is_file():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    last: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            tmp = dest.with_name(dest.name + ".part")
            with urllib.request.urlopen(url, timeout=300) as response, tmp.open("wb") as out:
                shutil.copyfileobj(response, out, length=1024 * 1024)
            tmp.replace(dest)
            return dest
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            last = exc
            time.sleep(min(30, 2**attempt))
    raise RuntimeError(f"Download failed: {url}: {last}")


@dataclass
class TaskSource:
    instance_id: str
    repository: str
    commit: str
    language: str
    difficulty: str
    spec_path: Path
    skipped_mutants: list[str]
    ignored_tests: list[str]
    oracle_branches: list[str]
    eval_deps: Path | None


class TestSuiteBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        *,
        split: str = "full",
        upstream_root: Path | None = None,
        cache_dir: Path | None = None,
        bundle_oracle: bool = True,
        allowed_hosts: list[str] | None = None,
        agent_timeout_sec: int = AGENT_TIMEOUT_SEC,
        verifier_timeout_sec: int = 14400,
        cpus: int = DOCKER_CPUS,
        memory_mb: int = 16384,
        storage_mb: int = 30720,
        **kwargs,
    ):
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.split = split
        self.cache_dir = Path(cache_dir or Path.home() / ".cache" / "harbor-testsuitebench")
        self.upstream_root = Path(upstream_root) if upstream_root else None
        self.bundle_oracle = bundle_oracle
        self.allowed_hosts = allowed_hosts or DEFAULT_ALLOWED_HOSTS
        self.agent_timeout_sec = agent_timeout_sec
        self.verifier_timeout_sec = verifier_timeout_sec
        self.cpus = cpus
        self.memory_mb = memory_mb
        self.storage_mb = storage_mb

    # ------------------------------------------------------------------ inputs

    def _upstream(self) -> Path:
        if self.upstream_root is not None:
            return self.upstream_root
        root = self.cache_dir / f"testsuitebench-{UPSTREAM_COMMIT[:12]}"
        if not (root / "ground_truth" / "spec").is_dir():
            root.parent.mkdir(parents=True, exist_ok=True)
            if root.exists():
                shutil.rmtree(root)
            subprocess.run(["git", "clone", "--quiet", UPSTREAM_REPO_URL, str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "checkout", "--quiet", UPSTREAM_COMMIT], check=True)
        self.upstream_root = root
        return root

    def _all_instance_ids(self) -> list[str]:
        spec_root = self._upstream() / "ground_truth" / "spec"
        return sorted(p.name for p in spec_root.iterdir() if (p / "spec.md").is_file())

    def _selected_instance_ids(self) -> list[str]:
        ids = self._all_instance_ids()
        if self.split == "parity":
            parity = [line.strip() for line in PARITY_IDS_FILE.read_text().splitlines() if line.strip()]
            missing = sorted(set(parity) - set(ids))
            if missing:
                raise ValueError(f"Parity task ids not in upstream: {missing}")
            ids = parity
        if self.task_ids:
            wanted = {t.strip() for t in self.task_ids}
            by_name = {harbor_task_id(i): i for i in ids}
            resolved = [i for i in ids if i in wanted or harbor_task_id(i) in wanted]
            unknown = wanted - set(resolved) - {harbor_task_id(i) for i in resolved}
            if unknown:
                raise ValueError(f"Unknown task ids: {sorted(unknown)} (known e.g. {list(by_name)[:3]})")
            ids = resolved
        if self.limit is not None:
            ids = ids[: self.limit]
        return ids

    def _load_source(self, instance_id: str) -> TaskSource:
        root = self._upstream()
        task_dir = root / "src" / "programbench" / "data" / "tasks" / instance_id
        meta = yaml.safe_load((task_dir / "task.yaml").read_text())
        tests_meta = json.loads((task_dir / "tests.json").read_text())

        skipped_mutants_doc = json.loads((root / "ground_truth" / "skipped-mutants" / f"{instance_id}.json").read_text())
        if skipped_mutants_doc.get("instance_id") != instance_id:
            raise ValueError(f"skipped-mutants list mismatch for {instance_id}")
        skipped_mutants = sorted({item["id"] for item in skipped_mutants_doc.get("skipped_mutants", [])})

        # Same union upstream evaluates with: canonical ignored tests from the
        # ProgramBench task metadata plus ground_truth/skipped-tests.
        ignored: set[str] = set()
        oracle_branches: list[str] = []
        for branch, info in sorted((tests_meta.get("branches") or {}).items()):
            if info.get("ignored"):
                ignored.update(f"{branch}/{test_function_name(str(n))}" for n in info.get("tests") or [])
            else:
                oracle_branches.append(branch)
            ignored.update(f"{branch}/{test_function_name(str(i['name']))}" for i in info.get("ignored_tests") or [])
        skipped_tests_path = root / "ground_truth" / "skipped-tests" / f"{instance_id}.json"
        if skipped_tests_path.is_file():
            doc = json.loads(skipped_tests_path.read_text())
            ignored.update(str(item["name"]) for item in doc.get("skipped_tests", []))

        eval_deps = root / "scripts" / "docker" / "eval_deps" / f"{instance_id}.sh"
        return TaskSource(
            instance_id=instance_id,
            repository=str(meta.get("repository", "")),
            commit=str(meta.get("commit", "")),
            language=str(meta.get("language", "unknown")),
            difficulty=str(meta.get("difficulty", "unknown")),
            spec_path=root / "ground_truth" / "spec" / instance_id / "spec.md",
            skipped_mutants=skipped_mutants,
            ignored_tests=sorted(ignored),
            oracle_branches=oracle_branches,
            eval_deps=eval_deps if eval_deps.is_file() else None,
        )

    def _mutant_manifest(self, instance_id: str) -> dict:
        path = download(
            hf_url(HF_MUTANTS_REPO, HF_MUTANTS_REVISION, f"{instance_id}/mutants.json"),
            self.cache_dir / "hf" / "tsb-mutants" / HF_MUTANTS_REVISION[:12] / instance_id / "mutants.json",
        )
        return json.loads(path.read_text())

    def _reference_tests(self, instance_id: str) -> Path:
        return download(
            hf_url(HF_REFERENCE_TESTS_REPO, HF_REFERENCE_TESTS_REVISION, f"tests/{instance_id}.tar.gz"),
            self.cache_dir / "hf" / "tsb-reference_tests" / HF_REFERENCE_TESTS_REVISION[:12] / f"{instance_id}.tar.gz",
        )

    @staticmethod
    def _support_executables(archive: Path, out_dir: Path) -> list[str]:
        """Port of upstream ``discover_reference_support_executables``."""
        found: dict[str, str] = {}
        with tarfile.open(archive, "r:*") as tar:
            # Upstream walks branches in sorted order, then each branch's
            # top-level files in sorted order: i.e. sorted depth-2 paths.
            candidates = sorted(
                ((Path(m.name.lstrip("./")).parts, m) for m in tar.getmembers()
                 if len(Path(m.name.lstrip("./")).parts) == 2),
                key=lambda item: item[0],
            )
            for (_branch, name), member in candidates:
                if name in SUPPORT_RESERVED_NAMES or not member.isreg() or not member.mode & 0o111:
                    continue
                handle = tar.extractfile(member)
                if handle is None:
                    continue
                data = handle.read()
                if data[:4] != b"\x7fELF":
                    continue
                digest = hashlib.sha256(data).hexdigest()
                if name in found:
                    if found[name] != digest:
                        raise ValueError(f"Conflicting reference support executable {name!r} in {archive}")
                    continue
                found[name] = digest
                out_dir.mkdir(parents=True, exist_ok=True)
                (out_dir / name).write_bytes(data)
                (out_dir / name).chmod(0o755)
        return sorted(found)

    # ----------------------------------------------------------------- writing

    @staticmethod
    def _render(text: str, values: dict[str, str]) -> str:
        for key, value in values.items():
            text = text.replace("{" + key + "}", value)
        return text

    def _write_task(self, source: TaskSource) -> Path:
        task_dir = self.output_dir / harbor_task_id(source.instance_id)
        if task_dir.exists():
            if not self.overwrite:
                log.info("Skipping existing %s", task_dir)
                return task_dir
            shutil.rmtree(task_dir)

        manifest = self._mutant_manifest(source.instance_id)
        if manifest.get("instance_id") != source.instance_id:
            raise ValueError(f"mutants.json instance mismatch for {source.instance_id}")
        mutant_ids = [m["id"] for m in manifest.get("mutants", [])]
        n_mutants = len([m for m in mutant_ids if m not in set(source.skipped_mutants)])

        values = {
            "harbor_task_id": harbor_task_id(source.instance_id),
            "instance_id": source.instance_id,
            "repository": source.repository,
            "commit": source.commit,
            "language": source.language,
            "difficulty": source.difficulty,
            "cleanroom_image": cleanroom_image(source.instance_id),
            "upstream_commit": UPSTREAM_COMMIT,
            "n_mutants": str(n_mutants),
            "agent_timeout_sec": f"{float(self.agent_timeout_sec)}",
            "verifier_timeout_sec": f"{float(self.verifier_timeout_sec)}",
            "allowed_hosts": json.dumps(self.allowed_hosts),
            "cpus": str(self.cpus),
            "memory_mb": str(self.memory_mb),
            "storage_mb": str(self.storage_mb),
        }

        shutil.copytree(TEMPLATE_DIR, task_dir, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        for rel in ("task.toml", "environment/Dockerfile", "tests/Dockerfile"):
            path = task_dir / rel
            path.write_text(self._render(path.read_text(), values))

        # Agent environment: the whole ground_truth/spec/<task>/ directory (upstream
        # stages it as the cleanroom via --spec-dir; some specs reference fixture
        # files next to spec.md), plus the shared runtime layer.
        shutil.copytree(source.spec_path.parent, task_dir / "environment" / "spec", symlinks=True)
        if source.eval_deps is not None:
            shutil.copy2(source.eval_deps, task_dir / "environment" / "runtime" / "eval_deps.sh")
        # The verifier image applies the same runtime layer.
        shutil.copytree(task_dir / "environment" / "runtime", task_dir / "tests" / "runtime")

        support_resolved = False
        if self.bundle_oracle:
            archive = self._reference_tests(source.instance_id)
            shutil.copy2(archive, task_dir / "solution" / "reference_tests.tar.gz")
            with tarfile.open(archive, "r:*") as tar:
                present = {Path(m.name.lstrip("./")).parts[0] for m in tar if m.name.lstrip("./")}
            branches = [b for b in source.oracle_branches if b in present]
            (task_dir / "solution" / "oracle_branches.json").write_text(json.dumps(branches, indent=2) + "\n")
            self._support_executables(archive, task_dir / "tests" / "assets" / "support")
            support_resolved = True
        else:
            (task_dir / "solution" / "oracle_branches.json").write_text("[]\n")
            (task_dir / "solution" / "solve.sh").write_text(
                "#!/usr/bin/env bash\n"
                "echo 'Generated with --no-oracle-tests: the reference test suite is not bundled.' >&2\n"
                "exit 1\n"
            )

        task_meta = {
            "instance_id": source.instance_id,
            "hf": {
                "mutants_repo": HF_MUTANTS_REPO,
                "mutants_revision": HF_MUTANTS_REVISION,
                "reference_impl_repo": HF_REFERENCE_IMPL_REPO,
                "reference_impl_revision": HF_REFERENCE_IMPL_REVISION,
                "reference_tests_repo": HF_REFERENCE_TESTS_REPO,
                "reference_tests_revision": HF_REFERENCE_TESTS_REVISION,
            },
            "upstream_commit": UPSTREAM_COMMIT,
            "skipped_mutants": source.skipped_mutants,
            "ignored_tests": source.ignored_tests,
            "n_mutants": n_mutants,
            "reference_trials": REFERENCE_TRIALS,
            "docker_cpus": DOCKER_CPUS,
            "run_timeout_sec": RUN_TIMEOUT_SEC,
            "subprocess_timeout_sec": SUBPROCESS_TIMEOUT_SEC,
            "support_executables_resolved": support_resolved,
        }
        (task_dir / "tests" / "task_meta.json").write_text(json.dumps(task_meta, indent=2, sort_keys=True) + "\n")

        for script in ("solution/solve.sh", "tests/test.sh"):
            (task_dir / script).chmod(0o755)
        return task_dir

    def run(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        ids = self._selected_instance_ids()
        log.info("Generating %d TestSuiteBench tasks into %s", len(ids), self.output_dir)
        for index, instance_id in enumerate(ids, 1):
            task_dir = self._write_task(self._load_source(instance_id))
            log.info("[%d/%d] %s -> %s", index, len(ids), instance_id, task_dir.name)
