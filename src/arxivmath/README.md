# arXivMath Harbor Adapter

## Overview

This adapter converts the **arXivMath** benchmark (`bp-002159`, from [MathArena](https://github.com/eth-sri/matharena), [`arXiv:2605.00674`](https://arxiv.org/abs/2605.00674)) into Harbor tasks. All **103** research-level mathematics problems from the pinned Hugging Face release [`MathArena/arxivmath`](https://huggingface.co/datasets/MathArena/arxivmath) (`f0a9cf83259855c31b37168eca646ec6f0e2598c`) are converted into self-contained Harbor task directories graded offline by the unmodified symbolic verifier from [`eth-sri/matharena`](https://github.com/eth-sri/matharena) (`d98156fa67822629b7554faabeeea5682f4ad0ca`).

- **Upstream paper**: *Beyond Benchmarks: MathArena as an Evaluation Platform for Mathematics with LLMs* ([`arXiv:2605.00674`](https://arxiv.org/abs/2605.00674))
- **Upstream code**: [`eth-sri/matharena`](https://github.com/eth-sri/matharena) (MIT License)
- **Upstream dataset**: [`MathArena/arxivmath`](https://huggingface.co/datasets/MathArena/arxivmath) (CC-BY-SA-4.0, 103 tasks across 4 monthly cohorts: `december` 17, `january` 23, `february` 32, `march` 31)
- **Dataset size**: 103 full tasks (`--split full`, default); optional 40-task stratified subset (`--split parity`, 10 tasks per monthly cohort, IDs in `scope-task-ids.txt`)

## What is arXivMath?

**arXivMath** is a research-level final-answer mathematics benchmark created as part of the ETH SRI **MathArena** evaluation platform. Problems are extracted from recent arXiv mathematics preprints across four monthly cohorts (`arxiv/december`, `arxiv/january`, `arxiv/february`, `arxiv/march`), curated so that each problem asks for an exact symbolic or numeric final answer expressible in LaTeX inside `\boxed{}`. Submissions are evaluated deterministically via `matharena.parser` (`extract_answer`, `parse_answer`, `check_answers`), which performs SymPy/ANTLR LaTeX parsing and symbolic equivalence checking without an LLM judge.

## Adapter Features

- **Pinned, SHA-256-verified upstream assets**: Both the Hugging Face parquet file (`MathArena/arxivmath@f0a9cf83`) and the exact upstream prompt/parser files (`eth-sri/matharena@d98156fa`) are hash-verified before generation. Supports fully offline regeneration via `--upstream-dir` and `--dataset-file`.
- **Unmodified upstream symbolic verifier in a separate offline container**: `[verifier]` runs with `environment_mode = "separate"` and `[verifier.environment] network_mode = "no-network"` using the exact pinned `matharena/parser.py`, `matharena/parse_manual.py`, and PyPI stack (`sympy==1.14.0`, `antlr4-python3-runtime==4.11`, `regex==2024.11.6`, `loguru==0.7.3`).
- **Anti-leakage and answer-lookup isolation**:
  - Top-level `artifacts = ["/logs/artifacts/answer.txt"]` explicitly declares the artifact handoff to the separate verifier container (avoiding deprecated implicit `/logs/artifacts/` collection).
  - `[agent]` sets `network_mode = "no-network"` (Harbor `0.30.0` automatically allowlists inference hosts for `BaseInstalledAgent`s while keeping `oracle`/`nop`/host-driven agents on `disable_internet`), preventing agents from looking up public answers on Hugging Face or arXiv.
  - `instruction.md` and `environment/` omit benchmark identifiers, cohort names, and source arXiv IDs.
- **Hardened artifact grading**: `tests/grade.py` reads `/logs/artifacts/answer.txt` with `stat.S_ISREG` checks, tolerates BOM/invalid UTF-8 bytes via `utf-8-sig` + `errors="replace"`, catches only `FileNotFoundError` (propagating unexpected I/O errors), preserves unmodified upstream `strict_parsing=False` fallback behavior (e.g., `extract_last_integer` on unboxed text), sandboxes `sympy.sympify` / `sympy.parsing.sympy_parser.eval_expr` via a strict AST allowlist and builtins-free `global_dict` (blocking arbitrary Python execution such as `open(...)`, `eval(...)`, `__import__`, attribute escapes, or `S(...)` recursion while keeping legitimate prose containing quotes/English words unaffected), guards untrusted-text `extract_answer()` and `check_answers()` calls against `(ValueError, RecursionError, TimeoutError)` (including >4300-digit boxed integers, huge symbolic expressions like `\boxed{10^{5000}+x}`, deeply nested delimiters, and exponential CPU bombs via a 45 s `SIGALRM` budget), and returns `0` on empty, unparseable, or non-matching responses. `tests/test.sh` clears `/logs/verifier/reward.txt` before execution for clean standalone re-runs.
- **Scenario-3 single-call parity agent (`arxivmath-single-call@0.1.0`)**: Included in `src/arxivmath/parity_agent.py` (with shared OpenAI-compatible client `src/arxivmath/parity_client.py` and Pydantic `ArxivMathSingleCallOptions`) to match upstream `eth-sri/matharena` `PureModelSolver` single-turn semantics without tools. It strips the trailing `ARTIFACT_INSTRUCTION` line to recover the upstream prompt (matching `PureModelSolver.build_query` minus the single trailing newline stripped identically on both arms; verified via 120/120 between-arm SHA-256 identity) and writes the raw model response to `/logs/artifacts/answer.txt` for grading inside the separate offline verifier container.
- **Deterministic naming and splits**: Every task receives a unique, registry-safe name `matharena/arxivmath-<month>-<idx:02d>`. Oracle solutions (`solution/oracle.txt`) pass **103/103** (`1.0` reward) and NOP runs score **0/103** (`0.0` reward).

## Generated Task Structure

```text
datasets/arxivmath/
└── arxivmath-<month>-<idx:02d>/
    ├── task.toml                  # [task].name = "matharena/arxivmath-<month>-<idx:02d>", separate no-network verifier
    ├── instruction.md             # Exact upstream prompt from configs/competitions/arxiv/all.yaml + artifact output path
    ├── environment/
    │   └── Dockerfile             # Minimal python:3.12-slim agent workspace
    ├── solution/
    │   ├── solve.sh               # Copies oracle.txt to /logs/artifacts/answer.txt
    │   └── oracle.txt             # \boxed{<gold_answer>}
    └── tests/
        ├── Dockerfile             # Separate offline verifier image with pinned SymPy/ANTLR stack
        ├── test.sh                # Executes grade.py -> /logs/verifier/reward.txt
        ├── grade.py               # Mirrors eth-sri/matharena grader.py for arxiv/all.yaml
        ├── answer.json            # Pinned gold answer and upstream parser flags
        ├── LICENSE.matharena      # Upstream MIT license
        └── matharena/
            ├── __init__.py
            ├── parser.py          # Unmodified pinned upstream parser
            └── parse_manual.py    # Unmodified pinned upstream manual mappings
```

## Run Evaluation / Harness

### Run from the Harbor Registry (Primary, after registration)

```bash
harbor run -d matharena/arxivmath -a codex -m openai/<dated-model-id>
```

### Run Locally from Generated Tasks

```bash
# Oracle verification using the reference config
harbor run -c src/arxivmath/run_arxivmath.yaml

# Direct local path run (oracle or nop)
harbor run -p datasets/arxivmath -a oracle
harbor run -p datasets/arxivmath -a nop

# Single-task smoke test
harbor trial start -p datasets/arxivmath/arxivmath-december-01 -a oracle
```

## Usage: Create Task Directories

From `src/arxivmath/`:

```bash
# Install adapter dependencies
uv sync

# Generate all 103 tasks (default output: datasets/arxivmath)
uv run arxivmath --output-dir ../../datasets/arxivmath

# Generate the 40-task stratified parity subset (10 per monthly cohort)
uv run arxivmath --split parity --output-dir ../../datasets/arxivmath-parity

# Generate a small subset or specific task IDs
uv run arxivmath --limit 5 --overwrite --output-dir ../../datasets/arxivmath
uv run arxivmath --task-ids arxivmath-december-01 arxivmath-march-01 --overwrite --output-dir ../../datasets/arxivmath

# Run offline structural & grader audit (103/103 oracle, 0/103 blank, UTF-8/IO edge cases)
uv run python local_checks/check_generated.py
```

## Comparison with Original Benchmark (Parity)

Parity was evaluated symmetrically on the **40-task stratified parity subset** (`--split parity`, 10 tasks per monthly cohort: `december`, `january`, `february`, `march`; exact IDs in `scope-task-ids.txt`) using **Harbor `0.30.0`**, `arxivmath-single-call@0.1.0`, and `gpt-6.1-sol` (`reasoning_effort=low`, `max_completion_tokens=16384`, 3 paired runs per side after an initial 8-task interleaved sanity run across all 4 cohorts).

> **Original-arm implementation & model-ID disclosure:** The Original arm is executed via the local re-implementation in `local_checks/run_parity.py` (using `adapter.render_native_prompt(...).rstrip("\n")`, `parity_client.call_single_completion`, and the unmodified pinned `matharena.parser`), rather than upstream `matharena.runner.Runner` directly, because upstream `Runner` at `d98156fa` enables a second-turn `last_chance` reprompt unconditionally (`src/matharena/runner.py:795-834`). Both arms therefore evaluate the identical single-turn `PureModelSolver` prompt (minus the trailing newline stripped symmetrically on both sides) with `last_chance` disabled symmetrically; independent cross-checks confirmed 120/120 original-arm outputs match upstream `grader.extract_and_grade`. All 240 API completions returned the undated model identifier `gpt-6.1-sol` verbatim, matching upstream `configs/models/openai/gpt-61-sol.yaml`.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
|-------|-------|--------|----------------|--------------|----------------------|--------------------|
| arxivmath-single-call@0.1.0 | gpt-6.1-sol | pass@1 | 3 | 40 (38.8%) | 54.17 ± 3.00 | 58.33 ± 2.20 |

- **Raw per-run scores (`pass@1`, %)**:
  - **Original arm**: `[50.0, 52.5, 60.0]` (`20/40`, `21/40`, `24/40`) → **`54.17 ± 3.00`** (mean ± sample SEM)
  - **Harbor arm**: `[57.5, 62.5, 55.0]` (`23/40`, `25/40`, `22/40`) → **`58.33 ± 2.20`** (mean ± sample SEM)
- **Overlap & equivalence checks**:
  - Initial paired sanity check (8 interleaved tasks, 2/month): `8/8` between-arm prompt SHA-256 identity, `8/8` cross-scorer agreement, `0/8` Harbor exceptions (Original 3/8 vs. Harbor 5/8).
  - Full 3×40 run-score ranges overlap (`max(original) = 60.0 >= min(harbor) = 55.0` and `max(harbor) = 62.5 >= min(original) = 50.0`).
  - Paired t-test across the 40 tasks: `t = 1.000` (`df = 39`, `p = 0.32`), per-task pass-rate correlation `r = 0.8447`.
  - Between-arm prompt SHA-256 identity (after symmetric trailing-newline normalization): **`120 / 120` (100%)**.
  - Cross-scorer agreement (Harbor separate offline container verifier vs. unmodified upstream `matharena.parser` on identical outputs): **`120 / 120` (100%)**.
  - Harbor exceptions: **`0 / 120`**; all `240 / 240` completions ended with `finish_reason = stop` (`62,370` input / `267,839` output tokens).
- **Stock CLI agent smoke test**: Verified end-to-end on Docker with `codex@0.179.0` + `openai/gpt-6.1-sol` (`reasoning_effort=low`) on `arxivmath-december-01`: installed cleanly, auto-allowlisted inference endpoint under `[agent] network_mode = "no-network"` with `disable_web_search=True`, wrote `/logs/artifacts/answer.txt`, and graded cleanly in the separate offline verifier (`reward = 0.0` on an incorrect mathematical answer, `0 Exceptions`).
- **Links**:
  - Original benchmark repo (pinned): <https://github.com/eth-sri/matharena/tree/d98156fa67822629b7554faabeeea5682f4ad0ca>
  - Adapter PR: <https://github.com/harbor-index/adapters/pull/138>
  - Dataset PR: <https://github.com/harbor-framework/harbor-datasets/pull/402>
  - Parity experiments PR (HuggingFace): <https://huggingface.co/datasets/harborframework/parity-experiments/discussions/398>
  - Public artifacts mirror (pinned commit `6f5713d`, due to upstream HF 1M-file limit): <https://huggingface.co/datasets/DjangoJungle/arxivmath-parity-experiments/tree/6f5713dddb138fed58ea674a6420bd4348a45ae2/adapters/arxivmath>

### Reproduction Commands

```bash
# Step 1: Generate Harbor tasks (full 103 tasks)
cd src/arxivmath
uv run arxivmath --output-dir ../../datasets/arxivmath

# Step 2: Verify oracle (103/103) and nop (0/103)
harbor run -p ../../datasets/arxivmath -a oracle -n 8
harbor run -p ../../datasets/arxivmath -a nop -n 8

# Step 3: Install openai into Harbor's tool env if not already present, then run symmetric parity
# uv tool install harbor --with openai
uv run --extra parity python local_checks/run_parity.py \
  --split parity \
  --rounds 3 \
  --model gpt-6.1-sol \
  --reasoning-effort low \
  --max-completion-tokens 16384 \
  --timeout-sec 180 \
  --concurrency 6 \
  --out-dir /tmp/arxivmath-parity-3x40

# Step 4: Optional stock CLI agent smoke test
harbor run -p ../../datasets/arxivmath/arxivmath-december-01 -a codex -m openai/gpt-6.1-sol --ak reasoning_effort=low
```

## Notes & Caveats

- **Task ID scheme**: Upstream `problem_idx` resets per monthly cohort (`1..17` for `december`, `1..23` for `january`, `1..32` for `february`, `1..31` for `march`). The adapter constructs globally unique, deterministic IDs `arxivmath-<month>-<problem_idx:02d>`.
- **Prompt fidelity**: `instruction.md` uses the exact template from `configs/competitions/arxiv/all.yaml` rendered with upstream `_PromptFields` (with the trailing newline trimmed consistently), plus a single trailing line instructing the agent to write its complete response (including `\boxed{}`) to `/logs/artifacts/answer.txt`. For parity runs, `arxivmath-single-call@0.1.0` strips that trailing artifact instruction so both arms send the exact same prompt (verified 120/120 SHA-256 match).
- **No answer/source leakage & network policy backend note**: Upstream `source` (the originating arXiv paper ID) and `competition` strings are intentionally excluded from `instruction.md` and the agent container. `[agent]` sets `network_mode = "no-network"` while `[environment]` defaults to `public` for container/agent setup, which requires Harbor's `dynamic_network_policy = True` (and Linux `nft_fib` on Docker hosts when running installed CLI agents with auto-allowlisted inference endpoints; static-policy cloud backends reject differing setup vs. agent policies).
- **Upstream `last_chance` reprompt parity alignment**: In pinned `eth-sri/matharena@d98156fa` (`src/matharena/runner.py:820-852`), `Runner` issues a second-turn `last_chance` reprompt when strict extraction returns `None`. Parity runs must enable or disable `last_chance` identically on both arms.
- **Verifier pin**: `tests/Dockerfile` pins `sympy==1.14.0`, `antlr4-python3-runtime==4.11`, `regex==2024.11.6`, and `loguru==0.7.3`, matching `pyproject.toml`'s `dev` dependency group so offline checks and Docker verifier runs execute identical code.
- **No excluded tasks & upstream erratum (`arxivmath-march-13`)**: All 103 upstream problems are clean text-only final-answer problems with zero external images/URLs and 103/103 deterministic oracle pass. Note that pinned upstream `MathArena/arxivmath@f0a9cf83` records the answer key `e^{-c^2}` for `arxivmath-march-13` (from `arXiv:2603.10293v1`), whereas [`arXiv:2603.10293v2`](https://arxiv.org/abs/2603.10293v2) later corrected the limit to `e^{-c^2/2}` (all 6 parity runs derived `e^{-c^2/2}` and scored `0` symmetrically on both arms). The task is retained unmodified to preserve exact 103/103 fidelity to the pinned upstream benchmark release.

## Installation / Prerequisites

- Python `>= 3.12`
- [`uv`](https://docs.astral.sh/uv/)
- Docker (running daemon for container build and trial execution)
- Harbor CLI (`uv tool install harbor`, verified with Harbor `0.30.0`)

## Troubleshooting

- **SHA-256 verification error**: Ensure you have network access to `raw.githubusercontent.com` and `huggingface.co`, or pass local copies of the pinned upstream repo and parquet file via `--upstream-dir` and `--dataset-file`.
- **Docker build rate limits or slow pip installs**: All 103 tasks share the exact same `environment/Dockerfile` and `tests/Dockerfile` base layers, so Docker caches both images after the first task builds.
- **Missing `/logs/artifacts/answer.txt`**: If an agent fails to create `/logs/artifacts/answer.txt`, `tests/grade.py` treats the response as empty and records reward `0` cleanly without raising a verifier crash.

## Citation

```bibtex
@misc{dekoninck2026beyondbenchmarksmatharenaevaluation,
  title         = {Beyond Benchmarks: MathArena as an Evaluation Platform for Mathematics with LLMs},
  author        = {Jasper Dekoninck and Nikola Jovanovi{\'c} and Tim Gehrunger and K{\'a}ri R{\"o}gnvaldsson and Ivo Petrov and Chenhao Sun and Martin Vechev},
  year          = {2026},
  eprint        = {2605.00674},
  archivePrefix = {arXiv},
  primaryClass  = {cs.CL},
  url           = {https://arxiv.org/abs/2605.00674}
}
```

## Authors & Contributions

- **Adapter author**: Guanyu Jiang (`guanyujiang103@gmail.com`, GitHub: `@DjangoJungle`)
- **Original benchmark authors**: Jasper Dekoninck, Nikola Jovanović, Tim Gehrunger, Kári Rögnvaldsson, Ivo Petrov, Chenhao Sun, Martin Vechev (ETH Zurich / INSAIT)
