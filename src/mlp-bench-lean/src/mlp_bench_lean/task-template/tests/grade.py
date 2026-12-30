"""Separate-environment verifier. Only the candidate Lean compiler runs as nobody."""

import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from mlpbench.benchmarks import forward_construction as bench
from mlpbench.core.jsonio import trim_log
from mlpbench.core.leantext import build_axiom_check_file
from mlpbench.prove.scoring import score_from_output


def submission(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return ""
    if not stat.S_ISREG(info.st_mode):
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return ""


def compile_source(text, *, production, timeout=900):
    # The trusted workspace, verifier logs and package files are never writable by Lean.
    options = {}
    if production:
        if os.geteuid() != 0:
            raise RuntimeError("Verifier supervisor must start as root")
        options = {"user": "nobody", "group": "nogroup", "extra_groups": []}
    env = {
        k: v
        for k, v in os.environ.items()
        if k
        in {"PATH", "LEAN_PATH", "LEAN_SYSROOT", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"}
    }
    with tempfile.TemporaryDirectory() as tmp:
        candidate = Path(tmp) / "check.lean"
        candidate.write_text(text, encoding="utf-8")
        if production:
            os.chmod(tmp, 0o755)
            candidate.chmod(0o444)
            env.update(HOME="/nonexistent", PATH="/opt/lean/bin:/usr/bin:/bin")
        with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
            proc = subprocess.run(
                ["lean", "-j", "2", str(candidate)],
                timeout=timeout,
                check=False,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=stdout,
                stderr=stderr,
                **options,
            )
            if proc.returncode not in (0, 1):
                raise RuntimeError(f"Lean interrupted, status {proc.returncode}")
            logs = []
            for stream in [stdout, stderr]:
                stream.seek(0)
                log = stream.read(16 * 1024 * 1024 + 1)
                if len(log) > 16 * 1024 * 1024:
                    raise RuntimeError("Excessive compiler output, inspect trial")
                logs.append(log.decode("utf-8", errors="replace"))
            return proc.returncode, logs


def diagnostic(text, compile_fn):
    """Native supplementary file check. An unfinished sibling does not erase credit."""
    if not text.strip():
        return False
    code, logs = compile_fn(text)
    if code and not any(re.search(r"error(?:\([^)]*\))?:", s) for s in logs):
        raise RuntimeError("Whole-file check failed without a candidate diagnostic")
    return code == 0 and not any(
        token in log
        for log in logs
        for token in ("declaration uses 'sorry'", "declaration uses `sorry`")
    )


def preflight(compile_fn):
    # Calibration must succeed before a compiler error can count as a model outcome.
    status, _ = compile_fn("import Mathlib\nexample : 2 + 2 = 4 := by norm_num\n")
    if status:
        raise RuntimeError("Mathlib preflight failed")


def evaluate(row, text, compile_fn):
    if not text.strip():
        return [False] * row.n_targets, "empty"
    code, logs = compile_fn(build_axiom_check_file(text, row.target_names))
    if code and not any(re.search(r"error(?:\([^)]*\))?:", s) for s in logs):
        raise RuntimeError("Lean failed without a candidate diagnostic")
    combined = "\n".join(trim_log(s) for s in logs)
    score = score_from_output(row, text, combined)
    if score.kernel_unsound:
        raise RuntimeError("Review nonstandard axioms before grading")
    # Repeated reports can be legitimate debugging output. Require review if ambiguous.
    for decl in score.decls:
        if decl.solved:
            pattern = rf"(?m)^'[\w.]*\b{re.escape(decl.name)}' (?:depends on axioms|does not depend)"
            if len(re.findall(pattern, "\n".join(logs))) != 1:
                raise RuntimeError("Ambiguous axiom report")
    flags = [t.solved for t in score.targets]
    # A stream truncated inside a target verdict needs review, never silent rescaling.
    if any(len(s) > 5000 for s in logs):
        full = score_from_output(row, text, "\n".join(logs))
        if flags != [t.solved for t in full.targets]:
            raise RuntimeError("Native diagnostics were truncated across a verdict")
    return flags, "diagnostic" if code else "compiled"


def record(row, flags, status, directory, whole_file_ok=None):
    if len(flags) != row.n_targets or not all(type(f) is bool for f in flags):
        raise ValueError("Incomplete verdicts")
    report = {
        "target_order": hashlib.sha256(
            json.dumps([t.target_id for t in row.targets]).encode()
        ).hexdigest(),
        "id": row.id,
        "targets": row.n_targets,
        "solved": sum(flags),
        "status": status,
        "flags": flags,
        "whole_file_ok": whole_file_ok,
    }
    (directory / "targets.json").write_text(json.dumps(report) + "\n")
    fraction = sum(flags) / len(flags)
    metrics = {"reward": fraction, "research": int(row.n_targets == 3)}
    (directory / "reward.json").write_text(json.dumps(metrics) + "\n")
    (directory / "reward.txt").write_text(f"{fraction}\n")


def main():
    import pwd

    logs = Path("/logs/verifier")
    if (
        os.geteuid() != 0
        or logs.is_symlink()
        or logs.stat().st_uid == pwd.getpwnam("nobody").pw_uid
    ):
        raise RuntimeError("Unsafe verifier owner or log path")
    # The log directory may be mounted. Preserve ownership and restore its mode.
    mode = stat.S_IMODE(logs.stat().st_mode)
    os.chown(HERE, 0, 0)
    HERE.chmod(0o700)
    (row,) = bench.load(HERE / "row.jsonl", validate_totals=False)
    text = submission(Path("/work") / (row.id + ".lean"))

    def compile_fn(s):
        return compile_source(s, production=True)

    try:
        logs.chmod(0o700)
        preflight(lambda s: compile_source(s, production=True, timeout=120))
        flags, status = evaluate(row, text, compile_fn)
        whole = diagnostic(text, compile_fn)
        record(row, flags, status, logs, whole)
    finally:
        logs.chmod(mode)


if __name__ == "__main__":
    main()
