"""The pinned NMRArena checkout and the code the adapter reuses from it.

NMRArena ships its query and scoring logic only inside two notebooks. The adapter copies the
needed cells and function definitions out of the pinned notebooks verbatim, so the prompt,
response parsing and structure matching are exactly the original's.
"""

import ast
import functools
import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

REPO_URL = "https://github.com/odanchem/NMRArena"
COMMIT = "47e6431b3d486e278d91638651b5770fb624e2d5"
ENV_VAR = "NMRARENA_UPSTREAM_DIR"

DATASET_PATH = "dataset/dataset_selected_clean_105.json"
LLM_TRACK_PATH = "dataset/llm_track.ipynb"
ANALYSIS_PATH = "analysis/data_analysis.ipynb"
# Paths the adapter reads. A checkout whose copies differ from the pinned commit is rejected.
PINNED_PATHS = (DATASET_PATH, LLM_TRACK_PATH, ANALYSIS_PATH, "LICENSE")

# llm_track.ipynb code cells, by index: imports, configuration, chemistry helpers, prompt,
# prompt assembly, response parsing.
LLM_TRACK_CELLS = (2, 5, 7, 9, 10, 12)
# The subset the verifier needs: imports, configuration (NUM_CANDIDATES), helpers, parsing.
PARSING_CELLS = (2, 5, 7, 12)
# The model call (call_openrouter_meta) and the logged sweep step (run_and_log). Both read a
# module-level `client`, which the notebook builds for OpenRouter in a cell not reused here.
MODEL_CALL_CELLS = (16, 18)
# The structure-matching functions of data_analysis.ipynb used for Top-k.
MATCHING_FUNCTIONS = ("canonical", "hit_rank")
MATCHING_HEADER = "from functools import lru_cache\n\nfrom rdkit import Chem, RDLogger\n\nRDLogger.DisableLog(\"rdApp.*\")\n"


@dataclass(frozen=True)
class Upstream:
    root: Path
    llm_track: ModuleType
    parsing_source: str
    matching_source: str
    model_call_source: str

    def caller(self, client, runs_path: Path | None = None) -> ModuleType:
        """The original prompt, model call and logging code bound to an OpenAI-compatible client."""
        caller = module("nmrarena_model_call", self.llm_track_source)
        caller.client = client
        caller.os = os  # imported by the notebook's path-setup cell, which is not reused
        caller.RUNS_PATH = runs_path or Path("/dev/null")
        exec(compile(self.model_call_source, "nmrarena_model_call", "exec"), caller.__dict__)
        # run_and_log's default `path` argument was bound when its cell ran; rebind it.
        caller.run_and_log.__defaults__ = caller.run_and_log.__defaults__[:-1] + (caller.RUNS_PATH,)
        return caller

    @property
    def llm_track_source(self) -> str:
        return _code(_cells(self.root / LLM_TRACK_PATH), LLM_TRACK_CELLS)

    def records(self) -> list[tuple[str, str, dict]]:
        """(class, entry key, record) for every benchmark molecule, in file order."""
        data = json.loads((self.root / DATASET_PATH).read_text(encoding="utf-8"))
        return [
            (cls, key, record)
            for cls, group in data.items()
            for key, record in group.items()
            if isinstance(record, dict) and "smiles" in record
        ]


def default_dir() -> Path:
    override = os.environ.get(ENV_VAR)
    if override:
        return Path(override)
    return Path.home() / ".cache" / "harbor-nmrarena" / COMMIT


def _git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


def checkout(path: Path | None = None) -> Path:
    """Return a checkout of the original repository at the pinned commit, cloning it if absent."""
    root = Path(path) if path else default_dir()
    if not (root / ".git").exists():
        root.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "--quiet", REPO_URL, str(root)], check=True)
        _git(root, "checkout", "--quiet", COMMIT)
    head = _git(root, "rev-parse", "HEAD")
    if head != COMMIT:
        raise RuntimeError(f"{root} is at {head}, expected the pinned commit {COMMIT}")
    changed = _git(root, "status", "--porcelain", "--", *PINNED_PATHS)
    if changed:
        raise RuntimeError(f"{root} differs from the pinned commit:\n{changed}")
    return root


def _cells(notebook_path: Path) -> list[str]:
    notebook = json.loads(notebook_path.read_text(encoding="utf-8"))
    return ["".join(cell["source"]) for cell in notebook["cells"]]


def _code(cells: list[str], indices: tuple[int, ...]) -> str:
    return "\n\n".join(cells[index] for index in indices) + "\n"


def _functions(cells: list[str], names: tuple[str, ...]) -> str:
    """The source of each named top-level function, taken from the first cell that defines it."""
    found: dict[str, str] = {}
    for source in cells:
        try:
            tree = ast.parse(source)
        except SyntaxError:
            continue  # cells with IPython magics
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name in names:
                # Keep the decorators (canonical is wrapped in lru_cache), which get_source_segment leaves out.
                first = min([node.lineno] + [decorator.lineno for decorator in node.decorator_list])
                lines = source.splitlines()[first - 1 : node.end_lineno]
                found.setdefault(node.name, "\n".join(lines))
    missing = [name for name in names if name not in found]
    if missing:
        raise RuntimeError(f"Functions not found in the analysis notebook: {missing}")
    return "\n\n\n".join(found[name] for name in names) + "\n"


def module(name: str, source: str) -> ModuleType:
    namespace = ModuleType(name)
    exec(compile(source, name, "exec"), namespace.__dict__)
    return namespace


@functools.cache
def _load(root: Path) -> Upstream:
    llm_cells = _cells(root / LLM_TRACK_PATH)
    analysis_cells = _cells(root / ANALYSIS_PATH)
    return Upstream(
        root=root,
        llm_track=module("nmrarena_llm_track", _code(llm_cells, LLM_TRACK_CELLS)),
        parsing_source=_code(llm_cells, PARSING_CELLS),
        matching_source=MATCHING_HEADER + "\n\n" + _functions(analysis_cells, MATCHING_FUNCTIONS),
        model_call_source=_code(llm_cells, MODEL_CALL_CELLS),
    )


def load(path: Path | str | None = None) -> Upstream:
    return _load(checkout(Path(path) if path else None).resolve())
