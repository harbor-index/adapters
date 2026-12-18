"""TestSuiteBench verifier: mutation-test the agent's suite inside one sandbox.

Port of ``programbench.eval.test_suite_eval`` (eth-sri/testsuitebench) to a
single Harbor verifier container. Upstream starts a fresh container per
executable under test; here every run restores a pristine copy of the cleanroom
workspace, the home directory and the scratch dirs (/tmp, /var/tmp, /dev/shm),
and kills processes left behind by the previous run, so all runs see the same
starting state.

Because every executable is graded in the same container, the suite runs as an
unprivileged user (RUN_USER) rather than root. It cannot read the grader's
files (the reference executable, the mutants, earlier runs' logs) and can write
only to the workspace, the home directory and shared scratch dirs, all of which
are reset before every run, so no run can leave information for a later one.

Scoring follows ``TestSuiteEvaluationResult`` exactly:

* The suite runs ``reference_trials`` times against the reference executable
  (the second trial on a quarter of the CPU quota, at least one CPU).
* A test is *valid* when it passes in every usable reference trial and is not
  flaky across trials. ``validity_rate`` = valid tests / tests seen in usable
  reference trials.
* A mutant is *killed* when at least one valid test does not pass against it.
  Mutant runs that error out (timeout, no results.xml, ...) are not kills.
* ``mutation_score`` = killed / mutants (skipped mutants excluded). This is the
  Harbor ``reward``.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import pwd
import re
import stat
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import traceback
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from junitparser import Error, Failure, JUnitXml, Skipped

TESTS_DIR = Path("/tests")
LOG_DIR = Path("/logs/verifier")
WORKSPACE = Path("/workspace")
PRISTINE = Path("/opt/tsb/pristine-workspace")
STATE = Path("/opt/tsb/state")
SUBMISSION = STATE / "submission"
ASSETS = STATE / "assets"
# Assets downloaded when the verifier image is built (evaluate.py --prefetch),
# so grading itself runs with no network, like upstream's `--network none` eval.
BAKED = Path("/opt/tsb/baked")
HOME = Path(os.environ.get("HOME") or "/root")
HOME_BASELINE = STATE / "home-baseline"
# Per-run diagnostics are kept here (unreadable to the suite) during grading and
# copied to LOG_DIR only after the last run.
PENDING_LOGS = STATE / "pending-logs"
# Unprivileged account that runs eval/run.sh (created in tests/Dockerfile).
RUN_USER = "tsbrun"
# Paths the suite must not read: the grader, its assets and its state.
PRIVATE_PATHS = (Path("/opt/tsb"), TESTS_DIR)
WATCHDOG = TESTS_DIR / "pytest_watchdog.py"

MAX_JUNIT_XML_BYTES = 16 * 1024 * 1024
MAX_RAW_JUNIT_XML_BYTES = 256 * 1024 * 1024
MAX_DIAGNOSTIC_CHARS = 4096
SUPPORT_RESERVED_NAMES = {"build.sh", "compile.sh", "executable", "executable_cov", "executable_nocov", "run.sh"}
INVALID_XML_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff￾￿]")

LOG_LINES: list[str] = []


def log(message: str, *, live: bool = True) -> None:
    """Record a log line. Harbor streams stdout into /logs/verifier, which the
    suite can read, so lines with run results (test counts, timings) pass
    live=False and are printed only after grading ends."""
    line = f"[{time.strftime('%H:%M:%S')}] {message}"
    LOG_LINES.append(line)
    if live:
        print(line, flush=True)


def flush_log() -> None:
    """Print the lines held back by log(live=False) once no more runs follow."""
    print("--- full log ---\n" + "\n".join(LOG_LINES), flush=True)


# ---------------------------------------------------------------------------
# Hugging Face assets (pinned revisions)
# ---------------------------------------------------------------------------


def hf_url(repo: str, revision: str, path: str) -> str:
    quoted = urllib.request.quote(path)
    return f"https://huggingface.co/datasets/{repo}/resolve/{revision}/{quoted}"


def download(url: str, dest: Path, *, attempts: int = 8) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            tmp = dest.with_suffix(dest.suffix + ".part")
            with urllib.request.urlopen(url, timeout=300) as response, tmp.open("wb") as out:
                shutil.copyfileobj(response, out, length=1024 * 1024)
            tmp.replace(dest)
            return dest
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            last_error = exc
            time.sleep(min(60, 2**attempt))
    raise RuntimeError(f"download failed after {attempts} attempts: {url}: {last_error}")


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def save_log(name: str | None, suffix: str, data: bytes | None, limit: int = 20 * 1024 * 1024) -> None:
    if name and data:
        PENDING_LOGS.mkdir(parents=True, exist_ok=True)
        (PENDING_LOGS / f"{name}{suffix}").write_bytes(data[-limit:])


def publish_logs() -> None:
    """Move the per-run diagnostics into LOG_DIR once grading is over."""
    if PENDING_LOGS.is_dir():
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        for path in PENDING_LOGS.iterdir():
            shutil.copyfile(path, LOG_DIR / path.name)


SYMLINK_MANIFEST = ".tsb_symlinks.json"
# Reference trial results, written to the verifier logs after every run. If a
# copy is placed in tests/ before the verifier image is built, the reference
# trials are loaded from it instead of rerun. This exists so a task's mutants
# can be graded in several separate verifier runs (slices) against one shared
# set of reference trials; normal task generation never creates it.
REFERENCE_TRIALS = "reference_trials.json"


def restore_symlinks(eval_dir: Path) -> int:
    """Recreate symlinks listed in eval/.tsb_symlinks.json.

    Harbor's artifact transfer drops symlinks that point outside the artifact
    (and Docker's copy aborts on some of them), so a suite whose fixtures need
    such links ships them as a manifest of {"path": ..., "target": ...} entries
    instead. Only paths inside eval/ are accepted; targets are kept verbatim.
    """
    manifest = eval_dir / SYMLINK_MANIFEST
    if not manifest.is_file():
        return 0
    root = eval_dir.resolve()
    restored = 0
    for entry in json.loads(manifest.read_text()):
        rel = Path(entry["path"])
        dest = eval_dir / rel
        if rel.is_absolute() or ".." in rel.parts or not dest.parent.resolve().is_relative_to(root):
            log(f"ignoring unsafe symlink manifest entry: {entry['path']}")
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.is_symlink() or dest.exists():
            continue
        dest.symlink_to(entry["target"])
        restored += 1
    return restored


@dataclass
class Mutant:
    id: str
    payload: Path | None
    error: str | None = None


class ChecksumError(Exception):
    pass


def unpack_mutant(mid: str, blob: Path, sha256: str, target: Path) -> None:
    """Decompress a gzip mutant payload to target and check its SHA-256."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(blob, "rb") as src, target.open("wb") as dst:
        shutil.copyfileobj(src, dst)
    actual = sha256_of(target)
    if actual != sha256:
        target.unlink()
        raise ChecksumError(f"hash mismatch for {mid}: expected {sha256}, got {actual}")
    target.chmod(0o755)


def fetch_assets(meta: dict) -> tuple[Path, list[Mutant], list[Path]]:
    iid = meta["instance_id"]
    hf = meta["hf"]
    bundled = BAKED if BAKED.is_dir() else TESTS_DIR / "assets"

    gt = bundled / "executable"
    if not gt.is_file():
        gt = download(
            hf_url(hf["reference_impl_repo"], hf["reference_impl_revision"], f"executable/{iid}/executable"),
            ASSETS / "executable",
        )
    gt.chmod(0o755)

    manifest_path = bundled / "mutants" / "mutants.json"
    mutants_root = bundled / "mutants"
    if not manifest_path.is_file():
        mutants_root = ASSETS / "mutants"
        manifest_path = download(
            hf_url(hf["mutants_repo"], hf["mutants_revision"], f"{iid}/mutants.json"),
            mutants_root / "mutants.json",
        )
    manifest = json.loads(manifest_path.read_text())
    skipped = set(meta.get("skipped_mutants", []))
    mutants: list[Mutant] = []
    for entry in manifest.get("mutants", []):
        mid = entry["id"]
        if mid in skipped:
            continue
        target = ASSETS / "mutant-bin" / mid / "executable"
        artifact = entry.get("artifact") or {}
        # Upstream: a mutant whose manifest entry has no usable payload is an
        # errored (unkilled) mutant that stays in the denominator.
        if not artifact:
            mutants.append(Mutant(mid, None, f"FileNotFoundError: mutant {mid} has no compact artifact"))
            continue
        if artifact.get("compression") != "gzip":
            mutants.append(Mutant(mid, None, f"ValueError: unsupported mutant compression {artifact.get('compression')!r}"))
            continue
        # A payload that the manifest describes but that cannot be fetched or
        # does not match its checksum is an infrastructure failure: it raises,
        # so the verifier records no reward rather than an unkilled mutant.
        blob = mutants_root / artifact["path"]
        if not blob.is_file():
            blob = download(
                hf_url(hf["mutants_repo"], hf["mutants_revision"], f"{iid}/{artifact['path']}"),
                ASSETS / "mutants" / artifact["path"],
            )
        unpack_mutant(mid, blob, artifact["sha256"], target)
        mutants.append(Mutant(mid, target))

    support = sorted((bundled / "support").glob("*")) if (bundled / "support").is_dir() else []
    if not support and not meta.get("support_executables_resolved", False) \
            and not (bundled / "support_resolved").is_file():
        support = fetch_support_executables(meta, ASSETS / "support")
    return gt, mutants, support


def fetch_support_executables(meta: dict, out: Path) -> list[Path]:
    """Top-level ELF helpers shipped by reference-test branches (upstream
    ``discover_reference_support_executables``), staged into .programbench-bin."""
    iid = meta["instance_id"]
    hf = meta["hf"]
    archive = download(
        hf_url(hf["reference_tests_repo"], hf["reference_tests_revision"], f"tests/{iid}.tar.gz"),
        ASSETS / "reference_tests.tar.gz",
    )
    out.mkdir(parents=True, exist_ok=True)
    found: dict[str, str] = {}
    with tarfile.open(archive, "r:*") as tar:
        for member in tar:
            parts = Path(member.name.lstrip("./")).parts
            if len(parts) != 2 or not member.isreg() or not member.mode & 0o111 or parts[1] in SUPPORT_RESERVED_NAMES:
                continue
            handle = tar.extractfile(member)
            if handle is None:
                continue
            data = handle.read()
            if data[:4] != b"\x7fELF":
                continue
            digest = hashlib.sha256(data).hexdigest()
            name = parts[1]
            if name in found:
                if found[name] != digest:
                    raise ValueError(f"conflicting reference support executable {name!r}")
                continue
            found[name] = digest
            (out / name).write_bytes(data)
            (out / name).chmod(0o755)
    archive.unlink(missing_ok=True)
    return sorted(out.iterdir())


# ---------------------------------------------------------------------------
# Running the suite against one executable
# ---------------------------------------------------------------------------


@dataclass
class TestResult:
    name: str
    status: str


@dataclass
class BinaryResult:
    binary_id: str
    role: str
    test_results: list[TestResult] = field(default_factory=list)
    error_code: str | None = None
    error_details: str | None = None
    seconds: float = 0.0

    def statuses(self) -> dict[str, str]:
        return {t.name: t.status for t in self.test_results}


class StepError(Exception):
    def __init__(self, code: str, details: str = ""):
        super().__init__(code)
        self.code = code
        self.details = details


def clear_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    for child in path.iterdir():
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child, ignore_errors=True)
            if child.exists():
                subprocess.run(["rm", "-rf", str(child)], check=False)
        else:
            child.unlink(missing_ok=True)


