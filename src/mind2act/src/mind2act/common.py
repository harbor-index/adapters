"""Hash and path checks shared by preparation and generation."""

import hashlib
import json
import os
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, data):
    Path(path).write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def contained(root, relative):
    """Resolve a portable manifest path without accepting traversal or external symlinks."""
    if (
        not isinstance(relative, str)
        or not relative
        or "\\" in relative
        or ":" in relative
    ):
        raise ValueError(f"invalid relative path: {relative!r}")
    p = PurePosixPath(relative)
    if p.is_absolute() or ".." in p.parts:
        raise ValueError(f"path escapes input package: {relative!r}")
    root = Path(root).resolve()
    target = root.joinpath(*p.parts).resolve()
    if not target.is_relative_to(root):
        raise ValueError(f"symlink escapes input package: {relative!r}")
    return target


def verify_file(path, expected):
    if not isinstance(expected, str) or len(expected) != 64 or sha256(path) != expected:
        raise ValueError(f"SHA256 mismatch: {Path(path).name}")


def pins():
    return read_json(HERE / "sources.lock.json")


def evaluator_inventory():
    return read_json(HERE / "evaluator-files.json")


def public_mount_modes(stage, *, scripts=False):
    """Allow simulator UID 1234 to read the new public export across a bind mount."""
    if os.name != "posix":
        return
    # mkdtemp creates mode 0700. Normalize only newly staged public inputs,
    # including files created under a restrictive umask. Never touch the parent.
    for folder, dirs, files in os.walk(stage, topdown=False):
        root = Path(folder)
        for name in dirs + files:
            if (root / name).is_symlink():
                raise ValueError("unexpected symlink in staged public inputs")
        for name in files:
            (root / name).chmod(0o755 if scripts and name.endswith(".sh") else 0o644)
        root.chmod(0o755)
