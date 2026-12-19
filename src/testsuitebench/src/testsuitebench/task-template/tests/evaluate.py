"""TestSuiteBench verifier: mutation-test the agent's suite inside one sandbox.

Port of ``programbench.eval.test_suite_eval`` (eth-sri/testsuitebench) to a
single Harbor verifier container. Upstream starts a fresh container per
executable under test; here every run starts from a pristine copy of the
cleanroom workspace and the home directory, processes left behind by the
previous run are killed, and everything else the run created is deleted, so all
runs see the same starting state.

The suite runs as root, as upstream (several upstream suites depend on it), but
every executable is graded in the same container. To keep a run from telling
the reference from a mutant other than by running it, and from leaving
information for a later run:

* The reference executable and the mutants exist only in one unnamed file that
  the grader holds open (``Vault``). The grader is not dumpable and runs the
  suite without CAP_SYS_PTRACE, CAP_DAC_READ_SEARCH or CAP_SYS_ADMIN, so the
  suite cannot reach that file or the grader's memory through /proc. The baked
  copies, the downloads and /tests are deleted before the first run. Per-run
  logs stay in memory, and everything the grader prints is held in another
  unnamed file (``HeldOutput``), until grading ends: Harbor writes the grader's
  output to /logs/verifier, where a run could read it (or watch it grow) to
  learn whether it grades the reference or a mutant.
* After every run, everything the run created outside the workspace and the
  home directory is deleted and directory timestamps are restored
  (``FsGuard``). Small files under /etc, /var, /tmp, /run and the top of
  $CARGO_HOME are backed up before the first run and put back if a run
  changes or deletes them; an empty file may be touched as long as it stays
  empty (lock files). Any other change to something that existed before
  grading cannot be undone and stops grading with no reward. Suite processes
  are the OOM killer's first choice, so memory-hungry tests die before the
  grader does.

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

import errno
import gzip
import hashlib
import json
import os
import re
import shutil
import stat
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
from typing import BinaryIO, NamedTuple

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
SUPPORT_DIR = STATE / "support"
VAULT_DIR = STATE / "vault"
REFERENCE_KEY = "reference"
WATCHDOG = TESTS_DIR / "pytest_watchdog.py"
# Per-run diagnostics, held in memory during grading (the suite can read any
# file) and written to LOG_DIR only after the last run.
PENDING_LOGS: dict[str, bytes] = {}

MAX_JUNIT_XML_BYTES = 16 * 1024 * 1024
MAX_RAW_JUNIT_XML_BYTES = 256 * 1024 * 1024
MAX_DIAGNOSTIC_CHARS = 4096
SUPPORT_RESERVED_NAMES = {"build.sh", "compile.sh", "executable", "executable_cov", "executable_nocov", "run.sh"}
INVALID_XML_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff￾￿]")

LOG_LINES: list[str] = []


def log(message: str, *, live: bool = True) -> None:
    """Record a log line. Printed lines go to HeldOutput during grading;
    live=False lines (run results) appear only in the full log at the end."""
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


def save_log(name: str | None, suffix: str, data: bytes | None, limit: int = 20 * 1024 * 1024) -> None:
    if name and data:
        PENDING_LOGS[f"{name}{suffix}"] = data[-limit:]


def publish_logs() -> None:
    """Write the per-run diagnostics into LOG_DIR once grading is over."""
    if PENDING_LOGS:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        for name, data in PENDING_LOGS.items():
            (LOG_DIR / name).write_bytes(data)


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
    key: str | None  # in the Vault; None for a mutant without a usable payload
    error: str | None = None


class InfraError(Exception):
    """A grader-side failure while preparing or starting a run. It is not the
    suite's fault, so it propagates and the verifier records no reward."""


class ChecksumError(InfraError):
    pass


