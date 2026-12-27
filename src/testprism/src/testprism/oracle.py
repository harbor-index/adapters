"""Package upstream reference tests as a TestPrism Oracle submission."""

import json
import shlex
import shutil
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

import yaml

from .environments import DEVEVAL_PRIVATE, DEVEVAL_REPO, TEMPLATE

SUPPORT = Path(__file__).with_name("oracle_support")
_PARSERS = {"pytest", "swebench", "sweperf", "swepolybench"}
_TEST_CONFIG_FIELDS = {
    "repo", "instance_id", "base_commit", "environment_setup_commit", "version",
    "FAIL_TO_PASS", "PASS_TO_PASS", "fail_to_pass", "pass_to_pass", "F2P", "P2P",
    "test_patch", "log_parser", "test_cmds", "test_command", "language",
    "selected_test_files_to_run", "repo_language",
}
_IGNORE = shutil.ignore_patterns(".DS_Store", ".meta", "__pycache__", "solution.sh", "*.pyc")


def _expected_tests(patch_set_dir: Path) -> list[str]:
    oracle = json.loads((patch_set_dir / "manifest.json").read_bytes())["oracle"]
    f2p, p2p = oracle["f2p_tests"], oracle["p2p_tests"]
    if not f2p or any(
        not isinstance(tests, list) or any(not isinstance(test, str) or not test for test in tests)
        for tests in (f2p, p2p)
    ):
        raise ValueError(f"Invalid Oracle test IDs: {patch_set_dir}")
    return list(dict.fromkeys(f2p + p2p))


def _copy_tests(task: Path, target: Path) -> None:
    if (task / "tests").is_dir():
        shutil.copytree(task / "tests", target, ignore=_IGNORE, symlinks=True)
    else:
        target.mkdir()
    config = target / "config.json"
    if config.is_symlink():
        raise ValueError(f"Expected a regular Oracle test config: {task}")
    if config.is_file():
        original = json.loads(config.read_bytes())
        selected = {key: value for key, value in original.items() if key in _TEST_CONFIG_FIELDS}
        config.write_text(json.dumps(selected, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _stage_deveval_assets(source_repo: Path, reference: Path) -> list[str]:
    commands = []
    for relative in sorted(DEVEVAL_PRIVATE - {PurePosixPath("repo_config.json"), PurePosixPath("bin")}):
        source = source_repo / relative
        target = reference / "deveval" / relative
        if source.is_dir() and not source.is_symlink():
            shutil.copytree(source, target, ignore=_IGNORE, symlinks=True)
        elif source.is_file() or source.is_symlink():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target, follow_symlinks=False)
        else:
            continue
        commands.append(f'stage "$reference/deveval/{relative}" {shlex.quote(f"/app/{relative}")}')
    return commands


def _archive_member(member: tarfile.TarInfo) -> tarfile.TarInfo:
    if member.issym() or member.islnk():
        link = PurePosixPath(member.linkname)
        if not link.parts or link.is_absolute() or ".." in link.parts:
            raise ValueError(f"Unsafe Oracle archive link: {member.name} -> {member.linkname}")
    if member.isdir():
        member.mode = 0o755
    elif member.issym():
        member.mode = 0o777
    elif member.isreg() or member.islnk():
        member.mode = 0o755 if member.mode & 0o111 else 0o644
    else:
        raise ValueError(f"Unsupported Oracle archive member: {member.name}")
    member.uid = member.gid = member.mtime = 0
    member.uname = member.gname = "root"
    member.pax_headers = {}
    return member


def _build_payload(task: Path, archive: Path, parser: str, expected: list[str]) -> None:
    with tempfile.TemporaryDirectory(prefix="testprism-oracle-") as temporary:
        reference = Path(temporary)
        _copy_tests(task, reference / "tests")
        install = []
        if (source_repo := task / DEVEVAL_REPO).is_dir():
            install.extend(_stage_deveval_assets(source_repo, reference))
        if task.parent.name == "from-terminal-bench-2" and (task / "tests").is_dir():
            install.append('stage "$reference/tests" /app/tests')
        if (task / "test_data").is_dir():
            shutil.copytree(task / "test_data", reference / "test_data", ignore=_IGNORE, symlinks=True)
            install.append('stage "$reference/test_data" /protected/test_data')
        (reference / "install.sh").write_text("".join(f"{line}\n" for line in install), encoding="utf-8")
        shutil.copyfile(task / "run-tests.sh", reference / "runner.sh")
        (reference / "runner.sh").chmod(0o755)
        (reference / "results.json").write_text(
            json.dumps({"parser": parser, "tests": expected}) + "\n", encoding="utf-8",
        )
        shutil.copyfile(SUPPORT / "result.py", reference / "result.py")
        with tarfile.open(archive, "w", format=tarfile.PAX_FORMAT) as payload:
            payload.add(reference, arcname="reference", filter=_archive_member)
    archive.chmod(0o644)


def write_oracle(task: Path, patch_set_dir: Path, destination: Path, workdir: str) -> None:
    metadata = yaml.safe_load((task / "task.yaml").read_bytes())
    parser = metadata.get("parser_name") or "pytest"
    if parser not in _PARSERS:
        raise ValueError(f"{task}: unsupported Oracle parser {parser!r}")
    expected = _expected_tests(patch_set_dir)

    submission = destination / "agent-tests"
    submission.mkdir(parents=True)
    _build_payload(task, submission / "reference.tar", parser, expected)
    for template, output in (
        (SUPPORT / "run-tests.sh", submission / "run-tests.sh"),
        (TEMPLATE / "solution/solve.sh", destination / "solve.sh"),
    ):
        script = template.read_text(encoding="utf-8").replace("{{WORKDIR}}", shlex.quote(workdir))
        output.write_text(script, encoding="utf-8")
        output.chmod(0o755)
