## Pencil Puzzle Bench (PPBench) → Harbor Adapter

## Overview

This adapter brings the direct-ask track of Pencil Puzzle Bench (PPBench) to Harbor. Each task is one pencil puzzle, a logic puzzle with a unique solution such as Sudoku, Slitherlink or Nurikabe. The agent gets the puzzle rules, an input-format example and the board in a single prompt, and has to return the full list of moves that solves it. A task scores 1 only if replaying those moves on the puzzle engine solves the puzzle.

- **Size:** 300 tasks, the whole `golden` split shipped with PPBench (`golden_300.jsonl`): 20 puzzle types × 15 puzzles. Nothing is excluded, so the Harbor dataset has one task per golden puzzle.
- **Puzzle types:** country, dbchoco, firefly, heyawake, hitori, kurodoko, lightup, lits, mashu, norinori, nurikabe, nurimaze, nurimisaki, sashigane, shakashaka, shikaku, slither, sudoku, tapa, yajilin.
- **Provenance:** [approximatelabs/pencil-puzzle-bench](https://github.com/approximatelabs/pencil-puzzle-bench), pinned at `518012b`, and the paper [arXiv:2603.02119](https://arxiv.org/abs/2603.02119). The code and data are MIT-licensed; the registered dataset directories include upstream's license.
- **Scope:** only the direct-ask track (one model call, no tools). PPBench's agentic track, where the model can check intermediate board states with tools, isn't included.
- **Main modifications:** the prompt is upstream's, byte for byte, plus one line telling the agent where to write its answer. Scoring uses upstream's `extract_result`, with a few integrity checks added during review (see [Notes & Caveats](#notes--caveats)).

## What is Pencil Puzzle Bench?

Pencil Puzzle Bench, by Justin Waugh (Approximate Labs), evaluates multi-step reasoning on pencil puzzles: constraint-satisfaction puzzles with verified unique solutions. Answers are checked by replaying moves on the [pzpr.js](https://github.com/robx/pzprjs) puzzle engine, so the evaluation is deterministic and needs no LLM judge. The benchmark has two evaluation modes. In direct ask, the model sees the rules and the board once and returns a JSON list of moves. In the agentic mode, it can play moves and inspect the board over many turns. The metric is the solve rate: the share of puzzles whose replayed moves leave the board complete and correct. At the time of adaptation, the best direct-ask result on the [public leaderboard](https://www.ppbench.com/) was 50.0%, while the agentic mode was close to saturated.

## Adapter Features

- **Generation with upstream code.** Prompts are built by upstream's `DirectAskStrategy.build_agent()` at generation time, never copied by hand. A round-trip test recovers the exact system and user prompts from `instruction.md` and compares them with upstream; all 300 prompt pairs were checked this way before submission.
- **Stable task names.** `approximatelabs/ppbench__{pid}-{first 8 hex chars of sha1(puzzle URL)}`. Each `task.toml` also records the id upstream's runner accepts for selecting a puzzle (`{pid}_{last 8 chars of the URL}`) as `upstream_id`.
- **No answers in the agent container.** The agent environment is plain `python:3.12.13-slim-bookworm` with no PPBench package, no Node and no upstream files. The PPBench package ships the solutions (only XOR-obfuscated), so it is installed only in the verifier image.
- **Separate verifier.** Scoring runs in its own container (`environment_mode = "separate"`, image built from `tests/`), which receives `/app/answer.md` as an artifact. The verifier installs `ppbench==0.1.0` from PyPI by hash; its package files are identical to the pinned commit. The JS bridge is warmed up at build time, so scoring needs no network.
- **Scoring.** Upstream's `extract_result` decides whether the moves solve the puzzle. Before the engine runs, the verifier reads and parses the answer with upstream's own parsing, rejects commands that replace the puzzle or change its rules, and enforces an input budget. After replay it checks that the puzzle definition is unchanged. Details are in [Notes & Caveats](#notes--caveats).
- **Infrastructure errors are never scored as 0.** Engine work runs in a fresh process per attempt (one attempt plus up to three retries, 45 s each). If the engine can't start, the trial ends as a verifier error with no reward file. `details.json` records the attempts and why an answer was rejected (`rejected_by`: read, parse, blocklist, budget:commands, budget:repeat, budget:coordinates, budget:operations, integrity, move_error or none).
- **Oracle and nop.** The oracle writes upstream's reference move list (`moves_full`); every task scores 1. An agent that writes nothing scores 0 on every task.
- **Parity tooling.**
  - `ppbench_adapter.parity_agent:ParityAgent` is a single-call Harbor agent. It recovers upstream's system and user prompts from `instruction.md` and sends them through upstream's own harness (`run_strategy`), so streaming, timeouts, retry classification and backoff match upstream. It then writes the reply to `/app/answer.md`.
  - `parity/run_upstream.py` runs the original side: a fresh checkout of upstream at `518012b` with `parity/upstream.patch` applied (DeepSeek model entry, timeout, SDK retries, and scoring through the same checks as the Harbor verifier).
  - Both sides read the same settings from `src/ppbench_adapter/parity.toml`, and a test checks that they agree. `parity/mock_server.py` serves canned replies to both sides, and `parity/compare_mock.py` compares the captured request bodies and results byte for byte.
- **Exact task sets.** `--split parity` selects 40 tasks (2 per puzzle type, seed 42), listed in `parity_task_ids.json`. Generating into a non-empty directory requires `--overwrite`, which also removes stale task directories. `check_task_set.py` asserts that a dataset directory matches a manifest exactly.
- **Tests.** 210 offline verifier cases (golden answers, puzzle-replacing commands, malformed and oversized answers, injected bridge failures), plus adapter, task-selection and parity tests.

## Generated Task Structure

```
ppbench/
├── {task_id}/                    # e.g. ppbench__sudoku-25d8b385
│   ├── task.toml                 # Task config, metadata (pid, size, upstream_id), separate verifier
│   ├── instruction.md            # Upstream's direct-ask system + user prompt, plus the answer-file line
│   ├── environment/
│   │   └── Dockerfile            # Agent container: plain python:3.12.13-slim-bookworm
│   ├── solution/
│   │   └── solve.sh              # Oracle: writes the reference move list to /app/answer.md
│   └── tests/                    # Separate verifier image
│       ├── Dockerfile            # Node + pinned runtime deps + ppbench 0.1.0 (by hash)
│       ├── ppbench-requirements.txt
│       ├── config.json           # Puzzle URL and type (no solution)
│       ├── verify.py             # Read/parse checks, upstream extract_result, integrity check, retries
│       └── test.sh
```

Adapter code:

```
src/ppbench/
├── .python-version
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── parity_task_ids.json          # The 40 parity tasks
├── pyproject.toml
├── uv.lock
├── run_ppbench.yaml              # Oracle on the full dataset
├── run_ppbench_parity.yaml       # Parity agent on the parity subset
├── run_ppbench_terminus.yaml     # Terminus-2 generalization check
├── parity/
│   ├── run_upstream.py           # Original-side runner (pinned checkout + upstream.patch)
│   ├── upstream.patch
│   ├── upstream_scoring.py
│   ├── mock_server.py
│   ├── compare_mock.py
│   └── test_parity.py
├── src/ppbench_adapter/
│   ├── __init__.py
│   ├── adapter.py
│   ├── main.py
│   ├── check_task_set.py
│   ├── parity.py
│   ├── parity.toml               # Shared model settings for both sides
│   ├── parity_agent.py
│   └── task-template/
└── tests/
```

## Run Evaluation / Harness

### Running with Datasets Registry

Once the dataset is registered ([harbor-datasets#412](https://github.com/harbor-framework/harbor-datasets/pull/412)):

```bash
# Oracle (reference solutions)
harbor run -d approximatelabs/ppbench

# Your agent and model
harbor run -d approximatelabs/ppbench -a <agent_name> -m "<model_name>"

# The 40-task parity subset
harbor run -d approximatelabs/ppbench-parity -a <agent_name> -m "<model_name>"
```

Until then, prepare the tasks locally as described in [Usage](#usage-create-task-directories).

### Using Job Configurations

From the repository root, after generating `datasets/ppbench`:

```bash
# Oracle on all 300 tasks
harbor run -c src/ppbench/run_ppbench.yaml

# Any agent on a locally prepared dataset
harbor run -p datasets/ppbench -a <agent_name> -m "<model_name>"

# Resume a job
harbor job resume -p /path/to/jobs/directory
```

Results go to `jobs/` by default.

### Running Individual Trial

```bash
harbor trial start -p datasets/ppbench/<task_id>
harbor trial start -p datasets/ppbench/<task_id> -a <agent_name> -m "<model_name>"
```

## Usage: Create Task Directories

```bash
cd src/ppbench
uv sync

# All 300 tasks into datasets/ppbench at the repository root
uv run ppbench

# The 40-task parity subset
uv run ppbench --split parity --output-dir ../../datasets/ppbench-parity
```

Flags:
- `--output-dir`: where to write tasks (default: `datasets/ppbench` at the repository root)
- `--split {full,parity}`: all 300 tasks (default) or the 40 parity tasks
- `--task-ids`: generate only these task names
- `--limit`: generate only the first N selected tasks
- `--overwrite`: required for a non-empty output directory; also removes PPBench task directories that aren't in the selection

Generation fails unless the written task set matches the selection exactly. To check an existing directory against a manifest:

```bash
uv run python src/ppbench_adapter/check_task_set.py ../../datasets/ppbench-parity parity_task_ids.json
```

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|----------------|--------------|--------------------------------|----------------------------|
| ppbench-direct-ask@1.0 (original: upstream DirectAskStrategy) | deepseek-flash (DeepSeek-V4.1-Flash-1214) | Solve rate (%) | 3 | 40 (13.3% of 300) | 45.00 ± 0.00 | 46.67 ± 0.83 |

Scores are mean ± sample SEM over three runs. Per-run solve rates were 45.0 / 45.0 / 45.0 (original) and 45.0 / 47.5 / 47.5 (Harbor), so the run ranges overlap. All 240 trials were scored, with no infrastructure errors left. Full details are in `parity_experiment.json`, and the raw runs are in [harbor-index/parity-experiments-1#10](https://huggingface.co/datasets/harbor-index/parity-experiments-1/discussions/10).

Paired outcomes over the 120 paired trials (3 runs × 40 tasks):

| Outcome | Count |
|---|---:|
| Solved by both | 44 |
| Solved by original only | 10 |
| Solved by Harbor only | 12 |
| Solved by neither | 54 |

The two sides agreed on 98 of 120 paired outcomes (81.67%). For comparison, each side's agreement with its own repeat runs was 85.00% (original) and 78.33% (Harbor), 81.67% pooled. The cross-side agreement matches that baseline, which is consistent with the disagreements coming from run-to-run variation of the model rather than from the adapter.

**Setup (identical on both sides).**
- Model: `deepseek-flash` on DeepSeek's API. The API has no dated model IDs; on the run date (2026-12-24), DeepSeek's docs listed DeepSeek-V4.1-Flash-1214 behind this alias, and all 255 requests returned `deepseek-flash`.
- Request: the same direct-ask messages, default thinking mode, no tools and no sampling overrides. `max_tokens = 131072` (upstream sets none).
- Timeouts and retries: 1800 s per request, up to 3 outer attempts using upstream's retry rules, and 0 SDK retries. The agent timeout is 6000 s.
- Scoring: the same read, parse, blocklist, budget and integrity checks on both sides.
- Runs: a 5-task sanity check per side, then three rounds. In each round both sides ran at the same time, at concurrency 6 per side. Before any paid run, a mock server confirmed byte-identical requests on all 40 tasks.

**Reproduction.**

```bash
read -rsp 'DeepSeek API key: ' DEEPSEEK_API_KEY && export DEEPSEEK_API_KEY

# 1. Generate the parity subset and check it against the manifest
cd src/ppbench
uv sync
uv run ppbench --split parity --output-dir ../../datasets/ppbench-parity --overwrite
uv run python src/ppbench_adapter/check_task_set.py ../../datasets/ppbench-parity parity_task_ids.json

# 2. Original side: pinned upstream checkout + parity/upstream.patch.
#    Use a new output directory for every run; upstream skips puzzles already solved in an existing one.
uv run --frozen python parity/run_upstream.py ../../datasets/ppbench-parity ../../parity-runs/original-run1 --concurrency 6

# 3. Harbor side, from the repository root
cd ../..
uv run --project src/ppbench --frozen --with harbor==0.29.0 \
  harbor run -c src/ppbench/run_ppbench_parity.yaml
```

A run's score is the number of solved tasks divided by 40. For runs 2 and 3, go back to `src/ppbench`, rerun step 2 with a new output directory (`../../parity-runs/original-run2`, then `original-run3`) and rerun step 3, then report the mean ± sample SEM across runs. The published runs started both sides at the same time in each round; running the steps one after another also works but spreads the two sides over a longer period.

**Generalization check (Harbor side only, not part of parity).** Terminus-2 with `deepseek-flash` on 5 of the 40 parity tasks solved 1 of 5, with no trial errors. `run_ppbench_terminus.yaml` covers all 40 tasks; the run was limited to the first 5 because the full 40 was projected to cost over $10. The agent container had no network (via a local Docker override, `network_mode: none`), and the model was called from the host. Four of the five trajectories searched the local filesystem for PPBench files and found none. Some tried to fetch the puzzle engine or install `z3-solver`; those network attempts were blocked, and none tried to install PPBench itself.

**Cost.** The three parity rounds cost about $11.22 at DeepSeek's off-peak price. The sanity check added $0.40 and the Terminus-2 check about $1.72.

## Notes & Caveats

- **Prompt change.** The only change to upstream's prompt is one added line asking for the answer in `/app/answer.md`. The parity agent strips it and sends upstream's exact messages.
- **Scoring additions (deviations from upstream, applied identically on the original side for parity).**
  - *Puzzle-replacing commands.* Upstream's replay also accepts engine commands that are not puzzle input, such as `newboard`, which replaces the puzzle. In review, `["newboard,1,1", "mouse,left,1,1"]` scored 1 on 10 of 20 puzzle types (150 of 300 tasks). Answers containing `newboard`, `clear`, `editmode`, `setconfig` or `flushexcell` now score 0. Other commands behave as upstream: `cursor` is ordinary input (it moves the cursor for later key presses), and unknown commands are ignored by the engine. As a second guard, the puzzle's problem URL must be unchanged after replay. All 300 golden answers pass both checks.
  - *Input budget.* Upstream accepts an unbounded mouse repeat count, so a single move can run past any deadline. Answers are now limited to 10,000 commands, a repeat count of 100, 1,000 coordinates per mouse command and 20,000 input operations in total. Over-budget answers score 0 before any replay. Golden answers use at most 857 commands, repeat 1 and 4 coordinates. An answer at every limit finishes both replays in under 10 s on one CPU.
  - *Answer errors.* A missing, empty or non-file answer, or one that fails upstream's parsing (including `RecursionError` or `ValueError` from `json.loads`, which upstream doesn't catch), scores 0 without retries; upstream counts these as unsolved. Answer files over 5 MB also score 0, a limit upstream doesn't have since it reads the reply directly. If every attempt fails and at least two of them end with the same `JavaScriptError` raised while replaying the agent's moves, the answer scores 0 as well.
- **Leakage with internet access.** The agent container has no PPBench files, but an agent with internet access could install the `ppbench` package and decode the bundled solutions. When running tool-using agents, restrict their network to the model API, as the generalization check did, or audit trajectories.
- **Truncated replies.** DeepSeek V4.1 Flash sometimes spends the entire 131,072-token budget on reasoning and returns no answer, especially on `heyawake-0d09472c`. After all attempts, these count as unsolved on both sides, as upstream does. This happened in 1 original and 3 Harbor trials. Upstream's raw runner records such a trial as `solved: null` and exits non-zero; the published analysis scores it 0 under the same empty-answer rule as the Harbor verifier.
- **Settings that differ from upstream's defaults.** Upstream uses a 12-hour request timeout, 5 SDK retries and no output cap. Parity pinned 1800 s, 0 SDK retries and 131,072 tokens on both sides, so the worst case fits the agent timeout.
- **Results location.** `harborframework/parity-experiments` is over Hugging Face's file limit, so oracle, nop and parity results are in [harbor-index/parity-experiments-1#10](https://huggingface.co/datasets/harbor-index/parity-experiments-1/discussions/10).
- **Validation.** Oracle 300/300 and nop 0/300 with Harbor 0.29.0 at adapter commit `6b4a403`. Parity tooling is at `019bbd6`, and the results were recorded in `34d3da0`.

## Installation / Prerequisites

- Docker, running.
- Harbor 0.29.0 (`uv tool install harbor==0.29.0`).
- uv and Python 3.12+.
- Node.js on the host to generate tasks: prompts are built with upstream's puzzle engine, which runs in Node via JSPyBridge.
- Git, for the original-side parity runner, which clones upstream.
- For parity only, `DEEPSEEK_API_KEY` in the environment.

```bash
cd src/ppbench
uv sync
```

## Troubleshooting

- **Verifier errors with no reward:** the puzzle engine (Node via JSPyBridge) failed to start, or replay kept failing or timing out, on every attempt. This is usually an overloaded machine. Lower `n_concurrent_trials` and rerun those trials. They are reported as errors on purpose, not as 0.
- **Image builds fail behind a TLS-intercepting proxy:** the verifier image installs Python packages, so the build needs to trust your proxy's CA. Configure that locally and don't commit it into task files.
- **Disk usage:** every task builds its own verifier image. Keep `delete: true` in the job config and prune finished images if space runs low; the shared layers are cached across tasks.
- **"Output directory is not empty":** pass `--overwrite`, or generate into a fresh directory.
- **Parity runner refuses to start:** `run_upstream.py` needs a new output directory for every run and asserts that all 40 parity puzzles were selected. Regenerate the parity subset and check it with `check_task_set.py`.

## Citation

```bibtex
@misc{waugh2026pencilpuzzlebench,
  title={Pencil Puzzle Bench: A Benchmark for Multi-Step Verifiable Reasoning},
  author={Justin Waugh},
  year={2026},
  eprint={2603.02119},
  archivePrefix={arXiv},
  url={https://arxiv.org/abs/2603.02119}
}
```

## Authors & Contributions

This adapter was developed and is maintained by [Junhua Liu](mailto:jeshualiu@gmail.com) for Harbor-Index v2.0. Thanks to the reviewers of [harbor-index/adapters#93](https://github.com/harbor-index/adapters/pull/93), whose findings led to the integrity checks and the stricter error handling.

**Issues and Contributions:**
- Submit issues and pull requests to the main repository.
- Follow the project's coding style and commit guidelines.
