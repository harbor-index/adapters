"""Generate Harbor task directories from a MicroPerf-Bench checkout.

Upstream: https://github.com/zyzcjnb/microperf (MIT)

Layout we rely on (upstream ``repo/``):

    repo/strong-base/<system>/<base_variant>/     reference (un-injected) system
    repo/instances/<system>/<variant>/            65 injected instances (+ the
                                                  un-injected original, skipped)

Each generated task contains:

    environment/system/      the injected instance -> agent workspace /workspace/system
    solution/reference/      strong-base copy -> oracle replaces the workspace with it
    tests/degraded/          pristine injected copy -> L_D baseline + clean load scripts
    tests/reference/         strong-base copy -> L_R baseline
    tests/task.env           SYSTEM / VARIANT used by tests/test.sh

The tests/ and solution/ folders are only uploaded to the container after the
agent finishes (tests) or for the oracle agent (solution), so the agent never
sees the reference implementation.
"""

from __future__ import annotations

import logging
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

TEMPLATE_DIR = Path(__file__).parent / "task-template"

# Upstream system directory -> metadata. ``base`` mirrors BASE_NAME() in
# upstream scripts/benchmark.sh. ``runner`` names the function in
# tests/runners.sh that reproduces upstream's measurement for that system.
# Systems whose runner is not ported yet are listed with runner=None and are
# skipped (documented in README "Notes & Caveats").
@dataclass(frozen=True)
class SystemSpec:
    upstream_dir: str
    base: str
    short: str
    runner: str | None
    language: str


SYSTEMS: dict[str, SystemSpec] = {
    "hotel": SystemSpec("hotel", "hotelreservation", "hotel", "run_hotel", "go"),
    "martian-bank-demo": SystemSpec(
        "martian-bank-demo", "martian-bank-demo", "martian", "run_martian", "python/node"
    ),
    # TODO(port): runners exist upstream but are not ported yet.
    "media": SystemSpec("media", "mediaservice", "media", None, "c++"),
    "robot-shop": SystemSpec("robot-shop", "robot-shop", "robotshop", None, "polyglot"),
    "pitstop": SystemSpec("pitstop", "pitstop", "pitstop", None, ".net"),
    # social / spring-petclinic use perf_test.sh / perf_test-petclinic.sh upstream.
    "social": SystemSpec("social", "socialnetwork", "social", None, "c++"),
    "spring-petclinic-micro": SystemSpec(
        "spring-petclinic-micro", "spring-petclinic-microservices", "petclinic", None, "java"
    ),
}

# Parity subset: lighter systems, mix of anti-patterns and of easy (hotel avg
# score 60.4 in the paper) and hard (martian avg score 6.1) instances.
PARITY_TASK_IDS: tuple[str, ...] = (
    "microperf-hotel-c2",
    "microperf-hotel-c2s",
    "microperf-hotel-n",
    "microperf-hotel-s",
    "microperf-martian-c2",
    "microperf-martian-nh",
)

