"""Repair test discovery and synchronization in the c47e13a ChFS fixture."""

from pathlib import Path


def _replace(path: Path, before: str, after: str, expected: int = 1) -> None:
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"Missing regular ChFS fixture: {path}")
    source = path.read_text(encoding="utf-8")
    if source.count(before) != expected:
        raise ValueError(f"Unexpected ChFS fixture {path}: expected {expected} occurrence(s) of {before!r}")
    path.write_text(source.replace(before, after), encoding="utf-8")


def fix_discovery(test_dir: Path) -> None:
    # The upstream wrapper selects executable names, while GoogleTest registers
    # suite.case names. Prefix each name and remove the Raft-only discovery filter.
    _replace(test_dir / "CMakeLists.txt", "TEST_FILTER RaftTest*", 'TEST_PREFIX "${chfs_test_name}."')
    # These test threads spin on a flag written by another thread. In Release
    # mode Clang can turn a load of an ordinary bool into an endless loop.
    for name, flag, count in [
        ("distributed_client_test.cc", "start", 2),
        ("metadata_server_test.cc", "is_started", 4),
    ]:
        path = test_dir / "distributed" / name
        _replace(path, f"bool {flag} = false;", f"std::atomic<bool> {flag}{{false}};", count)
        path.write_text("#include <atomic>\n" + path.read_text(encoding="utf-8"), encoding="utf-8")


def fix_runner(path: Path) -> None:
    # The suites share temporary files and loopback ports. Keep the build
    # parallel, but execute one case at a time and reject an empty selection.
    _replace(path, '"--output-on-failure",\n            "-j8",',
             '"--output-on-failure",\n            "--no-tests=error",\n'
             '            "--stop-on-failure",\n            "-j1",')
