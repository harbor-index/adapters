# TimeMachine-bench → Harbor Adapter

## Overview

This adapter converts [Tohoku NLP's TimeMachine-bench](https://github.com/tohoku-nlp/timemachine-bench) into Harbor tasks. TimeMachine-bench evaluates agents on real-world Python repositories whose tests break when migrated to Python 3.12.11 and dependencies available as of 2025-07-31. 

- **Source:** `tohoku-nlp/timemachine-bench` at commit `9928dbf`. The verified split contains 100 human-verified tasks with reference patches and difficulty labels.
- **Tasks in this adapter:** 100 (the complete verified split), which is the registered dataset. The random (100) and full (1,145) splits can also be generated with `--split random` / `--split full`; they have no gold patches, so their tasks are graded on pass@1 only, with no oracle solution and no prec@1.
- **Main adaptation:** each task reconstructs its original repository environment using the upstream Dockerfile semantics, applies the original repository and test patches, and runs the upstream setup process against its date-filtered PyPI index. A separate verifier collects agent edits, restores a clean grading environment, and evaluates the repository's original test script.
- **Metrics:** pass@1 measures whether the test script exits successfully. prec@1 measures line-level precision of non-test Python edits against the upstream gold patch.

| Split | Tasks | Reference patches | Difficulty labels |
| --- | ---: | --- | --- |
| verified | 100 | Yes | 64 Easy / 30 Medium / 6 Hard |
| random | 100 | No | No |
| full | 1,145 | No | No |

## What is TimeMachine-bench?

TimeMachine-bench is a software engineering benchmark introduced at EACL 2026. It evaluates an agent's ability to repair Python repositories when their dependencies and execution environment are moved to a newer Python version.

The benchmark uses real GitHub repositories whose tests break under Python 3.12.11 with dependencies available as of 2025-07-31. To reproduce historical dependency environments, it provides a date-filtered PyPI index, `pypi-timemachine`.

Each benchmark record contains the repository information, the target commit, environment setup instructions, repository patches, test patches, dependency versions, and (for the verified split) a gold patch.

The original benchmark evaluates agents using two metrics:

- **pass@1:** whether the repository's test script exits with status code 0.
- **prec@1:** line-level precision of non-test `.py` file edits against the gold patch.

The verified split contains 100 tasks: 52 use `unittest` and 48 use `pytest`.

The upstream baseline agent uses a LangGraph-based tool loop (`agents/src/main/solve_openai.py`). Its tools include directory listing, file search and viewing, file editing, test execution, log inspection, and reverting the last edit. The agent operates with temperature 0, a maximum of 100 LLM calls, 10 test runs, and a 600-second timeout per test run.

## Adapter Features

- **Complete verified split:** generates all 100 verified records as individual Harbor tasks. Task names follow `tohoku-nlp/timemachine-bench__<owner>__<repo>` (lowercased), providing stable identifiers.
- **Pinned and verified source data:** downloads `benchmark/data/v1/timemachine-bench-verified.jsonl` from upstream commit `9928dbf`. A local JSONL file can also be supplied through `--jsonl`.
- **Faithful environment reconstruction:** each task image follows the upstream per-record Dockerfile semantics:
  - Starts from `python:3.12.11`, pinned by digest (`sha256:c1a5d356…`), using `mirror.gcr.io`, and is built for `linux/amd64` because upstream resolved its environments on x86_64.
  - Clones the repository at the exact commit specified in the benchmark record using a shallow fetch by SHA, then removes `.git`, matching upstream's `01_clone_repo.sh`.
  - Applies the original `patch` and `test_patch` using `patch -p0 -t -E`, matching upstream's `03_apply_patches.sh`.
  - Uses the upstream `pypi-timemachine` submodule at commit `37eb7d1`, including its pinned requirements and separate virtual environment, during the image build.
  - Runs the upstream setup script with `PIP_INDEX_URL` pointing to the historical package index, then removes the temporary index server and virtual environment.
  - Preserves the additional upstream Dockerfile step for `miracle2k/k8s-snapshots`, including its Poetry source configuration.
  - Does not leave `PIP_INDEX_URL` set in the final image.
- **Environment validation:** every image build checks the installed package versions against the record's `dependency_versions`, and the result is reported under `environment` in `verifier/metrics.json`. The check matched upstream on all 100 tasks in the oracle run.
- **Separate verifier:** grading uses `environment_mode = "separate"`. The verifier collects filesystem changes under `/work` against a build-time SHA-256 baseline and transfers changed files into a fresh container. Only edits to files that existed in the baseline are eligible for grading; test files and setup/test scripts are excluded.
- **Original test execution:** the verifier runs `bash /work/test_<repo>.sh` with a 600-second timeout, as an unprivileged user (see Notes & Caveats). The binary reward is 1 if the test script exits successfully, otherwise 0.
- **Additional evaluation metrics:** `prec@1`, the test log, and applied/discarded file information are recorded in `verifier/metrics.json`. These metrics are informational and do not affect the binary reward.
- **Custom parity agent (`timemachine-agent`):** vendors the upstream agent implementation unchanged, except for `execute_tests`, which executes the repository's test script in place. Its dependencies are pinned using the exact upstream `agents/uv.lock` in a virtual environment at `/opt/tmb-agent` inside the task container. It is loaded by import path, `timemachine_bench.parity_agent.agent:TimeMachineParityAgent`, with `src/timemachine-bench/src` on `PYTHONPATH`.
- **Faithful instruction:** adapts the upstream system prompt for CLI agents while retaining the original opening, Python/dependency instructions, and rules. It additionally specifies the test command, read-only test files, and that new/deleted files and package changes are not graded.
- **Oracle solutions:** `solution/solve.sh` applies the record's own gold patch from the pinned upstream JSONL. This makes the 100/100 oracle reproducible directly from the generated dataset.

## Generated Task Structure

```text
<task-id>/
├── task.toml
├── instruction.md
├── environment/
│   ├── Dockerfile
│   └── timemachine/
│       ├── collect.py
│       ├── env_check.py
│       ├── dependency_versions.txt
│       ├── run_setup.sh
│       └── patches/
│           ├── patch.diff
│           └── test_patch.diff
├── solution/
│   ├── solve.sh
│   └── gold.patch
└── tests/
    ├── test.sh
    ├── evaluate.py
    ├── gold.patch
    └── task_info.json
```

## Run Evaluation / Harness

### Running with Datasets Registry

After the dataset is published:

```bash
# Run the complete dataset with the oracle (the default agent)
harbor run -d tohoku-nlp/timemachine-bench

# Run the 10-task parity subset
harbor run -d tohoku-nlp/timemachine-bench@parity

# Run with a standard agent and model
harbor run -d tohoku-nlp/timemachine-bench \
  -a codex -m openai/gpt-5-mini --ak version=0.169.0

# Run with the parity agent
PYTHONPATH=src/timemachine-bench/src harbor run -d tohoku-nlp/timemachine-bench \
  -a timemachine_bench.parity_agent.agent:TimeMachineParityAgent \
  -m openai/gpt-5-mini
```

### Using Job Configurations

From the repository root, after generating the tasks (see Usage):

```bash
# Oracle evaluation
harbor run -c src/timemachine-bench/run_timemachine-bench.yaml
```

The parity configuration runs the parity agent on `datasets/timemachine-bench-parity` (generated with `--split parity`) with one attempt per job. To reproduce the three runs:

```bash
export OPENAI_API_KEY=... OPENAI_BASE_URL=...   # OPENAI_BASE_URL for an OpenAI-compatible endpoint
for k in 1 2 3; do
  PYTHONPATH=src/timemachine-bench/src \
    harbor run \
      -c src/timemachine-bench/run_timemachine-bench_parity.yaml \
      --job-name timemachine-bench-parity-run$k
done
```

### Running Individual Trials

```bash
# Run the oracle on one task
harbor trial start \
  -p datasets/timemachine-bench/<task-id>

# Run the parity agent on one task
PYTHONPATH=src/timemachine-bench/src harbor trial start \
  -p datasets/timemachine-bench/<task-id> \
  -a timemachine_bench.parity_agent.agent:TimeMachineParityAgent \
  -m openai/gpt-5-mini
```

## Usage: Create Task Directories

From the repository root:

```bash
cd src/timemachine-bench
uv sync

uv run timemachine-bench \
  --output-dir ../../datasets/timemachine-bench
```

Available flags:

- `--output-dir`: directory to write generated tasks (default `datasets/timemachine-bench` at the repository root).
- `--split`: select the dataset split: `verified` (default, 100 tasks), `parity` (the 10-task parity subset), `random` (100) or `full` (1,145). Random and full tasks have no oracle solution and report `prec` as null, because those records have no gold patch. Without `--output-dir`, splits other than verified are written to `datasets/timemachine-bench-<split>`.
- `--task-ids`: generate only specified repositories, e.g. `brmc/shortbus` or `brmc__shortbus`.
- `--limit`: generate only the first N tasks.
- `--overwrite`: overwrite existing task directories.
- `--jsonl`: use a local copy of the upstream verified JSONL instead of downloading it.

Run the adapter unit tests:

```bash
uv run pytest tests
```

The test suite currently contains 12 tests.

## Comparison with Original Benchmark (Parity)

Parity was evaluated on 10 tasks (10% of the verified split), with three runs per side, using the same upstream agent implementation and model. Both implementations ran on the same Azure VM (x86_64, 8 vCPU, 32 GB RAM) on November 28, 2026.

The 10 tasks were drawn once with `random.Random(2026)`, in proportion to the difficulty levels: 6 Easy, 3 Medium and 1 Hard. One generator samples the levels in that order, each from its task IDs (lowercase, as generated) sorted alphabetically. `derive_parity_task_ids()` in `adapter.py` is this procedure, and a unit test checks that it reproduces the fixed list.

The reported values are mean ± sample SEM across three runs.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
| --- | --- | --- | --- | --- | --- | --- |
| timemachine-agent@upstream-9928dbf | gpt-5-mini-2025-08-07 | pass@1 (%) | 3 | 10 (10% of 100) | 83.33 ± 3.33 | 86.67 ± 3.33 |
| timemachine-agent@upstream-9928dbf | gpt-5-mini-2025-08-07 | prec@1 (%) | 3 | 10 (10% of 100) | 48.98 ± 2.37 | 49.73 ± 5.06 |

- **Per-run pass@1 (%):** Original: 90 / 80 / 80; Harbor: 80 / 90 / 90.
- **Per-run prec@1 (%):** Original: 44.25 / 51.19 / 51.50; Harbor: 56.35 / 39.79 / 53.06.
- **Statistical interpretation:** the run-score ranges overlap for both metrics. The observed differences are consistent with run-to-run variability rather than a demonstrated performance difference.
- **Agent and model:** both sides use `timemachine-agent`, based on the upstream agent at commit `9928dbf`, and Azure deployment `gpt-5-mini` (served model `gpt-5-mini-2025-08-07`).
- **Run order:** sanity check on 5 tasks (5/5 on both sides), then run 1 on both sides, then runs 2–3 on both sides.
- **Attempts:** every attempt, including failed and repeated ones, is listed in `attempt_ledger.json` in the parity results. Infrastructure failures (a registry quota on an early smoke build, an LLM call that hung before the relay was added, the package index down after a scheduled VM shutdown before original run 2) were re-run in the same slot. One sanity run per side completed before the final configuration and was repeated: the original side before the relay, the Harbor side before the `/work` fix in `c66d05d`.
- **Concurrency:** the upstream benchmark processes repositories serially. The Harbor parity configuration executes four trials concurrently, each with its own container and conversation. This is an execution-level difference, not an agent parameter.
- **Per-task behavior:** six of the ten tasks passed all three runs on both sides. The remaining tasks were:
  - `exa`: Original 2/3, Harbor 3/3.
  - `sfneal/PillowImage`: Original 2/3, Harbor 3/3.
  - `LedgerHQ/marshmallow_dataclass` (Hard): Original 1/3, Harbor 0/3.
  - `joway/lemon`: Original 2/3, Harbor 2/3, with different individual runs failing.
- **Failure analysis:** `LedgerHQ/marshmallow_dataclass` fails on both implementations with genuine errors in the agent's marshmallow-3 migration (`TypeError` in `class_schema`, affecting `test_newtype` and `test_builtin_list`). Other disagreements shuffle across runs, indicating stochastic variation.
- **Verifier validation:** Harbor's in-loop test result matched the final verifier reward in all 30 trials, and the environment check matched upstream in all 30.
- **Token usage (three runs):**

  | Side | Input tokens | Output tokens | LLM calls |
  | --- | ---: | ---: | ---: |
  | Original | 5.40M | 0.78M | 853 |
  | Harbor | 4.78M | 0.38M | 769 |

  The output-token difference is primarily attributable to a few reasoning-heavy calls producing 120k–270k output tokens: four on the original side and two on Harbor. Per-task output usage was otherwise similar. Both sides read the same upstream `Total output tokens` line.
- **Infrastructure:** the relay recorded 1,812 successful chat-completion HTTP 200 responses.

### Oracle and Other Agents

- **Oracle:** 100/100 at reward 1.0 on Harbor 0.27.0, `linux/amd64` (x86_64), adapter commit `3ea68e8`, with 0 exceptions; the environment check matched upstream on all 100 tasks. It was also 100/100 at `c66d05d`, before the tests ran as a non-root user.
- **Null agent (`nop`):** 0/100 on all 100 tasks, with 0 exceptions; no task passes without a fix.
- **Standard agent (Harbor only):** codex@0.169.0 with gpt-5-mini on the 10 parity tasks, one run: 9/10, with 0 exceptions. The one failure (`MycroftAI/mycroft-messagebus-client`) ended its turn before making an edit, so no change was graded.

### Links

- Original benchmark: [tohoku-nlp/timemachine-bench](https://github.com/tohoku-nlp/timemachine-bench) (commit `9928dbf`).
- Original-side parity fork: [yyy1000/timemachine-bench](https://github.com/yyy1000/timemachine-bench/tree/458ab1d9d6dc8fa5ebc36422bb42c685a376c23d).
- Adapter PR: [harbor-index/adapters#58](https://github.com/harbor-index/adapters/pull/58).
- Dataset PR: [harbor-framework/harbor-datasets#320](https://github.com/harbor-framework/harbor-datasets/pull/320).
- Parity results: [Harbor parity-experiments discussion #324](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/324). The central repository exceeded the Hugging Face Hub's 1-million-file limit (HTTP 422), so the actual result bundle is mirrored at [elfgum/timemachine-bench-parity-experiments](https://huggingface.co/datasets/elfgum/timemachine-bench-parity-experiments/tree/396939c36133bd26ca93bd5dfd6bace3eaeba7a6/adapters/timemachine-bench).

### Reproducing Parity

The following commands reproduce the original-side and Harbor-side parity runs. Both sides need `OPENAI_API_KEY` and, for an OpenAI-compatible endpoint, `OPENAI_BASE_URL`.

**1. Original benchmark side**

```bash
git clone --recursive -b harbor-parity https://github.com/yyy1000/timemachine-bench.git
cd timemachine-bench
git checkout 458ab1d

# Upstream's date-filtered PyPI index
docker compose up -d

# Linux runner image for the unmodified upstream pipeline
docker build -t tmb-parity-runner harbor_parity

# <env file>: OPENAI_API_KEY=... and OPENAI_BASE_URL=...
# Run 1 (after the 5-task sanity check)
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v "$PWD:$PWD" -w "$PWD" \
  --env-file <env file> tmb-parity-runner \
  bash harbor_parity/run_parity.sh -w "$PWD/parity-work" -x gpt-5-mini -s 1 -n 1

# Runs 2-3, after run 1 on both sides
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v "$PWD:$PWD" -w "$PWD" \
  --env-file <env file> tmb-parity-runner \
  bash harbor_parity/run_parity.sh -w "$PWD/parity-work" -x gpt-5-mini -s 2 -n 3
```

Each run writes `parity-work/run<k>/evaluation_summary.json` (pass@1, prec@1) and `per_repo.jsonl`. See the fork's `harbor_parity/README.md` for details.

**2. Harbor side**

From the adapter repository root:

```bash
cd src/timemachine-bench
uv sync
uv run timemachine-bench --split parity --output-dir ../../datasets/timemachine-bench-parity
cd ../..

export OPENAI_API_KEY=... OPENAI_BASE_URL=...
for k in 1 2 3; do
  PYTHONPATH=src/timemachine-bench/src \
    harbor run \
      -c src/timemachine-bench/run_timemachine-bench_parity.yaml \
      --job-name timemachine-bench-parity-run$k
done
```

The parity job configuration uses one attempt per job, four concurrent trials, and the pinned `timemachine-agent` implementation.

## Notes & Caveats

- **Random and full splits:** only the verified split includes gold patches and human verification. Random and full tasks (`--split random` / `--split full`) are built and graded the same way, but they have no oracle solution and no prec@1, and they lack the test patches that human verification added to 19 verified records, so some of them may not be solvable. When we checked on 2026-12-12, 96 of the 100 random tasks built: three repos have since been deleted from GitHub, and chrishoage/arrsync fails upstream too (its patch empties `requirements.txt`). A few are noisy: pwyf/bdd-tester marks its main source file as a test file, so it can't be solved, and andersonfrailey/blackjack has a random test that sometimes passes with no change. Still, codex with gpt-5-mini solved 5 of 10 random tasks, so tasks without a gold patch can be solved and graded. Only the verified split is registered and was used for parity.
- **Workspace restoration (`/work`):** Upstream edits a clean clone with patches applied and mounts it over `/work` on each test run. As a result, build artifacts written during image setup (like `build/`, `*.egg-info`, or the Poetry source config in `k8s-snapshots`) are hidden from the upstream agent. To replicate this, the adapter snapshots `/work` right after applying patches and restores it once setup and environment validation finish (fixed in commit `c66d05d`). Prior to this fix, sanity checks turned up extra search matches under `build/lib` in `demorest/sdmpy` (four matches vs. two upstream).
- **Separate grading:** During the interaction loop, the agent runs tests inside its own container, whereas the verifier re-runs the test script from scratch in a fresh container. Any repository side effects from running those tests (like rewritten data files) carry over, which matches upstream's mounted-repo setup.
- **pass@1 semantics:** Upstream measures pass@1 based on the agent's final test run, while Harbor determines the grade by re-running the test script in the verifier on the final state. 
- **Precision metric & file creation:** Upstream's `get_patch.sh` diffs all `.py` files between the initial and final states, meaning newly created or deleted Python files affect upstream `prec@1`. Harbor only grades edits to existing files—new or deleted files are logged in `metrics.json` without affecting the grade. Fortunately, no agent created or deleted a `.py` file in any parity trial on either side, so the precision numbers compare identical sets of edits. The only new files created during runs were test-generated artifacts (pickle caches, output PNGs, and a generated test file), and no agent ever modified a protected setup/test file.
- **Tests run as a non-root user:** upstream runs the test script as root in a throwaway container and reads its exit status from outside. In Harbor the verifier's container also holds the reward files, so the test script, which imports the agent's code, runs as an unprivileged user. That user owns `/work` and a copy of `/root` (setup steps such as `poetry install` put files there), but it can't reach `/logs` or `/tests`, and all its processes are killed before the reward is written. Before this change, code run by the tests could write `reward.json` and turn a failing run into a pass (found in review). The parity runs used the old grader, so we re-graded their 30 Harbor submissions at `3ea68e8`: pass@1 and prec@1 came out the same for all 30.
- **Resource limits:** tasks get 16 GB of memory, like upstream's test container, and 2 CPUs (upstream sets no CPU limit). Harbor also needs an agent time limit, which upstream doesn't have; it is 7,200 s, and the longest agent phase in the parity runs took 1,116 s. The parity runs used 8 GB and 3,600 s, and no graded trial hit a memory, test or agent limit.
- **Directory listing:** upstream's `list_dir` tool tries to hide `setup_<repo>.sh` and `test_<repo>.sh` in `/work`, but it compares them with the `owner/repo` form of the name, so nothing gets hidden. The ported agent passes the same name, so both sides show the two scripts.
- **prec@1 in Harbor results:** the reward is pass@1 only. A single reward key keeps Harbor's pass@k working. prec@1 is in each trial's `verifier/metrics.json`. Upstream averages it over all tasks, failed ones included; for a job on verified tasks:

  ```bash
  python3 -c 'import glob, json, sys; p = [json.load(open(f))["prec"] for f in glob.glob(sys.argv[1] + "/*/verifier/metrics.json")]; print(f"prec@1 = {100 * sum(p) / len(p):.2f}% over {len(p)} trials")' jobs/<job-name>
  ```
- **Token budget:** According to Table 12 in the paper, a full run across all 100 verified tasks uses roughly 9.8M–41.6M input tokens and 0.17M–0.59M output tokens depending on the model (~100k–420k input tokens per task). Keep this range in mind when budgeting for evaluation runs.
- **Dataset publication:** The dataset PR includes `datasets/timemachine-bench` (100 tasks, tagged `v1.0`) and `datasets/timemachine-bench-parity` (10 tasks, tagged `parity`), both generated at `3ea68e8`, the commit of the oracle run. The parity runs used `c66d05d`; only the grading scripts and resource limits have changed since. Be sure to publish `parity` before `v1.0` so that the `latest` tag points to the full 100-task dataset.

## Installation / Prerequisites

- **Harbor:** tested on Harbor `0.27.0` (Git tag `v0.27.0`, commit `96c86af`; adapter `c66d05d` for parity, `3ea68e8` for the oracle).
- **Python environment:** install `uv` and synchronize the adapter environment:

  ```bash
  cd src/timemachine-bench
  uv sync
  ```

- **Container runtime:** Docker or another Harbor-supported container runtime, installed and running.
- **Network access:** GitHub and PyPI access are required when generating/building task images. The agent also requires public network access.
- **LLM credentials:** set `OPENAI_API_KEY` and, when using an OpenAI-compatible endpoint, `OPENAI_BASE_URL`.
- **Separate verifier support:** each generated `task.toml` sets `[verifier] environment_mode = "separate"` with a `[[verifier.collect]]` hook that ships the agent's edits to the verifier. No job configuration is needed for this, but it requires Harbor 0.24.0 or later (tested on 0.27.0).

- **Reproducibility pins:**

  | Component | Version / revision |
  | --- | --- |
  | TimeMachine-bench | `9928dbf` |
  | Verified JSONL SHA-256 | `eafedd60…` |
  | pypi-timemachine | `37eb7d1` |
  | Python base image | `3.12.11`, pinned by digest |
  | Harbor | `0.27.0` / `96c86af` |
  | Adapter (parity runs) | `c66d05d` |
  | Adapter (oracle run, published dataset) | `3ea68e8` |
  | Original-side runner | `yyy1000/timemachine-bench@38bf3b3` |
  | Agent | `timemachine-agent@upstream-9928dbf` |
  | Agent dependencies | Upstream `agents/uv.lock` |
  | Azure served model | `gpt-5-mini-2025-08-07` |
  | langchain-openai | `0.3.33` |

## Troubleshooting

- **Task image build fails:** verify network access to GitHub and PyPI. Native task builds require downloading repository contents and historical package dependencies.
- **Dependency versions differ from the record:** check `environment` in the trial's `verifier/metrics.json` (`matches_upstream`, `missing`, `extra`). Differences usually mean the image was not built for `linux/amd64`.
- **Agent sees unexpected build artifacts:** ensure the `/work` snapshot and restore behavior from adapter commit `c66d05d` is present. Without it, files generated during setup may be visible to the agent when they are absent upstream.
- **Verifier fails to start:** confirm Harbor is version 0.24.0 or later, which supports `[verifier] environment_mode = "separate"` and `[[verifier.collect]]` in `task.toml`.
- **Verifier reward differs from the in-loop test result:** inspect the verifier's fresh-container test log and compare the final collected edits against the build-time baseline. The verifier intentionally grades the final state rather than trusting the agent's last test output.
- **arm64 hosts:** the images run under emulation, which is slow and has not been validated. Use an x86_64 host for reference reproduction.
- **Long-running LLM requests time out:** check outbound TCP connection stability and keepalive settings. The original parity environment required an nginx relay with TCP keepalive to prevent idle connection drops during long reasoning requests.
- **Unexpected token usage:** inspect individual task logs. A small number of reasoning-heavy calls can account for a disproportionate share of output tokens.

## Citation

If you use TimeMachine-bench, please cite the original benchmark:

```bibtex
@inproceedings{fujii-etal-2026-timemachine-bench,
    title = {{TimeMachine-bench: A Benchmark for Evaluating Model Capabilities in Repository-Level Migration Tasks}},
    author = {Fujii, Ryo and Morishita, Makoto and Yano, Kazuki and Suzuki, Jun},
    year = {2026},
    booktitle = {Proceedings of the 19th Conference of the European Chapter of the Association for Computational Linguistics (Volume 1: Long Papers)},
    pages = {8233--8264}
}
```

Original benchmark: [https://github.com/tohoku-nlp/timemachine-bench](https://github.com/tohoku-nlp/timemachine-bench).

## Authors & Contributions

This adapter is developed and maintained by [Junhao Liu](https://github.com/yyy1000) from the Harbor team.

**Issues and Contributions:**
- Submit issues and pull requests to the main repository
- Follow the project's coding style and commit guidelines
