# MathConstruct → Harbor Adapter

## Overview

MathConstruct evaluates mathematical reasoning on constructive proof problems from olympiads and competitions, where models must produce explicit mathematical objects (sequences, matrices, colorings, rational tuples, algebraic expressions, or geometric configurations) that satisfy every problem constraint. Each problem is graded by a deterministic, programmatic mathematical verifier rather than string equality or an LLM judge.

- **Source benchmark**: MathConstruct ([eth-sri/mathconstruct](https://github.com/eth-sri/mathconstruct), pinned commit `17a60e015ad0ccc208880f7e918a5b54feca1083`, MIT License)
- **Paper**: *MathConstruct: Challenging LLM Reasoning with Constructive Proofs* (ICML 2025, [arXiv:2502.10197](https://arxiv.org/abs/2502.10197))
- **Domains**: Number Theory (54 classes), Combinatorics (41 classes), Algebra (22 classes), Geometry (4 classes)
- **Task count**: **455** deterministic instances across all **121** active problem classes (`generate_multiple(4)`: 121 original competition problems + 334 seeded parameter variations), matching upstream `configs/main/cot-parser.yaml` and `configs/main/code-parser.yaml`
- **Additional splits**: `--split original` (121 original instances, 1 per class) and `--split parity` (20 domain-stratified complete problem classes = 77 instances, 16.9% of full set)

## What is MathConstruct?

MathConstruct (ETH Zurich SRI Lab, ICML 2025) tests whether language models and coding agents can construct explicit mathematical witnesses for olympiad-level constructive proofs (sourced from IMO Shortlist, USAMO, Putnam, USAMTS, BMO, JBMO, BxMO, Swiss MO, Dutch MO, Croatian MO, Bulgarian MO, Serbian TST, EMC, IMC, Konhauser, and Tournament of Towns). Unlike short-answer math benchmarks with a single scalar answer, constructive problems generally admit many valid witnesses and are parameterized so models can be evaluated across multiple variations of the same underlying theorem.

- **Repository**: [github.com/eth-sri/mathconstruct](https://github.com/eth-sri/mathconstruct)
- **Upstream evaluation metrics**:
  - `avg_acc`: macro-averaged accuracy across the 121 problem classes (each class averages binary pass/fail across its 1–4 variations)
  - `all_correct`: robust accuracy (fraction of problem classes where **all** variations are solved)
- **Upstream reference scores (`data/all.json`, n=455)**:
  - CoT (`cot-parser-main`): `gpt-5--high` 81.96% `avg_acc` / 67.77% `all_correct`; `o3-mini--high` 60.54% / 41.32%; `DeepSeek-R1` 34.44% / 16.53%; `claude-3-5-sonnet-latest` 4.96% / 0.83%; `gpt-4o` 3.93% / 0.83%
  - Python-augmented (`code-parser-main`): `gemini-2.0-flash-exp` 19.63% / 9.92%; `claude-3-5-sonnet-latest` 17.22% / 8.26%; `gpt-4o` 10.95% / 1.65%

## Adapter Features

- **Pinned, reproducible upstream ingestion**: Automatically downloads and caches the pinned `eth-sri/mathconstruct` commit archive (`17a60e015ad0ccc208880f7e918a5b54feca1083`), or accepts `--source-dir` for offline generation.
- **100% deterministic task catalog**: Enumerates all 121 active problem classes (`include_backups=False`) in sorted order and generates identical `generate_multiple(4)` parameter variations (`v0` = original competition instance, `v1..v3` = seeded variations), producing stable registry-safe task IDs `eth-sri/mathconstruct-<problem-name>-v<idx>`.
- **Zero-leakage container isolation**: The agent container (`environment/Dockerfile`) provides a clean `python:3.12-slim` workspace with `numpy`, `scipy`, `sympy`, and `pandas` (matching upstream `docker/Dockerfile`) and contains zero `math_construct` source files, solutions, or checkers.
- **Tamper-resistant upstream verification**: At verification time only, Harbor mounts `/tests` containing `verify.py`, `problem_spec.json`, and a minimal `verifier_pkg/math_construct/` subset (shared parser/base modules plus only that single task's problem module). `tests/test.sh` runs `/usr/local/bin/python3 -I /tests/verify.py` (isolated mode, immune to `/workspace` import shadowing), enforces regular-file and 10 MiB bounds on `/workspace/answer.txt`, invokes upstream `Problem.parse_and_check(...)` verbatim, writes `1` or `0` to `/logs/verifier/reward.txt`, and logs diagnostics to `/logs/verifier/details.json`.
- **Verified ground-truth oracles**: Formats every upstream `get_solution()` into exact LaTeX `\boxed{...}` form (`solution/solve.sh`) and verifies 100% round-trip acceptance through `parse_and_check` during generation (455/455).
- **Upstream metric aggregation**: Includes `uv run mathconstruct --score-job <job_dir>` to report Harbor micro-accuracy alongside upstream macro `avg_acc` and robust `all_correct`.

## Generated Task Structure

```
datasets/mathconstruct/
├── bmo-shortlist-2008-n1-v0/
│   ├── task.toml
│   ├── instruction.md
│   ├── environment/
│   │   └── Dockerfile
│   ├── solution/
│   │   └── solve.sh
│   └── tests/
│       ├── test.sh
│       ├── verify.py
│       ├── problem_spec.json
│       └── verifier_pkg/
│           └── math_construct/
│               ├── __init__.py
│               ├── parsing.py
│               ├── templates.py
│               ├── utils.py
│               └── problems/
│                   ├── __init__.py
│                   ├── problem.py
│                   ├── templates.py
│                   └── bmo_shortlist/
│                       ├── __init__.py
│                       └── problem_2008_n1.py
└── ... (455 task directories total)
```

Adapter code layout:

```
adapters/src/mathconstruct/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_mathconstruct.yaml
├── uv.lock
├── src/
│   └── mathconstruct/
│       ├── __init__.py
│       ├── adapter.py
│       ├── main.py
│       └── task-template/
│           ├── task.toml
│           ├── instruction.md
│           ├── environment/
│           │   └── Dockerfile
│           ├── solution/
│           │   └── solve.sh
│           └── tests/
│               ├── test.sh
│               └── verify.py
└── tests/
    └── test_adapter.py
```

## Run Evaluation / Harness

### Running with Harbor on Locally Generated Tasks

```bash
# 1. Generate the full 455-task dataset from the adapters repository root
(cd src/mathconstruct && uv run mathconstruct --output-dir ../../datasets/mathconstruct)

# 2. Run oracle verification via the bundled job config
harbor run -c src/mathconstruct/run_mathconstruct.yaml

# 3. Run no-op baseline verification (expected reward = 0.0)
harbor run -p datasets/mathconstruct -a nop

# 4. Run an agent on the dataset (or parity subset)
harbor run -p datasets/mathconstruct -a codex -m "openai/o3-mini"
```

### Computing Upstream Macro & Robust Metrics

```bash
(cd src/mathconstruct && uv run mathconstruct --score-job ../../jobs/<job_dir>)
```

### Running Individual Trials

```bash
harbor trial start -p datasets/mathconstruct/bmo-shortlist-2008-n1-v0 -a oracle
harbor trial start -p datasets/mathconstruct/bmo-shortlist-2008-n1-v0 -a nop
```

## Usage: Create Task Directories

```bash
# From src/mathconstruct/

# Generate all 455 tasks (full split, downloads pinned upstream archive automatically)
uv run mathconstruct --output-dir ../../datasets/mathconstruct

# Generate only the 121 original competition problems (v0 of each class)
uv run mathconstruct --split original --output-dir ../../datasets/mathconstruct-original

# Generate the 77-task domain-stratified parity subset (20 complete problem classes)
uv run mathconstruct --split parity --output-dir ../../datasets/mathconstruct-parity

# Generate specific tasks or problem classes
uv run mathconstruct --task-ids bmo-shortlist-2008-n1-v0 putnam-2023-b2 --output-dir ../../datasets/mathconstruct-sample

# Generate the first N tasks using a local upstream checkout
uv run mathconstruct --source-dir /path/to/mathconstruct --limit 10 --overwrite --output-dir ../../datasets/mathconstruct-dev
```

### Command-Line Options

| Option | Default | Description |
|--------|---------|-------------|
| `--output-dir DIR` | `datasets/mathconstruct` | Directory where generated Harbor tasks are written |
| `--split {full,original,parity}` | `full` | Split selection (`full` = 455, `original` = 121, `parity` = 77) |
| `--variations N` | `4` | Max variations per class via upstream `generate_multiple(N)` |
| `--limit N` | — | Cap total generated tasks after filtering |
| `--task-ids ID [ID ...]` | all | Filter by task ID (e.g. `putnam-2023-b2-v0`) or class name (`putnam-2023-b2`) |
| `--overwrite` | `False` | Overwrite existing task directories in `--output-dir` |
| `--source-dir PATH` | — | Use an existing local `eth-sri/mathconstruct` checkout |
| `--upstream-rev SHA` | `17a60e01...` | Pinned upstream commit SHA |
| `--no-verify-oracles` | `False` | Skip in-process oracle round-trip checks during generation |
| `--score-job DIR` | — | Compute micro-accuracy, macro `avg_acc`, and `all_correct` for a Harbor job |

## Comparison with Original Benchmark (Parity)

Parity experiments are **pending maintainer coordination and API key assignment** (WIP). Proposed setup and tracking metadata are recorded in [`parity_experiment.json`](parity_experiment.json).

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
| ----- | ----- | ------ | -------------- | ------------ | -------------------- | ------------------ |
| pending-team-coordination | TBD | avg_acc | 0 (planned: 3) | 77 / 455 (20 stratified classes) | TBD | TBD |
| pending-team-coordination | TBD | all_correct | 0 (planned: 3) | 77 / 455 (20 stratified classes) | TBD | TBD |

Proposed parity reproduction commands (to be executed symmetrically once model and agent are approved by maintainers):

```bash
# 1. Generate the 77-task domain-stratified parity split (20 complete problem classes)
(cd src/mathconstruct && uv run mathconstruct --split parity --output-dir ../../datasets/mathconstruct-parity)

# 2. Harbor side (3 independent runs with the approved agent and model)
harbor run -p datasets/mathconstruct-parity -a <approved-agent> -m "<approved-model>" -k 3

# 3. Original upstream side (eth-sri/mathconstruct @ 17a60e015ad0ccc208880f7e918a5b54feca1083)
#    Run src/scripts/run.py restricted to the exact same 20 problem class regexes (n_variations: 4)
#    and evaluate with src/scripts/analyze.py.
```

## Notes & Caveats

- **Upstream problem audit**: This adapter pins `eth-sri/mathconstruct` at commit `17a60e015ad0ccc208880f7e918a5b54feca1083` (`2026-11-25`), which incorporates the authors' September 2025 audit (removing 5 flawed problems and correcting 5 verifiers) and November 2026 verifier fixes, yielding 121 active problem classes and 455 deterministic instances.
- **Micro vs. macro aggregation**: Harbor's default summary computes micro-averaged reward across all 455 tasks (`sum(rewards) / 455`). Upstream `src/scripts/analyze.py` computes macro-averaged `avg_acc` across the 121 problem classes (equal weight per class, regardless of whether a class has 1, 2, 3, or 4 variations) as well as `all_correct` (fraction of classes where every variation passes). Use `uv run mathconstruct --score-job <job_dir>` to compute all three metrics directly from a Harbor job directory.
- **Interaction & file submission contract**: Upstream `CoTSolver` / `CodeSolver` parses `\boxed{...}` from assistant chat messages and optionally grants up to 2 parser-feedback retries on syntax errors. In Harbor, agents solve interactively inside the container (with Python + NumPy/SciPy/SymPy/Pandas available in `/workspace`) and submit their final `\boxed{...}` construction in `/workspace/answer.txt`; the verifier extracts the last `\boxed{...}` expression using upstream `Problem.parse_and_check` verbatim with no post-submission feedback loop.
- **Parser input format detail**: Upstream `Problem.parse_and_check` expects a chat-message list `[{"role": "assistant", "content": ...}]` (for its `warn_small_length` helper). `tests/verify.py` wraps `/workspace/answer.txt` in this exact single-message list so upstream parsing and checking execute unmodified.
- **Verifier hardening**: `tests/verify.py` runs under `python3 -I` (isolated mode) to prevent agent-created `.py` files in `/workspace` from shadowing standard, scientific, or verifier modules, and fails closed (reward `0`) on missing, empty, symlinked, or >10 MiB `/workspace/answer.txt` files.
- **Oracle formatting**: Every upstream `get_solution()` object (integers, fractions, floats, strings, matrices, and ragged nested lists such as `konhauser-2016-1`) is formatted into canonical LaTeX `\boxed{...}` and verified 455/455 through upstream `parse_and_check`.

## Installation / Prerequisites

- Docker installed and running (CPU-only; no GPU required).
- `uv` installed and Python 3.12+ available.
- Harbor CLI installed (`uv tool install harbor` or `uvx --from harbor==0.23.0 harbor ...`).
- Adapter environment synced from `src/mathconstruct/`:
  ```bash
  (cd src/mathconstruct && uv sync)
  ```
- Internet access on first task generation (to fetch the pinned `eth-sri/mathconstruct` GitHub archive) and first Docker image build (identical Dockerfile layer cached across all 455 tasks).

## Troubleshooting

- **Slow or failing GitHub download during task generation**: Clone or download `eth-sri/mathconstruct` at commit `17a60e015ad0ccc208880f7e918a5b54feca1083` manually and pass `--source-dir /path/to/mathconstruct`.
- **`antlr4-python3-runtime` parse errors in SymPy**: Upstream `utils.latex2sympy_fixed` relies on `sympy.parsing.latex.parse_latex`, which specifically requires `antlr4-python3-runtime==4.11`. Both `pyproject.toml` and `environment/Dockerfile` pin this exact version.
- **Verifier timeout on large constructions**: The slowest upstream verifier check across all 455 oracle solutions takes ~6.2s; `[verifier] timeout_sec = 180.0` provides generous headroom, and Harbor's `--timeout-multiplier` flag can extend timeouts further on heavily loaded hosts.

## Citation

```bibtex
@inproceedings{balunovic2025mathconstruct,
  title={MathConstruct: Challenging LLM Reasoning with Constructive Proofs},
  author={Balunovi{\'c}, Mislav and Dekoninck, Jasper and Jovanovi{\'c}, Nikola and Petrov, Ivo and Vechev, Martin},
  booktitle={International Conference on Machine Learning (ICML)},
  year={2025},
  url={https://arxiv.org/abs/2502.10197}
}
```

## Authors & Contributions

- **Adapter author**: Junhao Chen (`yisuanwang@gmail.com`), SIGS, Tsinghua University
- **Original benchmark authors**: Mislav Balunović, Jasper Dekoninck, Nikola Jovanović, Ivo Petrov, and Martin Vechev (SRI Lab, ETH Zurich)
- **Contributions**: Issues and pull requests are welcome in the `harbor-index/adapters` repository.
