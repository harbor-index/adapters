"""Build and validate solver-only source snapshots of exact GitHub commits."""

import hashlib
import json
import os
import re
import subprocess
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

# These links target a developer's home or a frontend outside the public tree.
_EXCLUDE = {
    "09c3b798b91b45338bbc0a8534391a782b9c718e": ["camouflage-tui"],
    "90fa5b38a032f53545e20feadbc06ca28f25dc22": [
        "weave/trace_server/model_providers/modelsBegin.json",
        "weave/trace_server/model_providers/modelsFinal.json",
    ],
}


def _git(path: Path, *args: str) -> str:
    env = dict(
        PATH=os.environ["PATH"],
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_TERMINAL_PROMPT="0",
        GIT_NO_LAZY_FETCH="1",
        LC_ALL="C",
    )
    return subprocess.check_output(["git", "-C", str(path), *args], env=env, timeout=1200, text=True).strip()


def _digest(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _check_archive(path: Path, commit: str) -> None:
    """Allow regular files, directories and in-tree links only."""
    links = {}
    with tarfile.open(path, "r:gz") as tar:
        if tar.pax_headers.get("comment") != commit:
            raise ValueError("Archive commit mismatch")
        names = set()
        for member in tar:
            name = PurePosixPath(member.name)
            if (
                not name.parts
                or name.is_absolute()
                or ".." in name.parts
                or "\\" in member.name
                or ".git" in name.as_posix().lower().split("/")
                or name in names
            ):
                raise ValueError(f"Unsafe archive path: {member.name!r}")
            names.add(name)
            if member.issym():
                links[name] = member.linkname
            elif not (member.isfile() or member.isdir()):
                raise ValueError(f"Unexpected entry: {name}")
    if not names or any(PurePosixPath(n) in names for n in _EXCLUDE.get(commit, [])):
        raise ValueError("Empty archive or excluded file present")
    if any(parent in links for name in names for parent in name.parents):
        raise ValueError("Archive writes through a symlink")
    for name, target in links.items():
        if not target or target.startswith("/") or "\\" in target:
            raise ValueError(f"Unsafe symlink: {name}")
        # Resolve links before processing later '..' components, as a filesystem would.
        current = name.parent
        pending = list(reversed(PurePosixPath(target).parts))
        hops = 0
        while pending:
            part = pending.pop()
            if (part == ".." and not current.parts) or part.lower() == ".git":
                raise ValueError(f"Escaping symlink: {name}")
            current = current.parent if part == ".." else current / part
            if current in links:
                hops += 1
                if hops > 40:
                    raise ValueError(f"Symlink loop or excessive depth: {name}")
                pending.extend(reversed(PurePosixPath(links[current]).parts))
                current = current.parent


def _archive(source: Path, repo: str, commit: str, output: Path) -> Path:
    if _git(source, "rev-parse", "--verify", commit + "^{commit}") != commit:
        raise ValueError("Wrong base commit")
    tree = _git(source, "rev-parse", commit + "^{tree}")
    excluded = _EXCLUDE.get(commit, [])
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        archive = Path(tmp) / output.name
        _git(
            source,
            "archive",
            "--format=tar.gz",
            f"--output={archive.resolve()}",
            commit,
            "--",
            *[f":(exclude,top,literal){name}" for name in excluded],
        )
        _check_archive(archive, commit)
        info = dict(repo=repo, commit=commit, tree=tree, sha256=_digest(archive), excluded=excluded)
        manifest = archive.with_suffix(".json")
        manifest.write_text(json.dumps(info, sort_keys=True) + "\n", encoding="utf-8")
        archive.replace(output)
        manifest.replace(output.with_suffix(".json"))
    return output


def prepare_base(repo: str, commit: str, cache: Path, tag: str) -> Path:
    """Return cache/bases/<tag>.tar.gz, fetching only public exact revisions on misses."""
    if (
        not re.fullmatch(r"[a-z0-9]+", tag)
        or not re.fullmatch(r"[a-f0-9]{40}", commit)
        or not re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_-][A-Za-z0-9_.-]*", repo)
    ):
        raise ValueError("Invalid source coordinates")
    output = cache / "bases" / f"{tag}.tar.gz"
    output.parent.mkdir(parents=True, exist_ok=True)
    manifest = output.with_suffix(".json")
    if output.is_file() and manifest.is_file():
        info = json.loads(manifest.read_text(encoding="utf-8"))
        if (
            info.get("repo") != repo
            or info.get("commit") != commit
            or info.get("excluded", []) != _EXCLUDE.get(commit, [])
            or info.get("sha256") != _digest(output)
        ):
            raise ValueError(f"Stale or damaged source cache: {tag}")
        _check_archive(output, commit)
        return output
    source = cache / "git" / tag
    source.mkdir(parents=True, exist_ok=True)
    _git(source, "init", "--bare", "--quiet")
    _git(source, "fetch", "--quiet", "--no-tags", "--depth=1", f"https://github.com/{repo}.git", commit)
    return _archive(source, repo, commit, output)