# Config files the upstream stack needs but that upstream's .gitignore excludes
# (martian-bank-demo ignores "*.env"), so a fresh checkout cannot start: compose
# fails on missing env_file, and accounts/loan/transactions raise "DB_URL
# environment variable is not set". Values follow upstream itself: the DB URL is
# the one performance_locust/seed_data.py uses (matching the compose mongo
# credentials) and the VITE_* URLs are performance_locust/api_urls.py defaults.
# Written only when the file is missing. Documented in README "Notes & Caveats".
_MARTIAN_DB_URL = 'DB_URL="mongodb://root:example@mongo:27017/?authSource=admin"\n'
MISSING_ENV_FILES: dict[str, dict[str, str]] = {
    "martian-bank-demo": {
        "ui/.env": (
            "VITE_ACCOUNTS_URL=http://dashboard:5000/account\n"
            "VITE_USERS_URL=http://customer-auth:8000/api/users\n"
            "VITE_ATM_URL=http://atm-locator:8001/api/atm\n"
            "VITE_TRANSFER_URL=http://dashboard:5000/transaction\n"
            "VITE_LOAN_URL=http://dashboard:5000/loan\n"
        ),
        "customer-auth/.env": _MARTIAN_DB_URL + 'JWT_SECRET="dev-jwt-secret"\n',
        "atm-locator/.env": _MARTIAN_DB_URL,
        "accounts/.env": _MARTIAN_DB_URL,
        "loan/.env": _MARTIAN_DB_URL,
        "transactions/.env": _MARTIAN_DB_URL,
        "dashboard/.env": _MARTIAN_DB_URL,
        # Extra services that only some injected instances add (c1, c1h, c2n, n,
        # nh): transactions forwards through sender-resolver -> receiver-resolver
        # -> executor. Their compose env_file entries are required; DB_URL is the
        # only variable without a default (host names default to service names).
        "transaction-sender-resolver/.env": _MARTIAN_DB_URL,
        "transaction-receiver-resolver/.env": _MARTIAN_DB_URL,
        "transaction-executor/.env": _MARTIAN_DB_URL,
        # Sourced by performance_locust/locust.sh (`-m direct` is what upstream
        # benchmark.sh uses). DIRECT_* = api_urls.py defaults; GATEWAY_* = the
        # nginx/default.conf routes on nginx:8080.
        "performance_locust/target_profiles.env": (
            "DIRECT_VITE_USERS_URL=http://customer-auth:8000/api/users\n"
            "DIRECT_VITE_ATM_URL=http://atm-locator:8001/api/atm\n"
            "DIRECT_VITE_ACCOUNTS_URL=http://dashboard:5000/account\n"
            "DIRECT_VITE_TRANSFER_URL=http://dashboard:5000/transaction\n"
            "DIRECT_VITE_LOAN_URL=http://dashboard:5000/loan\n"
            "GATEWAY_VITE_USERS_URL=http://nginx:8080/api/users\n"
            "GATEWAY_VITE_ATM_URL=http://nginx:8080/api/atm\n"
            "GATEWAY_VITE_ACCOUNTS_URL=http://nginx:8080/api/account\n"
            "GATEWAY_VITE_TRANSFER_URL=http://nginx:8080/api/transaction\n"
            "GATEWAY_VITE_LOAN_URL=http://nginx:8080/api/loan\n"
        ),
    },
}


def _write_missing_env(system_key: str, tree: Path) -> None:
    for rel, content in MISSING_ENV_FILES.get(system_key, {}).items():
        path = tree / rel
        if path.parent.is_dir() and not path.exists():
            path.write_text(content)


_SANITIZE = re.compile(r"[^a-z0-9]+")


def sanitize(value: str) -> str:
    return _SANITIZE.sub("-", value.lower()).strip("-")


@dataclass(frozen=True)
class MicroPerfTask:
    task_id: str  # e.g. microperf-hotel-c2 (stable, registry-safe)
    system: SystemSpec
    variant: str  # upstream variant dir name, e.g. hotelreservation-c2
    suffix: str  # anti-pattern code, e.g. c2
    instance_dir: Path
    reference_dir: Path


def discover_tasks(microperf_root: Path, systems: list[str] | None = None) -> list[MicroPerfTask]:
    repo = microperf_root / "repo"
    if not (repo / "instances").is_dir() or not (repo / "strong-base").is_dir():
        raise FileNotFoundError(f"{microperf_root} does not look like a microperf checkout (missing repo/instances or repo/strong-base)")

    wanted = systems or [k for k, v in SYSTEMS.items() if v.runner]
    tasks: list[MicroPerfTask] = []
    for key in wanted:
        spec = SYSTEMS.get(key)
        if spec is None:
            raise ValueError(f"Unknown system {key!r}; choose from {sorted(SYSTEMS)}")
        if spec.runner is None:
            logger.warning("Skipping %s: measurement runner not ported yet", key)
            continue
        reference_dir = repo / "strong-base" / spec.upstream_dir / spec.base
        if not reference_dir.is_dir():
            raise FileNotFoundError(f"Missing strong-base reference: {reference_dir}")
        for vdir in sorted((repo / "instances" / spec.upstream_dir).iterdir()):
            if not vdir.is_dir() or vdir.name == spec.base:
                continue  # skip non-dirs and the un-injected original (== strong-base)
            if not vdir.name.startswith(spec.base + "-"):
                logger.warning("Unexpected variant name %s, skipping", vdir.name)
                continue
            suffix = vdir.name[len(spec.base) + 1 :]
            tasks.append(
                MicroPerfTask(
                    task_id=f"microperf-{spec.short}-{sanitize(suffix)}",
                    system=spec,
                    variant=vdir.name,
                    suffix=suffix,
                    instance_dir=vdir,
                    reference_dir=reference_dir,
                )
            )
    ids = [t.task_id for t in tasks]
    if len(ids) != len(set(ids)):
        raise RuntimeError("Task ids are not unique; check sanitization")
    return tasks


