"""Grade a diff in a fresh SWE-Need verifier. Run with python3 -I /tests/grade.py."""
import json
import os
import signal
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from types import SimpleNamespace


class BadPatch(Exception):
    pass


def read_overlay(assets, files):
    overlay = {}
    for name in files:
        if Path(name).is_absolute() or {".git", ".."}.intersection(Path(name).parts):
            raise ValueError("invalid overlay path")
        overlay[name] = (assets / "overlay" / name).read_bytes()
    if not overlay:
        raise ValueError("empty overlay")
    return overlay


def install_overlay(root, overlay):
    for name, data in overlay.items():
        target = root / name
        # A patch may have replaced an ancestor directory with a symlink.
        if target.parent.resolve() != target.parent:
            raise BadPatch("overlay_parent_changed")
        if not target.is_symlink() and target.is_dir():
            raise BadPatch("overlay_path_blocked")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
        except (NotADirectoryError, FileExistsError) as error:
            raise BadPatch("overlay_parent_changed") from error
        target.unlink(missing_ok=True)
        target.write_bytes(data)


def report_files(output):
    if output.is_symlink() or not output.is_dir():
        raise ValueError("invalid result directory")
    reports = []
    for file in output.iterdir():
        if file.name.startswith(("report", "rc_")):
            if file.is_symlink() or not file.is_file():
                raise ValueError("invalid result file")
            reports.append(file)
    return reports


def parse_results(parser, output, lang):
    report_files(output)
    tests, error = parser(str(output))
    tests = tests or {}
    if lang == "go":
        # Keep leaf tests only, just as pgcommon._parse_bench_out does.
        parents = {key[:i] for key in tests for i, char in enumerate(key) if char == "/"}
        tests = {key: value for key, value in tests.items() if key not in parents}
    return tests, error


def prepare_runner(root, lang, uid):
    """Allow builds and scratch output, keeping grader assets out of reach."""
    if not isinstance(uid, int) or uid <= 0:
        raise ValueError("invalid runner uid")
    for directory, children, _ in os.walk(root):
        children[:] = [d for d in children if d not in {".git", "node_modules", ".venv", "target"}]
        os.chown(directory, uid, uid, follow_symlinks=False)
        # Some test loaders write temporary files directly under this folder.
        modules = Path(directory) / "node_modules"
        if modules.is_dir() and not modules.is_symlink():
            os.chown(modules, uid, uid)
    if lang == "rs":
        # Cargo writes incremental artifacts and may need to register test binaries.
        for name in ("Cargo.toml", "Cargo.lock", "target"):
            path = root / name
            if path.exists() and not path.is_symlink():
                subprocess.run(["chown", "-R", "-h", f"{uid}:{uid}", str(path)], check=True)