def unpack_mutant(mid: str, blob: Path, sha256: str, out: BinaryIO) -> None:
    """Decompress a gzip mutant payload into out and check its SHA-256."""
    digest = hashlib.sha256()
    with gzip.open(blob, "rb") as src:
        for chunk in iter(lambda: src.read(1024 * 1024), b""):
            digest.update(chunk)
            out.write(chunk)
    if digest.hexdigest() != sha256:
        raise ChecksumError(f"hash mismatch for {mid}: expected {sha256}, got {digest.hexdigest()}")


class Vault:
    """The executables under test, kept in one unnamed file that only the
    grader holds open. Nothing on the filesystem names it, the descriptor is
    not inherited by child processes, and /proc/<grader>/fd is closed to the
    suite because the grader is not dumpable (make_undumpable)."""

    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        self.file = tempfile.TemporaryFile(dir=directory)
        self.index: dict[str, tuple[int, int]] = {}

    def _store(self, key: str, fill) -> None:
        start = self.file.seek(0, os.SEEK_END)
        try:
            fill(self.file)
        except BaseException:
            self.file.truncate(start)
            raise
        self.file.flush()
        self.index[key] = (start, self.file.tell() - start)

    def add_file(self, key: str, path: Path) -> None:
        def fill(out: BinaryIO) -> None:
            with path.open("rb") as src:
                shutil.copyfileobj(src, out, length=1024 * 1024)
        self._store(key, fill)

    def add_gzip(self, key: str, blob: Path, sha256: str) -> None:
        self._store(key, lambda out: unpack_mutant(key, blob, sha256, out))

    def write_to(self, key: str, out: BinaryIO) -> None:
        start, remaining = self.index[key]
        self.file.seek(start)
        while remaining:
            chunk = self.file.read(min(1024 * 1024, remaining))
            if not chunk:
                raise InfraError(f"vault entry {key} is truncated")
            out.write(chunk)
            remaining -= len(chunk)

    def extract(self, key: str, target: Path) -> None:
        with target.open("wb") as out:
            self.write_to(key, out)
        target.chmod(0o755)


def fetch_assets(meta: dict, vault: Vault) -> tuple[str, list[Mutant], list[Path]]:
    """Load the reference executable and the mutants into the vault; return the
    reference's key, the mutants and the reference support executables."""
    iid = meta["instance_id"]
    hf = meta["hf"]
    bundled = BAKED if BAKED.is_dir() else TESTS_DIR / "assets"

    gt = bundled / "executable"
    if not gt.is_file():
        gt = download(
            hf_url(hf["reference_impl_repo"], hf["reference_impl_revision"], f"executable/{iid}/executable"),
            ASSETS / "executable",
        )
    vault.add_file(REFERENCE_KEY, gt)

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
        key = f"mutant:{mid}"
        vault.add_gzip(key, blob, artifact["sha256"])
        mutants.append(Mutant(mid, key))

    # Support executables are copied into every run's workspace, so they are
    # not secret; they move out of the baked assets, which hide_grader_files()
    # deletes.
    SUPPORT_DIR.mkdir(parents=True, exist_ok=True)
    support = []
    for helper in sorted((bundled / "support").glob("*")) if (bundled / "support").is_dir() else []:
        shutil.copy2(helper, SUPPORT_DIR / helper.name)
        support.append(SUPPORT_DIR / helper.name)
    if not support and not meta.get("support_executables_resolved", False) \
            and not (bundled / "support_resolved").is_file():
        support = fetch_support_executables(meta, SUPPORT_DIR)
    return REFERENCE_KEY, mutants, support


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


class IsolationError(InfraError):
    """The grader failed to undo a run's changes (an infrastructure failure:
    no reward)."""


class IsolationViolation(Exception):
    """A run changed something that existed before grading and is not backed
    up, so later runs would not start from the same state. The suite caused
    it, so the task scores 0 (with error_code isolation_violation) rather than
    recording no reward, which Harbor would leave out of the job's mean."""