def _copytree(src: Path, dst: Path) -> None:
    # Keep symlinks as links; drop VCS/scratch state the way upstream clean_instance.sh does.
    shutil.copytree(
        src,
        dst,
        symlinks=True,
        ignore=shutil.ignore_patterns(".git", ".measurement_counter", "CLAUDE.md", "measure.py", "results"),
    )


def restore_tracing_header(tree: Path, reference: Path) -> None:
    """Restore the upstream attribution without changing the injected Go code."""
    rel = Path("hotelReservation/tracing/mux.go")
    target = tree / rel
    header, body = target.read_bytes().split(b"\n", 1)
    if header == b"// Copyright (c) microperf-benchmark contributors.":
        original = (reference / rel).read_bytes().split(b"\n", 1)[0]
        target.write_bytes(original + b"\n" + body)


def _render(path: Path, **values: str) -> None:
    text = path.read_text()
    for key, val in values.items():
        text = text.replace("{" + key + "}", val)
    path.write_text(text)


class MicroPerfAdapter:
    def __init__(
        self,
        microperf_root: Path,
        output_dir: Path,
        *,
        systems: list[str] | None = None,
        task_ids: list[str] | None = None,
        split: str = "full",
        limit: int | None = None,
        overwrite: bool = False,
        upstream_commit: str = "unknown",
    ) -> None:
        self.microperf_root = microperf_root
        self.output_dir = output_dir
        self.systems = systems
        self.task_ids = task_ids
        self.split = split
        self.limit = limit
        self.overwrite = overwrite
        self.upstream_commit = upstream_commit

    def selected_tasks(self) -> list[MicroPerfTask]:
        tasks = discover_tasks(self.microperf_root, self.systems)
        if self.split == "parity":
            tasks = [t for t in tasks if t.task_id in PARITY_TASK_IDS]
        if self.task_ids:
            wanted = set(self.task_ids)
            tasks = [t for t in tasks if t.task_id in wanted or t.variant in wanted]
        if self.limit is not None:
            tasks = tasks[: self.limit]
        return tasks

    def run(self) -> list[Path]:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        written: list[Path] = []
        for task in self.selected_tasks():
            dst = self.output_dir / task.task_id
            if dst.exists():
                if not self.overwrite:
                    logger.info("Skipping existing %s (use --overwrite)", dst)
                    continue
                shutil.rmtree(dst)
            self._generate(task, dst)
            written.append(dst)
            logger.info("Wrote %s", dst)
        return written

    def _generate(self, task: MicroPerfTask, dst: Path) -> None:
        shutil.copytree(TEMPLATE_DIR, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        _copytree(task.instance_dir, dst / "environment" / "system")
        _copytree(task.reference_dir, dst / "solution" / "reference")
        _copytree(task.instance_dir, dst / "tests" / "degraded")
        _copytree(task.reference_dir, dst / "tests" / "reference")
        for tree in ("environment/system", "solution/reference", "tests/degraded", "tests/reference"):
            _write_missing_env(task.system.upstream_dir, dst / tree)
        if task.system.short == "hotel":
            for tree in ("environment/system", "tests/degraded"):
                restore_tracing_header(dst / tree, task.reference_dir)
        (dst / "tests" / "task.env").write_text(
            f"SYSTEM={task.system.upstream_dir}\n"
            f"VARIANT={task.variant}\n"
            f"RUNNER={task.system.runner}\n"
            f"UPSTREAM_COMMIT={self.upstream_commit}\n"
        )
        _render(
            dst / "task.toml",
            task_name=f"microperf/{task.task_id}",
            system=task.system.short,
            suffix=task.suffix,
            language=task.system.language,
        )
        for script in [
            dst / "solution" / "solve.sh",
            dst / "tests" / "test.sh",
            dst / "tests" / "runners.sh",
            dst / "environment" / "start-dockerd.sh",
        ]:
            script.chmod(0o755)
