"""Convert the pinned MLP-Bench proving split from a local checkout or GitHub."""

import hashlib
import json
import re
import shutil
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.request import urlopen
from uuid import uuid4

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "task-template"
PINS = json.loads((HERE / "pins.json").read_text())
DATA = "Benchmarks/forward-construction.jsonl"
REV = "832180591d58de502f7975d76132b04889511e0a"


def slug(key):
    return "mlp-" + re.sub("[^a-z0-9]+", "-", key.lower()).strip("-")


def target_order(ids):
    return hashlib.sha256(json.dumps(ids).encode()).hexdigest()


@contextmanager
def release_modules(clean):
    """Avoid reusing a different checkout cached by a long-lived caller."""

    def owned(name):
        return name.split(".", 1)[0] == "mlpbench"

    if any(owned(name) for name in sys.modules):
        raise RuntimeError("Use a fresh interpreter without mlpbench already imported")
    sys.path.insert(0, str(clean / "src"))
    try:
        yield
    finally:
        sys.path.pop(0)
        for name in list(sys.modules):
            if owned(name):
                del sys.modules[name]


def release_file(source, name):
    if source is not None:
        return (source / name).read_bytes()
    url = f"https://raw.githubusercontent.com/HowardLiu0830/MLP-Bench/{REV}/{name}"
    with urlopen(url, timeout=60) as response:
        return response.read(8 * 1024 * 1024)


def load_release(source, clean):
    # Import only validated files. Never import code from the arbitrary checkout.
    for name, digest in PINS.items():
        content = release_file(source, name)
        if hashlib.sha256(content).hexdigest() != digest:
            raise ValueError(f"Unexpected release file: {name}")
        dest = clean / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(content)
    with release_modules(clean):
        from mlpbench.benchmarks import forward_construction as bench
        from mlpbench.prove import prompts, rows
    split = bench.load(clean / DATA)
    if len({slug(r.id) for r in split}) != 80 or sum(r.n_targets for r in split) != 120:
        raise ValueError("Unexpected task inventory")
    return split, bench.gold(clean / DATA), rows, prompts


def render(path, **values):
    text = path.read_text()
    text = re.sub(r"@@([a-z]+)@@", lambda m: values[m[1]], text)
    path.write_text(text)


def generate(dest, row, answer, release, rows, prompts):
    shutil.copytree(TEMPLATE, dest)
    env, tests = dest / "environment", dest / "tests"
    for context in (env, tests):
        shutil.copytree(release / "lean", context / "project")
    # A dedicated verifier cannot silently reuse the initial skeleton if transfer fails.
    shutil.copyfile(env / "fetch_deps.py", tests / "fetch_deps.py")
    shared, agent = (env / "Dockerfile").read_text().split("# Agent workspace")
    (tests / "Dockerfile").write_text(shared + "COPY . /tests/\nWORKDIR /work\n")
    (env / "Dockerfile").write_text(shared + agent.lstrip())
    task = rows.build_problem(
        row, workspace=env / "input", lean_project=Path("/opt/project")
    )
    workfile = "/work/" + task.workfile.name
    system = prompts.agent_system(
        multi_target=task.multi_target,
        lean_project="/opt/project",
        workfile=workfile,
        lean_command=f"cd /opt/project && lake env lean {workfile}",
    )
    user = prompts.agent_user(
        workfile=workfile,
        lean_project="/opt/project",
        targets=task.target_list(),
        nl_block=task.nl_block(),
    )
    render(dest / "instruction.md", system=system, user=user)
    config = dest / "task.toml"
    render(
        config, file=task.workfile.name, id=row.id, slug=slug(row.id), level=row.source
    )
    config.write_text(config.read_text().replace("1 # rendered", str(row.n_targets)))
    render(dest / "solution/solve.sh", file=task.workfile.name)
    render(tests / "test.sh", file=task.workfile.name)
    (dest / "solution/proof.lean").write_text(answer)
    # Trusted inputs contain the unfilled source and scoring metadata only.
    spec = {
        "id": row.id,
        "source": row.source,
        "lean": row.lean,
        "targets": [
            {"label": t.label, "decls": t.decls, "statement": t.statement}
            for t in row.targets
        ],
    }
    (tests / "row.jsonl").write_text(json.dumps(spec) + "\n")
    shutil.copytree(
        release / "src/mlpbench",
        tests / "mlpbench",
        ignore=shutil.ignore_patterns("__pycache__", "prompts.py", "rows.py"),
    )
    shutil.copyfile(release / "LICENSE", tests / "LICENSE")


