"""Assemble the exact pinned test selectors and the verifier's minimal native helpers."""

import ast
import json
import os
import re
import tarfile
import tempfile
from collections import defaultdict
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

from .node import reconstruct, workspace_splits

LANG = {"python": "py", "go": "go", "typescript": "ts", "javascript": "js", "rust": "rs"}


def rust_command(tag: str, command: str) -> str:
    # Every released debugger test is compiled out unless both features are active.
    if tag == "rhai1142w":
        selector = "cargo nextest run --test "
        if selector not in command:
            raise ValueError(f"Unknown Rust test selector for {tag}")
        command = command.replace(selector, "cargo nextest run --features grain,debugging --test ")
    return "export NEXTEST_DOUBLE_SPAWN=0; " + command


def _extract(path: Path, *names: str) -> str:
    """Select definitions from digest-verified modules without importing the native daemon."""
    text = path.read_text()
    selected = {}
    for item in ast.parse(text).body:
        if isinstance(item, ast.FunctionDef):
            name = item.name
        elif isinstance(item, ast.Assign) and isinstance(item.targets[0], ast.Name):
            name = item.targets[0].id
        else:
            continue
        if name in names:
            selected[name] = ast.get_source_segment(text, item)
    return "\n\n".join(selected[name] for name in names) + "\n"


def _aliases(archive: Path, workdir: str) -> tuple[dict, str | None]:
    """Resolve workspace package sources without checking out the repo on the host."""
    aliases = {}
    with tarfile.open(archive) as tar:
        names = set(tar.getnames())
        for path in sorted(names):
            if not path.endswith("/package.json") or path.count("/") > 2 or "node_modules" in path:
                continue
            if not tar.getmember(path).isfile():
                continue
            try:
                package = json.load(tar.extractfile(path))
            except (ValueError, UnicodeError):
                continue
            name = package.get("name")
            entry = os.path.normpath(package.get("module") or package.get("main") or "")
            if not name or not re.match(r"(dist|build|lib)/", entry):
                continue
            folder = os.path.dirname(path)
            built = f"{folder}/{entry}"
            for suffix in ("ts", "tsx", "js", "mjs"):
                src = f"{folder}/src/index.{suffix}"
                if src in names and built not in names:
                    aliases[name] = ("/src/" + src, "/src/" + built)
                    break
    config = next(
        (
            f"{stem}.config.{ext}"
            for stem in ("vitest", "vite")
            for ext in ("ts", "mts", "js", "mjs")
            if os.path.join(workdir, f"{stem}.config.{ext}") in names
        ),
        None,
    )
    return aliases, config


class Evaluator:
    """Only call with the tree verified by release.upstream()."""

    def __init__(self, source: Path):
        pg = source / "bin/pgcommon.py"
        solve = source / "solve/solve.py"
        self.native = (
            "# Extracted from SWE-Need, see LICENSE in this directory.\n"
            "import os, re\nfrom types import SimpleNamespace\nimport adapters as A\n"
            + _extract(pg, "_is_bench", "_rust_multi")
            + "C = SimpleNamespace(_is_bench=_is_bench)\n"
            + _extract(solve, "split_patch", "patch_paths", "_TESTLIKE", "filter_patch")
        )
        # Remove benchmark identifiers from the preamble, preserving the issue verbatim.
        assignment = _extract(source / "solve/solve_inputs.py", "PREAMBLE")
        self.preamble = (
            ast.literal_eval(ast.parse(assignment).body[0].value)
            .removeprefix("You are solving one frozen benchmark issue. ")
            .replace(
                "hidden tests, gold patches, verifier files, other benchmark cases, ",
                "private evaluation files, ",
            )
        )
        adapters = {}
        exec((source / "env/adapters.py").read_bytes(), adapters)
        # Use upstream defaults even if the generator's shell sets PG_GO_TEST_TIMEOUT.
        helpers = dict(
            os=SimpleNamespace(path=os.path, environ={}),
            re=re,
            json=json,
            A=SimpleNamespace(**adapters),
            ws_aliases=lambda task: task.aliases,
        )
        exec(
            _extract(
                pg,
                "_is_bench",
                "bench_files",
                "shell_q",
                "_test_cmd",
                "VITE_BASES",
                "tsconfig_excludes",
                "pg_extra",
            ),
            helpers,
        )
        self.pg = SimpleNamespace(**helpers)

    def spec(self, row: dict, pin: dict, archive: Path, overlay: dict) -> dict:
        tag = row["instance_id"]
        profile = pin["profile"]
        wd = profile["workdir"]
        rel = str(PurePosixPath(wd).relative_to("/src"))
        lang = LANG[row["language"]]
        task = SimpleNamespace(
            profile=profile, env=row, lang=lang, aliases={}, workdir_rel="" if rel == "." else rel
        )
        # Upstream discovers hidden files with git ls-files -mo. Unmodified tracked
        # files in the published overlay must remain editable by the candidate.
        if "src/eval/chaining.rs" in overlay:
            with tarfile.open(archive) as base:
                name = "src/eval/chaining.rs"
                if base.extractfile(name).read() == overlay[name].encode():
                    del overlay[name]
        files = sorted(overlay)
        # Preserve the filter for this developer-only artifact, never ship its content.
        if tag == "arktype816w":
            overlay.pop("dev/gold.patch")
        helpers = []
        bench = self.pg.bench_files(task, files)
        if not bench or not row["expected_tests"]:
            raise ValueError(f"Empty test suite for {tag}")
        if "vitest" in profile.get("test", "") and "--config" not in profile["test"]:
            task.aliases, config = _aliases(archive, task.workdir_rel)
            if task.aliases:
                # pg_extra needs only the presence of a Vite base config, not its contents.
                with tempfile.TemporaryDirectory() as tmp:
                    task.repo = tmp
                    task.base_read = lambda _: None
                    if config:
                        base = Path(tmp, task.workdir_rel, config)
                        base.parent.mkdir(parents=True, exist_ok=True)
                        base.touch()
                    extras = self.pg.pg_extra(task)
                alias = os.path.join(task.workdir_rel, "vitest.pgalias.config.ts")
                # The released overlay takes precedence over helper defaults.
                if alias not in overlay:
                    helpers.append(alias)
                    overlay[alias] = extras[alias]

        def selection(paths):
            command, parser = self.pg._test_cmd(task, paths)
            if "exit 98" in command or tag == "peggy167w":
                return reconstruct(tag, paths)
            if lang == "rs":
                command = rust_command(tag, command)
            if lang == "go":
                command = "GODEBUG=asyncpreemptoff=1 GOMAXPROCS=2 " + command
            return wd, command, parser

        workdir, command, parser = selection(files)
        split = workspace_splits(tag, profile, bench, overlay)
        if split is None:
            groups = defaultdict(list)
            for file in bench:
                groups[os.path.dirname(file) if lang == "go" else file].append(file)
            split = [selection(groups[key])[1] for key in sorted(groups)] if len(groups) > 1 else []
        return dict(
            tag=tag,
            runner_uid=65534,
            lang=lang,
            language=row["language"],
            workdir=workdir,
            parser=parser,
            command=command,
            files=sorted(overlay),
            protected=files,
            helpers=helpers,
            expected_tests=row["expected_tests"],
            split_commands=split,
        )