def hide_grader_files() -> None:
    """Delete every named copy of the reference executable, the mutants and the
    task metadata once they are in the vault. The suite runs as root and could
    read them otherwise; earlier image layers are out of its reach."""
    for path in (BAKED, ASSETS):
        shutil.rmtree(path, ignore_errors=True)
    if TESTS_DIR.is_dir():
        for child in TESTS_DIR.iterdir():
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink(missing_ok=True)
    left = [str(p) for p in (BAKED, ASSETS) if p.exists()]
    left += [str(p) for p in TESTS_DIR.iterdir()] if TESTS_DIR.is_dir() else []
    if left:
        raise InfraError(f"could not delete the grader's files: {left}")


PR_SET_DUMPABLE = 4
PR_CAPBSET_DROP = 24
# Capabilities that would let a root suite read the grader's memory or open
# files (CAP_SYS_PTRACE), open files by handle (CAP_DAC_READ_SEARCH), or mount
# and unshare its way around the checks (CAP_SYS_ADMIN), plus raw device and
# module access. None is in Docker's default set, which upstream runs with;
# they are dropped from the suite's bounding set wherever the sandbox grants them.
DROPPED_CAPS = {2: "CAP_DAC_READ_SEARCH", 16: "CAP_SYS_MODULE", 17: "CAP_SYS_RAWIO",
                19: "CAP_SYS_PTRACE", 21: "CAP_SYS_ADMIN"}


def prctl(*args: int) -> int:
    """Call prctl(2); returns 0 or the errno."""
    import ctypes

    lib = ctypes.CDLL(None, use_errno=True)
    return 0 if lib.prctl(*args, *[0] * (5 - len(args))) == 0 else ctypes.get_errno()


def make_undumpable() -> None:
    """Close /proc/<grader>/{mem,fd,...} to other processes, root included,
    unless they hold CAP_SYS_PTRACE (dropped for the suite)."""
    if err := prctl(PR_SET_DUMPABLE, 0):
        raise InfraError(f"prctl(PR_SET_DUMPABLE, 0) failed: {os.strerror(err)}")


def capabilities_to_drop() -> list[int]:
    """The DROPPED_CAPS this process could pass on: in its bounding,
    inheritable or ambient set."""
    try:
        status = Path("/proc/self/status").read_text()
    except OSError:
        return []
    held = 0
    for name in ("CapBnd", "CapInh", "CapAmb"):
        if match := re.search(rf"^{name}:\s*([0-9a-f]+)", status, re.M):
            held |= int(match.group(1), 16)
    return [cap for cap in DROPPED_CAPS if held >> cap & 1]


PR_CAP_AMBIENT, PR_CAP_AMBIENT_CLEAR_ALL = 47, 4
_LINUX_CAPABILITY_VERSION_3 = 0x20080522