@dataclass
class MLPBenchLeanAdapter:
    """Generate the requested workspaces from the pinned MLP-Bench release."""

    source: Path | None
    output_dir: Path
    task_ids: list[str] | None = None
    limit: int | None = None
    overwrite: bool = False

    def run(self):
        return convert(
            self.source, self.output_dir, self.task_ids, self.limit, self.overwrite
        )


def convert(source, output, ids=None, limit=None, overwrite=False):
    if limit is not None and limit < 1:
        raise ValueError("--limit must be positive")
    if output.is_symlink():
        raise ValueError("Refusing a linked output directory")
    if source is not None and (
        source.resolve().is_relative_to(output.resolve())
        or output.resolve().is_relative_to(source.resolve())
    ):
        raise ValueError("Use separate source and output trees")
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output, prefix=".mlp-") as temp:
        stage = Path(temp)
        clean = stage / "release"
        split, gold, rows, prompts = load_release(source, clean)
        lookup = {key: r for r in split for key in (slug(r.id), r.id)}
        if ids is not None:
            missing = set(ids) - lookup.keys()
            if missing:
                raise ValueError(f"Unknown task IDs: {sorted(missing)}")
            split = [lookup[k] for k in ids]
            if len({r.id for r in split}) != len(split):
                raise ValueError("Repeated task ID")
        selected = split[:limit]
        names = {slug(r.id) for r in selected}
        if not names:
            raise ValueError("Select at least one task")
        for child in output.iterdir():
            if child.is_symlink() or (
                child.is_dir() and child.name not in names | {stage.name}
            ):
                raise ValueError(f"Use a clean output directory, found {child.name}")
        for r in selected:
            dest = output / slug(r.id)
            if dest.is_symlink() or (dest.exists() and not dest.is_dir()):
                raise ValueError(f"Unsafe destination: {dest}")
            if dest.exists() and overwrite:
                config = dest / "task.toml"
                if (
                    config.is_symlink()
                    or not config.is_file()
                    or f'name = "mlp-bench-lean/{dest.name}"' not in config.read_text()
                ):
                    raise ValueError(f"Unrecognized task directory: {dest}")
            if dest.exists() and not overwrite:
                raise FileExistsError(
                    f"{dest} exists; use --overwrite to preserve a backup and replace"
                )
            generate(stage / dest.name, r, gold[r.id]["solution"], clean, rows, prompts)
        backup = output.parent / f".{output.name}-previous-{uuid4().hex}"
        notices = {
            "metric.py": HERE / "metric.py",
            "BENCHMARK-LICENSE": clean / "Benchmarks/LICENSE",
            "ATTRIBUTION.json": clean / "ATTRIBUTION.json",
        }
        for name, source_file in notices.items():
            existing = output / name
            if existing.is_symlink() or (
                existing.exists()
                and (
                    not existing.is_file()
                    or existing.read_bytes() != source_file.read_bytes()
                )
            ):
                raise ValueError(f"Conflicting dataset file: {name}")
        for name, source_file in notices.items():
            if not (output / name).exists():
                shutil.copyfile(source_file, output / name)
        for r in selected:
            dest = output / slug(r.id)
            if dest.exists():
                backup.mkdir(exist_ok=True)
                dest.rename(backup / dest.name)
            (stage / dest.name).rename(dest)
        if backup.exists():
            print(f"Previous tasks retained in {backup}", file=sys.stderr)
        return [
            {
                "id": r.id,
                "task": slug(r.id),
                "source": r.source,
                "targets": r.n_targets,
                "decls": len(r.target_names),
                "target_order": target_order([t.target_id for t in r.targets]),
                "revision": REV,
            }
            for r in selected
        ]