def run_command(command, cwd, timeout, uid):
    options = {}
    if uid is not None:
        env = dict(os.environ, HOME="/tmp", GIT_CONFIG_COUNT="1",
                   GIT_CONFIG_KEY_0="safe.directory", GIT_CONFIG_VALUE_0="/src")
        options.update(user=uid, group=uid, extra_groups=[], env=env)
    with subprocess.Popen(
        ["/bin/bash", "-c", command], cwd=cwd, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, **options
    ) as proc:
        try:
            return proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return None
        finally:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def score(spec, run):
    """Mirror solve.grade's per-test retry rule and required-ID check."""
    expected = set(spec["expected_tests"])
    if not expected or len(expected) != len(spec["expected_tests"]):
        raise ValueError("invalid expected test IDs")
    command = spec["command"]
    tests, fault = run(command, 900)
    flaky = 0
    groups = spec.get("split_commands", [])
    if fault == "timeout" and len(groups) >= 2:
        # One verifier runs sequentially, with a bounded total fallback budget.
        tests = {}
        for group in groups:
            subset, fault = run(group, min(300, 900 // len(groups)))
            if fault or not subset:
                fault = fault or "empty_group"
                break
            tests.update(subset)
    elif not fault and any(value != "passed" for value in tests.values()):
        retry, fault = run(command, 900)
        if not fault and not retry:
            fault = "no_tests_ran"
        if not fault:
            for key, value in tests.items():
                if value != "passed" and retry.get(key) == "passed":
                    tests[key] = "passed"
                    flaky += 1
    missing = expected.difference(tests)
    if fault or not tests:
        reason = fault or "no_tests_ran"
    elif any(value != "passed" for value in tests.values()):
        reason = "tests_failed"
    elif missing:
        reason = "missing_expected"
    else:
        reason = "all_hidden_tests_pass"
    return dict(reason=reason, reward=int(reason == "all_hidden_tests_pass"),
                infra_error=bool(fault or not tests), counts=dict(Counter(tests.values())),
                passed=sum(tests.get(key) == "passed" for key in expected),
                missing=len(missing), extra=len(set(tests) - expected), flaky=flaky)


def evaluate(spec, native, parsers, attempts, *, root, assets, patch_file, output):
    lang = spec["lang"]
    overlay = read_overlay(assets, spec["files"])
    task = SimpleNamespace(lang=lang, overlay_files=lambda: spec.get("protected", spec["files"]))
    # Native helper configs precede the candidate patch. Only hidden tests come last.
    helpers = {key: overlay.pop(key) for key in spec.get("helpers", [])}
    if helpers:
        install_overlay(root, helpers)
    if patch_file.is_symlink() or not patch_file.is_file():
        raise BadPatch("missing_submission")
    # The filter needs text, but Git needs the original line endings and bytes.
    raw = patch_file.read_bytes().decode("utf-8", "surrogateescape")
    patch, dropped = native.filter_patch(task, raw)
    if patch.strip():
        applied = subprocess.run(
            ["git", "apply", "--recount", "--whitespace=nowarn", "-"],
            input=patch.encode("utf-8", "surrogateescape"), cwd=root, capture_output=True, timeout=60,
        )
        if applied.returncode:
            raise BadPatch("patch_apply_failed")
    cwd = root / Path(spec["workdir"]).relative_to("/src")
    if cwd.resolve() != cwd or not cwd.is_dir():
        raise BadPatch("workdir_changed")
    parser = native._rust_multi if spec["parser"] == "rust_multi" else parsers[spec["parser"]]
    uid = spec.get("runner_uid")
    if uid is not None:
        prepare_runner(root, lang, uid)

    def run(command, timeout):
        install_overlay(root, overlay)
        output.mkdir(exist_ok=True)
        for path in report_files(output):
            path.unlink()
        if uid is not None:
            os.chown(output, uid, uid)
        rc = run_command(command, cwd, timeout, uid)
        attempts.append(dict(rc=rc, timed_out=rc is None))
        if rc is None:
            return {}, "timeout"
        if rc < 0 or rc in {125, 126, 127, 137}:
            return {}, "runner_error"
        for name, data in overlay.items():
            path = root / name
            if (path.resolve() != path or not path.is_file()
                    or path.stat().st_size != len(data) or path.read_bytes() != data):
                raise BadPatch("overlay_modified")
        try:
            tests, error = parse_results(parser, output, lang)
        except Exception:
            return {}, "invalid_report"
        if error:
            return tests, "report_error"
        # The Go leaf filter can hide a parent or package failure.
        if lang == "go" and rc and tests and all(v == "passed" for v in tests.values()):
            return tests, "runner_error"
        return tests, None

    return dict(score(spec, run), dropped=len(dropped))


def publish(log, name, data):
    with tempfile.NamedTemporaryFile(dir=log, mode="w", delete=False) as handle:
        handle.write(data + "\n")
        # Harbor may collect a root-owned verifier bind mount as the host user.
        os.fchmod(handle.fileno(), 0o644)
    os.replace(handle.name, log / name)


def main():
    assets = Path(__file__).resolve().parent
    log = Path("/logs/verifier")
    log.mkdir(parents=True, exist_ok=True)
    publish(log, "reward.txt", "0")
    detail = dict(tag=None, expected=0, passed=0, missing=0, extra=0, counts={},
                  attempts=[], reason="verifier_error", infra_error=True, reward=0)
    try:
        sys.path.insert(0, str(assets))
        import adapters
        import native
        spec = json.loads((assets / "spec.json").read_text())
        if spec.get("runner_uid", 0) <= 0:
            raise ValueError("verifier requires a separate test user")
        for protected in (assets, log, Path("/submission")):
            protected.chmod(0o700)
        detail.update(tag=spec["tag"], expected=len(spec["expected_tests"]),
                      missing=len(spec["expected_tests"]))
        detail.update(evaluate(spec, native, adapters.PARSERS, detail["attempts"],
                               root=Path("/src"), assets=assets,
                               patch_file=Path("/submission/agent.patch"), output=Path("/out")))
    except BadPatch as error:
        detail.update(reason=str(error), infra_error=False)
    except Exception as error:
        detail.update(error=type(error).__name__)
    return write_verdict(log, detail)


def write_verdict(log, detail):
    publish(log, "detail.json", json.dumps(detail, sort_keys=True))
    publish(log, "reward.txt", str(detail["reward"]))
    return 0 if detail["reward"] == 1 else 1


if __name__ == "__main__":
    raise SystemExit(main())