def suite_preexec(caps: list[int]):
    """preexec_fn for the suite: make it the OOM killer's first choice (raising
    oom_score_adj needs no privilege; children inherit it), then take caps out
    of its bounding and inheritable sets and clear its ambient set before exec.
    For a root exec the new permitted set is inheritable | bounding (ambient is
    cleared too), so all three must lose them. Any failure aborts the exec."""
    import ctypes

    class Header(ctypes.Structure):
        _fields_ = [("version", ctypes.c_uint32), ("pid", ctypes.c_int)]

    class Data(ctypes.Structure):
        _fields_ = [("effective", ctypes.c_uint32), ("permitted", ctypes.c_uint32),
                    ("inheritable", ctypes.c_uint32)]

    libc = ctypes.CDLL(None, use_errno=True)
    header, data = Header(_LINUX_CAPABILITY_VERSION_3, 0), (Data * 2)()

    def setup() -> None:
        try:
            with open("/proc/self/oom_score_adj", "w") as handle:
                handle.write("1000")
        except OSError:
            pass
        if not caps:
            return
        for cap in caps:
            if prctl(PR_CAPBSET_DROP, cap):
                os._exit(125)
        if libc.capget(ctypes.byref(header), data) != 0:
            os._exit(125)
        for cap in caps:
            data[cap // 32].inheritable &= ~(1 << (cap % 32))
        if libc.capset(ctypes.byref(header), data) != 0:
            os._exit(125)
        if prctl(PR_CAP_AMBIENT, PR_CAP_AMBIENT_CLEAR_ALL) not in (0, errno.EINVAL):
            os._exit(125)  # EINVAL: a kernel without ambient capabilities
    return setup


class HeldOutput:
    """Send everything the grader writes to stdout and stderr into an unnamed
    file until ``release``. Harbor redirects both into
    /logs/verifier/test-stdout.txt, which a root suite can read: its progress
    lines, or just its growing size, would tell a run how many runs came
    before it and so whether it grades the reference or a mutant."""

    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        sys.stdout.flush()
        sys.stderr.flush()
        self.saved = (os.dup(1), os.dup(2))  # not inherited by child processes
        self.buffer = tempfile.TemporaryFile(dir=directory)
        # Helper commands the grader runs (cp, ipcrm) write here too; the
        # suite gets its own pipes.
        os.dup2(self.buffer.fileno(), 1)
        os.dup2(self.buffer.fileno(), 2)

    def release(self) -> None:
        sys.stdout.flush()
        sys.stderr.flush()
        os.dup2(self.saved[0], 1)
        os.dup2(self.saved[1], 2)
        self.buffer.seek(0)
        while chunk := self.buffer.read(1024 * 1024):
            view = memoryview(chunk)
            while view:
                view = view[os.write(1, view):]


class Entry(NamedTuple):
    dev: int
    ino: int
    mode: int
    uid: int
    gid: int
    size: int
    mtime: int
    ctime: int
    rdev: int

    @classmethod
    def of(cls, st: os.stat_result) -> "Entry":
        return cls(st.st_dev, st.st_ino, st.st_mode, st.st_uid, st.st_gid, st.st_size,
                   st.st_mtime_ns, st.st_ctime_ns, st.st_rdev)

    def same_object(self, other: "Entry") -> bool:
        return self[:5] == other[:5]


BACKUP_TREES = ("/etc", "/var", "/tmp", "/run")
BACKUP_MAX_FILE = 1024 * 1024
BACKUP_BUDGET = 256 * 1024 * 1024


class FsGuard:
    """Undo what a run did to the filesystem outside the paths in ``skip``.

    ``snapshot`` records every entry (lstat) before the first run, and small
    files under ``backup_trees`` and the top level of ``backup_dirs`` are
    copied into ``vault``. After each run:

    * entries that are new are deleted;
    * backed-up entries that were changed, replaced or deleted are put back
      (directories under ``backup_trees`` are recreated, symlinks re-pointed,
      files rewritten);
    * an empty file that is still empty is accepted (lock files);
    * directories get their mtime back.

    Any other change to an entry that existed before (content, owner, mode,
    inode, deletion) cannot be undone and raises IsolationError. Access times
    and ctimes are not restored: resetting atimes would copy every file the run
    read out of the image's lower layers, and ctimes cannot be set.
    """

    def __init__(self, root: str = "/", skip: set[str] = frozenset(), *, vault: Vault | None = None,
                 backup_trees: tuple[str, ...] = (), backup_dirs: tuple[str, ...] = (),
                 max_file: int = BACKUP_MAX_FILE, budget: int = BACKUP_BUDGET):
        self.root = root
        self.skip = set(skip)
        self.vault = vault
        self.trees = tuple(t.rstrip("/") for t in backup_trees)
        self.dirs = {d.rstrip("/") for d in backup_dirs}
        self.snapshot = self.scan()
        self.files: dict[str, str] = {}  # path -> vault key
        self.links: dict[str, str] = {}  # path -> link target
        used = 0
        for path in sorted(self.snapshot):
            entry = self.snapshot[path]
            if not self.backed_up_area(path):
                continue
            try:
                if stat.S_ISLNK(entry.mode):
                    self.links[path] = os.readlink(path)
                elif stat.S_ISREG(entry.mode) and vault is not None and entry.size <= max_file \
                        and used + entry.size <= budget:
                    vault.add_file(f"fs:{path}", Path(path))
                    self.files[path] = f"fs:{path}"
                    used += entry.size
            except OSError:
                continue

    def in_tree(self, path: str) -> bool:
        return any(path.startswith(t + "/") for t in self.trees)

    def backed_up_area(self, path: str) -> bool:
        return self.in_tree(path) or os.path.dirname(path) in self.dirs

    def restorable(self, path: str, entry: Entry) -> bool:
        if stat.S_ISDIR(entry.mode):
            return self.in_tree(path)
        return path in self.files or path in self.links

    def scan(self) -> dict[str, Entry]:
        found: dict[str, Entry] = {}
        stack = [self.root]
        while stack:
            try:
                entries = os.scandir(stack.pop())
            except OSError:
                continue
            with entries:
                for item in entries:
                    if item.path in self.skip:
                        continue
                    try:
                        entry = Entry.of(item.stat(follow_symlinks=False))
                    except OSError:
                        continue
                    found[item.path] = entry
                    if stat.S_ISDIR(entry.mode):
                        stack.append(item.path)
        return found

    def _put_back(self, path: str, old: Entry) -> None:
        """Recreate ``path`` as it was in the snapshot (contents of directories
        are handled by the caller, parents first)."""
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            st = None
        if st is not None:
            keep = stat.S_ISREG(old.mode) and stat.S_ISREG(st.st_mode) or \
                stat.S_ISDIR(old.mode) and stat.S_ISDIR(st.st_mode)
            if not keep:
                if stat.S_ISDIR(st.st_mode):
                    shutil.rmtree(path)
                else:
                    os.unlink(path)
        if stat.S_ISDIR(old.mode):
            os.makedirs(path, exist_ok=True)
        elif stat.S_ISLNK(old.mode):
            os.symlink(self.links[path], path)
        else:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as out:
                self.vault.write_to(self.files[path], out)
        os.lchown(path, old.uid, old.gid)
        if not stat.S_ISLNK(old.mode):
            os.chmod(path, stat.S_IMODE(old.mode))
            os.utime(path, ns=(old.mtime, old.mtime))
        else:
            os.utime(path, ns=(old.mtime, old.mtime), follow_symlinks=False)

    def restore(self) -> None:
        """Call right after a run's processes are gone."""
        current = self.scan()
        problems: list[str] = []  # the grader could not undo something
        changes: list[str] = []  # the suite changed something not backed up
        removed: set[str] = set()
        touched_dirs: set[str] = set()
        for path in sorted(p for p in current if p not in self.snapshot):
            if any(a in removed for a in self._ancestors(path)):
                continue
            try:
                if stat.S_ISDIR(current[path].mode):
                    shutil.rmtree(path)
                else:
                    os.unlink(path)
            except FileNotFoundError:
                pass
            except OSError as exc:
                problems.append(f"cannot remove {path}: {exc}")
            removed.add(path)
            touched_dirs.add(os.path.dirname(path))
        for path in sorted(self.snapshot):
            old = self.snapshot[path]
            cur = current.get(path)
            if cur is not None and cur.same_object(old):
                if stat.S_ISDIR(old.mode):
                    if cur.mtime != old.mtime:
                        touched_dirs.add(path)
                    continue
                if cur.ctime == old.ctime or (stat.S_ISREG(old.mode) and old.size == 0 and cur.size == 0):
                    if cur.mtime != old.mtime:
                        try:
                            os.utime(path, ns=(os.lstat(path).st_atime_ns, old.mtime), follow_symlinks=False)
                        except OSError as exc:
                            problems.append(f"cannot restore the mtime of {path}: {exc}")
                    continue
                if not (stat.S_ISREG(old.mode) or stat.S_ISLNK(old.mode)):
                    if cur.rdev != old.rdev:
                        changes.append(f"changed device {path}")
                    continue
            if not self.restorable(path, old):
                changes.append(f"deleted {path}" if cur is None else
                               f"modified {path}" if cur.same_object(old) else
                               f"replaced or re-owned/re-moded {path}")
                continue
            try:
                self._put_back(path, old)
                self.snapshot[path] = Entry.of(os.lstat(path))
            except OSError as exc:
                problems.append(f"cannot put back {path}: {exc}")
                continue
            touched_dirs.add(os.path.dirname(path))
        for path in touched_dirs:
            old = self.snapshot.get(path)
            if old is None or not stat.S_ISDIR(old.mode):
                continue
            try:
                os.utime(path, ns=(os.lstat(path).st_atime_ns, old.mtime), follow_symlinks=False)
            except OSError as exc:
                problems.append(f"cannot restore the mtime of {path}: {exc}")
        def shown(items: list[str]) -> str:
            return "; ".join(items[:20]) + (f"; and {len(items) - 20} more" if len(items) > 20 else "")
        if problems:
            raise IsolationError(f"could not undo the run's filesystem changes: {shown(problems + changes)}")
        if changes:
            raise IsolationViolation(f"the run changed files that existed before grading: {shown(changes)}")

    def _ancestors(self, path: str):
        parent = os.path.dirname(path)
        while parent and parent != path and len(parent) >= len(self.root):
            yield parent
            path, parent = parent, os.path.dirname(parent)


class Runner:
    def __init__(self, meta: dict, support: list[Path], vault: Vault):
        self.meta = meta
        self.support = support
        self.vault = vault
        self.run_timeout = int(meta.get("run_timeout_sec", 3600))
        self.subprocess_timeout = int(meta.get("subprocess_timeout_sec", 300))
        BASELINE_PIDS.update(pid1_children())
        # Upstream runs every executable in a fresh container. The home
        # directory is copied once and restored before each run; everything
        # else is checked and cleaned by the FsGuard after each run.
        HOME_BASELINE.parent.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(HOME_BASELINE, ignore_errors=True)
        HOME_BASELINE.mkdir()
        if HOME.is_dir():
            subprocess.run(["cp", "-a", f"{HOME}/.", f"{HOME_BASELINE}/"], check=True)
        purelib = task_purelib()
        shutil.copy2(WATCHDOG, Path(purelib) / "pytest_watchdog.py")
        self.drop_caps = capabilities_to_drop()
        hide_grader_files()
        cargo_home = os.environ.get("CARGO_HOME") or "/usr/local/cargo"
        self.guard = FsGuard("/", {"/proc", "/sys", "/dev/pts", str(WORKSPACE), str(HOME)},
                             vault=vault, backup_trees=BACKUP_TREES, backup_dirs=(cargo_home,))

    def prepare_workspace(self, key: str) -> None:
        kill_strays()
        if shutil.which("ipcrm"):  # System V shared memory, semaphores, queues
            subprocess.run(["ipcrm", "--all"], check=False, capture_output=True)
        clear_dir(WORKSPACE)
        clear_dir(HOME)
        subprocess.run(["cp", "-a", f"{HOME_BASELINE}/.", f"{HOME}/"], check=True)
        subprocess.run(["cp", "-a", f"{PRISTINE}/.", f"{WORKSPACE}/"], check=True)
        for stale in ("executable", "eval", "results.xml"):
            target = WORKSPACE / stale
            if target.is_dir():
                shutil.rmtree(target)
            elif target.exists() or target.is_symlink():
                target.unlink()
        self.vault.extract(key, WORKSPACE / "executable")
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

    def run(self, binary_id: str, role: str, binary: str | None, *, cpu_limit: int | None = None,
            error: str | None = None, save_as: str | None = None) -> BinaryResult:
        """Run eval/run.sh against one binary (a vault key). ``save_as`` keeps its
        output and results.xml in the verifier logs (diagnostics only)."""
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
                    preexec_fn=suite_preexec(self.drop_caps),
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
                self.guard.restore()  # raises IsolationViolation (score 0) or IsolationError (no reward)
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
        except (InfraError, IsolationViolation):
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
        with open(os.devnull, "wb") as sink:
            unpack_mutant(entry["id"], blob, artifact["sha256"], sink)
        n += 1
    if meta.get("support_executables_resolved", False):
        # Resolved at generation time (from the bundled reference tests) into
        # tests/assets/support; fetch_assets reads only BAKED once it exists.
        support = []
        bundled = TESTS_DIR / "assets" / "support"
        for helper in sorted(bundled.glob("*")) if bundled.is_dir() else []:
            (BAKED / "support").mkdir(parents=True, exist_ok=True)
            shutil.copy2(helper, BAKED / "support" / helper.name)
            support.append(BAKED / "support" / helper.name)
    else:
        support = fetch_support_executables(meta, BAKED / "support")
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
        # The artifact transfer can hand files over with the host user's uid;
        # the suite runs as root, as upstream.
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
    vault = Vault(VAULT_DIR)
    gt, mutants, support = fetch_assets(meta, vault)
    log(f"{len(mutants)} mutants, {len(support)} reference support executables")

    ignored = {test_function_name(n) for n in meta.get("ignored_tests", [])}
    trials = int(meta.get("reference_trials", 3))
    docker_cpus = int(meta.get("docker_cpus", 2))

    gt_trials: list[BinaryResult] = []
    cached = TESTS_DIR / REFERENCE_TRIALS
    used_cache = cached.is_file()
    if used_cache:
        gt_trials = load_trials(json.loads(cached.read_text()))
        # One fresh full-CPU trial on this machine joins the cached ones, so a
        # test that fails here (but passed where the cache was made) is not
        # valid, rather than failing for every mutant and counting as a kill.
        trials = 1
        log(f"loaded {len(gt_trials)} reference trials from tests/{REFERENCE_TRIALS}; "
            "running 1 more on this machine")

    # Deletes /tests and the baked assets, then snapshots the filesystem.
    runner = Runner(meta, support, vault)
    if runner.drop_caps:
        log("dropping from the suite's capabilities: " + ", ".join(DROPPED_CAPS[c] for c in runner.drop_caps))
    try:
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
                    runner.run(mutant.id, "candidate", mutant.key, error=mutant.error), ignored
                )
                mutant_results.append(res)
                log(f"mutant {index}/{len(mutants)} {mutant.id}: "
                    + (f"error={res.error_code}" if res.error_code else
                       f"{sum(t.status == 'passed' for t in res.test_results)}/{len(res.test_results)} passed")
                    + f" ({res.seconds}s)", live=False)
    except IsolationViolation as exc:
        log(f"Isolation violation: {exc}")
        write_outputs(
            {"mutation_score": 0.0, "validity_rate": 0.0, "error_code": "isolation_violation"},
            {"instance_id": meta["instance_id"], "error_details": str(exc)[-4000:]},
        )
        publish_logs()
        flush_log()
        return 0

    summary = score(gt_trials, mutant_results)
    log(f"mutation_score={summary['mutation_score']} validity_rate={summary['validity_rate']:.3f} "
        f"killed={summary['n_mutants_killed']}/{summary['n_mutants']}")
    details = {
        "instance_id": meta["instance_id"],
        "reference_trials_source": "cached+1" if used_cache else "run",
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
    make_undumpable()  # before any secret is in memory or open
    held = HeldOutput(STATE)
    code = 1
    try:
        code = main()
    except Exception:
        # Infrastructure failure (e.g. an asset download): write diagnostics but
        # no reward, so Harbor records a verifier error instead of a 0 score.
        log("Verifier crashed:\n" + traceback.format_exc())
        publish_logs()
        flush_log()
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        (LOG_DIR / "testsuitebench_eval.log").write_text("\n".join(LOG_LINES) + "\n")
    finally:
        held.release()
    sys.exit(code)