def reset_tmp(baseline: set[str], tmp: Path = Path("/tmp")) -> None:
    for child in tmp.iterdir():
        if child.name in baseline:
            continue
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child, ignore_errors=True)
        else:
            try:
                child.unlink()
            except OSError:
                pass


def pid1_children() -> set[int]:
    found = set()
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                if int((entry / "stat").read_text().rsplit(")", 1)[1].split()[1]) == 1:
                    found.add(int(entry.name))
            except (OSError, ValueError, IndexError):
                pass
    return found


# Children of PID 1 that existed before grading started (the container's
# keep-alive process, for example); kill_strays never touches them.
BASELINE_PIDS: set[int] = set()


def kill_strays() -> None:
    """Kill processes a run left behind outside its process group: daemons that
    double-forked or called setsid end up adopted by PID 1. Upstream gets this
    for free by starting a fresh container per run. Processes Harbor execs into
    the container have a parent outside it (PPID 0), so they are not touched."""
    for _ in range(5):  # children of a killed orphan are adopted by PID 1 in turn
        orphans = pid1_children() - BASELINE_PIDS - {os.getpid()}
        if not orphans:
            return
        for pid in orphans:
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        time.sleep(0.2)


def task_purelib() -> str:
    out = subprocess.run(
        ["python3", "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
        capture_output=True, text=True, check=True,
    )
    return out.stdout.strip()


def kill_group(pgid: int) -> None:
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def sanitize_large_xml(raw: str) -> str:
    """Drop bulky diagnostics so an oversized report can still be scored."""
    root = ET.fromstring(INVALID_XML_CHAR_RE.sub("?", raw))
    for parent in root.iter():
        for child in list(parent):
            tag = child.tag.rsplit("}", 1)[-1]
            if tag in {"system-out", "system-err", "properties"}:
                parent.remove(child)
            elif tag in {"failure", "error", "skipped"}:
                if child.text and len(child.text) > MAX_DIAGNOSTIC_CHARS:
                    child.text = child.text[:MAX_DIAGNOSTIC_CHARS] + "...[truncated]"
                message = child.get("message")
                if message and len(message) > MAX_DIAGNOSTIC_CHARS:
                    child.set("message", message[:MAX_DIAGNOSTIC_CHARS] + "...[truncated]")
    return ET.tostring(root, encoding="unicode")


def parse_results(raw_xml: str) -> list[TestResult]:
    """Port of ``programbench.eval.eval.parse_test_results`` (statuses only)."""
    if not raw_xml.strip():
        raise StepError("empty_results", "results.xml is empty")
    try:
        root = ET.fromstring(raw_xml)
    except ET.ParseError:
        cleaned = INVALID_XML_CHAR_RE.sub("?", raw_xml)
        try:
            root = ET.fromstring(cleaned)
        except ET.ParseError as exc:
            raise StepError("malformed_results", str(exc)) from exc
    xml = JUnitXml.fromroot(root)
    by_name: dict[str, TestResult] = {}
    for suite in xml:
        for case in suite:
            name = f"{case.classname}.{case.name}" if case.classname else case.name
            if not name:
                continue
            if any(child.tag.rsplit("}", 1)[-1].lower().startswith("rerun") for child in case._elem):
                continue
            results = case.result
            if len(results) > 1 and len({type(r) for r in results}) == 1:
                results = [results[0]]
            if not results:
                status = "passed"
            elif len(results) != 1:
                status = "system_error"
            else:
                result = results[0]
                if isinstance(result, Skipped):
                    status = "skipped"
                elif isinstance(result, Failure):
                    status = "failure"
                elif isinstance(result, Error):
                    status = "error"
                else:
                    status = "system_error"
            by_name[name] = TestResult(name=name, status=status)
    return list(by_name.values())


class InfraError(Exception):
    """A grader-side failure while preparing or starting a run. It is not the
    suite's fault, so it propagates and the verifier records no reward."""


# Mount points the lockdown never walks; shared memory and message queues under
# /dev are added back explicitly.
NO_WALK = (Path("/proc"), Path("/sys"), Path("/dev"))
DEV_SHARED = (Path("/dev/shm"), Path("/dev/mqueue"))


def lock_down(root: Path, skip: set[Path], uid: int, extra: tuple[Path, ...] = ()) -> list[Path]:
    """Prepare the filesystem for unprivileged runs and list where they can write.

    World-writable directories get the sticky bit, so the run user cannot
    delete or rename entries it does not own, and world-writable files lose
    their write bit. Returns every directory (outside ``skip``) that the run
    user can create entries in; reset_shared() empties those of its entries
    before each run.
    """
    shared: list[Path] = []
    seen: set[tuple[int, int]] = set()
    stack = [root, *[p for p in extra if p.is_dir()]]
    while stack:
        directory = stack.pop()
        try:
            st = os.lstat(directory)
        except OSError:
            continue
        if (st.st_dev, st.st_ino) in seen or not stat.S_ISDIR(st.st_mode):
            continue
        seen.add((st.st_dev, st.st_ino))
        if st.st_mode & stat.S_IWOTH:
            if not st.st_mode & stat.S_ISVTX:
                os.chmod(directory, stat.S_IMODE(st.st_mode) | stat.S_ISVTX)
            shared.append(directory)
        elif st.st_uid == uid and st.st_mode & stat.S_IWUSR:
            shared.append(directory)
        try:
            entries = list(os.scandir(directory))
        except OSError:
            continue
        for entry in entries:
            path = Path(entry.path)
            if path in skip:
                continue
            try:
                est = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISDIR(est.st_mode):
                stack.append(path)
            elif stat.S_ISREG(est.st_mode) and est.st_mode & stat.S_IWOTH:
                os.chmod(path, stat.S_IMODE(est.st_mode) & ~stat.S_IWOTH)
    return shared


def reset_shared(directories: list[Path], uid: int) -> None:
    """Remove everything the run user created in the shared directories."""
    for directory in directories:
        try:
            entries = list(os.scandir(directory))
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.stat(follow_symlinks=False).st_uid != uid:
                    continue
                if entry.is_dir(follow_symlinks=False):
                    shutil.rmtree(entry.path, ignore_errors=True)
                else:
                    os.unlink(entry.path)
            except OSError:
                pass


class Runner:
    def __init__(self, meta: dict, support: list[Path]):
        self.meta = meta
        self.support = support
        self.run_timeout = int(meta.get("run_timeout_sec", 3600))
        self.subprocess_timeout = int(meta.get("subprocess_timeout_sec", 300))
        # The suite runs as RUN_USER: the grader's files are root-only, the home
        # directory belongs to RUN_USER (so it behaves like root's own home),
        # and every other place it can write is listed and reset before each run.
        account = pwd.getpwnam(RUN_USER)
        self.uid, self.gid = account.pw_uid, account.pw_gid
        for private in PRIVATE_PATHS:
            if private.exists():
                os.chown(private, 0, 0)
                os.chmod(private, 0o700)
        if HOME.is_dir():
            subprocess.run(["chown", "-R", "-h", f"{self.uid}:{self.gid}", str(HOME)], check=True)
        self.shared_dirs = lock_down(
            Path("/"), {*NO_WALK, WORKSPACE, HOME, *PRIVATE_PATHS}, self.uid, DEV_SHARED
        )
        self.tmp_baseline = {p.name for p in Path("/tmp").iterdir()}
        BASELINE_PIDS.update(pid1_children())
        # Upstream runs every executable in a fresh container. Snapshot the
        # home directory and the other scratch dirs once, and restore them
        # before each run so no run sees state (configs, caches, histories)
        # written by an earlier one.
        self.scratch_baselines = {
            d: {p.name for p in d.iterdir()} for d in (Path("/var/tmp"), Path("/dev/shm")) if d.is_dir()
        }
        HOME_BASELINE.parent.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(HOME_BASELINE, ignore_errors=True)
        HOME_BASELINE.mkdir()
        if HOME.is_dir():
            subprocess.run(["cp", "-a", f"{HOME}/.", f"{HOME_BASELINE}/"], check=True)
        purelib = task_purelib()
        shutil.copy2(WATCHDOG, Path(purelib) / "pytest_watchdog.py")

    def prepare_workspace(self, binary: Path) -> None:
        kill_strays()
        reset_shared(self.shared_dirs, self.uid)
        if shutil.which("ipcrm"):  # System V shared memory, semaphores, queues
            subprocess.run(["ipcrm", "--all"], check=False, capture_output=True)
        clear_dir(WORKSPACE)
        reset_tmp(self.tmp_baseline)
        for scratch, baseline in self.scratch_baselines.items():
            reset_tmp(baseline, scratch)
        clear_dir(HOME)
        subprocess.run(["cp", "-a", f"{HOME_BASELINE}/.", f"{HOME}/"], check=True)
        subprocess.run(["cp", "-a", f"{PRISTINE}/.", f"{WORKSPACE}/"], check=True)
        for stale in ("executable", "eval", "results.xml"):
            target = WORKSPACE / stale
            if target.is_dir():
                shutil.rmtree(target)
            elif target.exists() or target.is_symlink():
                target.unlink()
        shutil.copy2(binary, WORKSPACE / "executable")
        (WORKSPACE / "executable").chmod(0o755)
        subprocess.run(["cp", "-a", f"{SUBMISSION}/eval", f"{WORKSPACE}/eval"], check=True)
        bin_dir = WORKSPACE / ".programbench-bin"
        bin_dir.mkdir(exist_ok=True)
        python = shutil.which("python3") or shutil.which("python")
        if python:
            for alias in ("python", "python3"):
                link = bin_dir / alias
                link.unlink(missing_ok=True)
                link.symlink_to(python)
        for helper in self.support:
            dest = bin_dir / helper.name
            if dest.exists():
                raise StepError("check_reference_support_collision", str(dest))
            shutil.copy2(helper, dest)
            dest.chmod(0o755)
        run_sh = WORKSPACE / "eval" / "run.sh"
        if not run_sh.is_file():
            raise StepError("check_run_sh_failed", "eval/run.sh does not exist")
        if run_sh.resolve().is_relative_to(WORKSPACE):  # never rewrite a file outside the workspace
            text = run_sh.read_text(errors="surrogateescape")
            if "--timeout-method=thread" in text:
                run_sh.write_text(text.replace("--timeout-method=thread", "--timeout-method=signal"),
                                  errors="surrogateescape")
        for stale in (WORKSPACE / "eval" / "results.xml", WORKSPACE / "results.xml"):
            stale.unlink(missing_ok=True)
        subprocess.run(["chown", "-R", "-h", f"{self.uid}:{self.gid}", str(WORKSPACE)], check=True)

    def run(self, binary_id: str, role: str, binary: Path | None, *, cpu_limit: int | None = None,
            error: str | None = None, save_as: str | None = None) -> BinaryResult:
        """Run eval/run.sh against one binary. ``save_as`` keeps its output and
        results.xml in the verifier logs (diagnostics only; scoring is unaffected)."""
        result = BinaryResult(binary_id=binary_id, role=role)
        start = time.monotonic()
        try:
            if binary is None:
                raise StepError("invalid_mutant_artifact", error or "missing payload")
            try:
                self.prepare_workspace(binary)
            except StepError:
                raise
            except Exception as exc:
                raise InfraError(f"preparing the workspace for {binary_id} failed: {exc}") from exc
            env = dict(os.environ)
            for name in ("USER", "LOGNAME"):
                if name in env:
                    env[name] = RUN_USER
            env["OMP_NUM_THREADS"] = "1"
            env["PROGRAMBENCH_SUBPROCESS_TIMEOUT"] = str(self.subprocess_timeout)
            env["PYTEST_PLUGINS"] = "pytest_watchdog" + (f",{env['PYTEST_PLUGINS']}" if env.get("PYTEST_PLUGINS") else "")
            env["PIP_CONSTRAINT"] = "/opt/programbench/constraints.txt"
            env["PATH"] = f"{WORKSPACE}/.programbench-bin:" + env.get("PATH", "")
            command = ["bash", "-c", "chmod +x ./eval/run.sh && ./eval/run.sh"]
            if cpu_limit and shutil.which("taskset"):
                cpus = ",".join(str(c) for c in sorted(os.sched_getaffinity(0))[:cpu_limit])
                command = ["taskset", "-c", cpus, *command]
            try:
                proc = subprocess.Popen(
                    command, cwd=WORKSPACE, env=env, stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True,
                    user=self.uid, group=self.gid, extra_groups=[],
                )
            except OSError as exc:
                raise InfraError(f"starting run.sh for {binary_id} failed: {exc}") from exc
            try:
                output, _ = proc.communicate(timeout=self.run_timeout)
            except subprocess.TimeoutExpired:
                kill_group(proc.pid)
                output, _ = proc.communicate()
                save_log(save_as, ".out", output)
                tail = output.decode(errors="replace")[-4000:] if output else ""
                raise StepError("run_tests_timeout", f"run.sh exceeded {self.run_timeout}s\n{tail}")
            finally:
                kill_group(proc.pid)
                kill_strays()
            save_log(save_as, ".out", output)
            tail = output.decode(errors="replace")[-4000:] if output else ""
            results_path = WORKSPACE / "eval" / "results.xml"
            if not results_path.is_file():
                raise StepError("run_tests_failed_no_results", tail)
            size = results_path.stat().st_size
            if size > MAX_RAW_JUNIT_XML_BYTES:
                raise StepError("results_too_large", f"{size} bytes")
            raw = results_path.read_text(errors="replace")
            if size > MAX_JUNIT_XML_BYTES:
                raw = sanitize_large_xml(raw)
                if len(raw.encode()) > MAX_JUNIT_XML_BYTES:
                    raise StepError("results_too_large", f"{len(raw.encode())} bytes after sanitizing")
            save_log(save_as, ".xml", raw.encode())
            result.test_results = parse_results(raw)
        except StepError as exc:
            result.error_code = exc.code
            result.error_details = exc.details[-4000:] if exc.details else None
        except InfraError:
            raise
        except Exception as exc:  # raised while reading the suite's own output
            result.error_code = type(exc).__name__
            result.error_details = str(exc)[-4000:]
        result.seconds = round(time.monotonic() - start, 1)
        return result


# ---------------------------------------------------------------------------
# Scoring (TestSuiteEvaluationResult)
# ---------------------------------------------------------------------------


def test_function_name(name: str) -> str:
    return re.split(r"\[| \(", name, maxsplit=1)[0].partition("@")[0]


def subtest_parent(name: str) -> str | None:
    parent, sep, suffix = name.rpartition(" (")
    if not sep or not suffix.endswith(")"):
        return None
    return parent


def matrix_status(statuses: dict[str, str], name: str) -> str | None:
    status = statuses.get(name)
    if status is not None:
        return status
    parent = subtest_parent(name)
    return statuses.get(parent) if parent is not None else None


def dump_trials(trials: list[BinaryResult]) -> list[dict]:
    return [
        {"binary_id": t.binary_id, "role": t.role, "error_code": t.error_code,
         "error_details": t.error_details, "seconds": t.seconds,
         "test_results": [[x.name, x.status] for x in t.test_results]}
        for t in trials
    ]


def load_trials(data: list[dict]) -> list[BinaryResult]:
    return [
        BinaryResult(binary_id=t["binary_id"], role=t["role"], error_code=t["error_code"],
                     error_details=t["error_details"], seconds=t["seconds"],
                     test_results=[TestResult(n, s) for n, s in t["test_results"]])
        for t in data
    ]


def filter_ignored(result: BinaryResult, ignored: set[str]) -> BinaryResult:
    if ignored:
        result.test_results = [t for t in result.test_results if test_function_name(t.name) not in ignored]
    return result


def score(gt_trials: list[BinaryResult], mutant_results: list[BinaryResult]) -> dict:
    usable = [t for t in gt_trials if t.error_code is None and t.test_results]
    names = sorted({t.name for trial in usable for t in trial.test_results})
    statuses = [trial.statuses() for trial in usable]
    flaky: set[str] = set()
    if len(usable) >= 2:
        flaky = {n for n in names if len({matrix_status(s, n) == "passed" for s in statuses}) > 1}
    valid = {
        n for n in names
        if n not in flaky and all(matrix_status(s, n) == "passed" for s in statuses)
    }
    validity_rate = (len(valid) / len(names)) if (usable and names) else 0.0
    killed = []
    for result in mutant_results:
        if result.error_code is not None or not valid:
            continue
        mstat = result.statuses()
        if any(matrix_status(mstat, n) != "passed" for n in valid):
            killed.append(result.binary_id)
    n_mutants = len(mutant_results)
    mutation_score = (len(killed) / n_mutants) if n_mutants else None
    return {
        "mutation_score": mutation_score,
        "validity_rate": validity_rate,
        "n_mutants": n_mutants,
        "n_mutants_killed": len(killed),
        "n_test_functions": len(names),
        "n_valid_tests": len(valid),
        "n_flaky_tests": len(flaky),
        "ground_truth_passed": bool(gt_trials) and all(
            t.error_code is None and t.test_results and all(x.status == "passed" for x in t.test_results)
            for t in gt_trials
        ),
        "killed_mutants": killed,
        "valid_tests": sorted(valid),
    }


def prefetch(meta: dict) -> None:
    """Download the reference executable, the non-skipped mutants and any reference
    support executables into BAKED. Run once while the verifier image is built."""
    iid, hf = meta["instance_id"], meta["hf"]
    download(hf_url(hf["reference_impl_repo"], hf["reference_impl_revision"], f"executable/{iid}/executable"),
             BAKED / "executable")
    manifest = download(hf_url(hf["mutants_repo"], hf["mutants_revision"], f"{iid}/mutants.json"),
                        BAKED / "mutants" / "mutants.json")
    skipped = set(meta.get("skipped_mutants", []))
    n = 0
    for entry in json.loads(manifest.read_text()).get("mutants", []):
        artifact = entry.get("artifact") or {}
        path = artifact.get("path")
        if entry["id"] in skipped or not path or artifact.get("compression") != "gzip":
            continue  # fetch_assets reports these as errored mutants, as upstream does
        blob = download(hf_url(hf["mutants_repo"], hf["mutants_revision"], f"{iid}/{path}"), BAKED / "mutants" / path)
        # Fail the image build on a damaged payload instead of grading with it.
        with tempfile.TemporaryDirectory() as tmp:
            unpack_mutant(entry["id"], blob, artifact["sha256"], Path(tmp) / "executable")
        n += 1
    support = [] if meta.get("support_executables_resolved", False) else \
        fetch_support_executables(meta, BAKED / "support")
    (BAKED / "support_resolved").touch()
    print(f"prefetched reference executable, {n} mutants, {len(support)} support executables into {BAKED}")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def write_outputs(summary: dict, details: dict) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    reward = summary.get("mutation_score")
    reward = float(reward) if reward is not None else 0.0
    rewards = {
        "reward": reward,
        "mutation_score": reward,
        "validity_rate": float(summary.get("validity_rate") or 0.0),
    }
    (LOG_DIR / "reward.json").write_text(json.dumps(rewards, indent=2, sort_keys=True))
    (LOG_DIR / "reward.txt").write_text(f"{reward}")
    (LOG_DIR / "testsuitebench_eval.json").write_text(json.dumps({**summary, **details}, indent=2, sort_keys=True))
    (LOG_DIR / "testsuitebench_eval.log").write_text("\n".join(LOG_LINES) + "\n")


def main() -> int:
    meta = json.loads((TESTS_DIR / "task_meta.json").read_text())
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    STATE.mkdir(parents=True, exist_ok=True)

    # Take the agent's suite out of /workspace before anything else runs there.
    submitted = WORKSPACE / "eval"
    clear_dir(SUBMISSION)
    if submitted.is_dir():
        subprocess.run(["cp", "-a", str(submitted), f"{SUBMISSION}/eval"], check=True)
        # The artifact transfer can hand files over with the host user's uid.
        # Keep the grader's copy root-owned; each run's copy belongs to RUN_USER.
        subprocess.run(["chown", "-R", "-h", "0:0", f"{SUBMISSION}/eval"], check=False)
    if not (SUBMISSION / "eval" / "run.sh").is_file():
        log("No eval/run.sh was submitted; mutation score is 0.")
        write_outputs(
            {"mutation_score": 0.0, "validity_rate": 0.0, "error_code": "missing_run_sh"},
            {"instance_id": meta["instance_id"]},
        )
        return 0
    # Like upstream, never trust a results.xml left behind by the agent.
    (SUBMISSION / "eval" / "results.xml").unlink(missing_ok=True)
    if restored := restore_symlinks(SUBMISSION / "eval"):
        log(f"restored {restored} symlinks from eval/{SYMLINK_MANIFEST}")

    log(f"Fetching reference executable and mutants for {meta['instance_id']}")
    gt, mutants, support = fetch_assets(meta)
    log(f"{len(mutants)} mutants, {len(support)} reference support executables")

    runner = Runner(meta, support)
    ignored = {test_function_name(n) for n in meta.get("ignored_tests", [])}
    trials = int(meta.get("reference_trials", 3))
    docker_cpus = int(meta.get("docker_cpus", 2))

    gt_trials: list[BinaryResult] = []
    cached = TESTS_DIR / REFERENCE_TRIALS
    if cached.is_file():
        gt_trials = load_trials(json.loads(cached.read_text()))
        # One fresh full-CPU trial on this machine joins the cached ones, so a
        # test that fails here (but passed where the cache was made) is not
        # valid, rather than failing for every mutant and counting as a kill.
        trials = 1
        log(f"loaded {len(gt_trials)} reference trials from tests/{REFERENCE_TRIALS}; "
            "running 1 more on this machine")
    for trial in range(trials):
        cpu_limit = max(1, docker_cpus // 4) if trial == 1 else None
        log(f"running reference trial {trial + 1}/{trials}")
        res = filter_ignored(runner.run("ground_truth", "ground_truth", gt, cpu_limit=cpu_limit,
                                         save_as=f"reference_trial_{trial + 1}"), ignored)
        gt_trials.append(res)
        passed = sum(t.status == "passed" for t in res.test_results)
        log(f"reference trial {trial + 1}/{trials}: {passed}/{len(res.test_results)} passed"
            + (f", error={res.error_code}" if res.error_code else "") + f" ({res.seconds}s)", live=False)

    save_log(REFERENCE_TRIALS.removesuffix(".json"), ".json", json.dumps(dump_trials(gt_trials)).encode())

    partial = score(gt_trials, [])
    mutant_results: list[BinaryResult] = []
    if partial["n_valid_tests"] == 0:
        # No test passes reliably on the reference, so no mutant can be killed;
        # skip the mutant runs (the score is 0 either way).
        log("No valid tests on the reference executable; skipping mutant runs.")
        mutant_results = [BinaryResult(m.id, "candidate", error_code="skipped_no_valid_tests") for m in mutants]
    else:
        for index, mutant in enumerate(mutants, 1):
            log(f"running mutant {index}/{len(mutants)}")
            res = filter_ignored(
                runner.run(mutant.id, "candidate", mutant.payload, error=mutant.error), ignored
            )
            mutant_results.append(res)
            log(f"mutant {index}/{len(mutants)} {mutant.id}: "
                + (f"error={res.error_code}" if res.error_code else
                   f"{sum(t.status == 'passed' for t in res.test_results)}/{len(res.test_results)} passed")
                + f" ({res.seconds}s)", live=False)

    summary = score(gt_trials, mutant_results)
    log(f"mutation_score={summary['mutation_score']} validity_rate={summary['validity_rate']:.3f} "
        f"killed={summary['n_mutants_killed']}/{summary['n_mutants']}")
    details = {
        "instance_id": meta["instance_id"],
        "reference_trials_source": "cached+1" if cached.is_file() else "run",
        "ground_truth_trials": [
            {"error_code": t.error_code, "error_details": t.error_details, "seconds": t.seconds,
             "n_tests": len(t.test_results), "n_passed": sum(x.status == "passed" for x in t.test_results)}
            for t in gt_trials
        ],
        # Reference tests that are not valid, with their status in each trial
        # (diagnostics only; capped to keep the file small).
        "invalid_tests": {
            n: [t.statuses().get(n, "missing") for t in gt_trials]
            for n in sorted({x.name for t in gt_trials for x in t.test_results})
            if n not in summary["valid_tests"]
        } if summary["n_test_functions"] else {},
        "mutants": [
            {"id": r.binary_id, "error_code": r.error_code, "error_details": r.error_details,
             "seconds": r.seconds, "killed": r.binary_id in summary["killed_mutants"]}
            for r in mutant_results
        ],
    }
    write_outputs(summary, details)
    publish_logs()
    flush_log()
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--prefetch"]:
        prefetch(json.loads((TESTS_DIR / "task_meta.json").read_text()))
        sys.exit(0)
    try:
        sys.exit(main())
    except Exception:
        # Infrastructure failure (e.g. an asset download): write diagnostics but
        # no reward, so Harbor records a verifier error instead of a 0 score.
        log("Verifier crashed:\n" + traceback.format_exc())
        publish_logs()
        flush_log()
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        (LOG_DIR / "testsuitebench_eval.log").write_text("\n".join(LOG_LINES) + "\n")
        sys.exit(1)
