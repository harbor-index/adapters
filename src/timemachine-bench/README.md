# TimeMachine-bench → Harbor Adapter

## Overview

This adapter converts [Tohoku NLP's TimeMachine-bench](https://github.com/tohoku-nlp/timemachine-bench) into Harbor tasks. TimeMachine-bench evaluates agents on real-world Python repositories whose tests break when migrated to Python 3.12.11 and dependencies available as of 2025-07-31. The adapter reproduces the benchmark's original environments, provides a Harbor-compatible agent, and evaluates solutions using the benchmark's test scripts.

- **Source:** `tohoku-nlp/timemachine-bench` at commit `9928dbf`. The verified split contains 100 human-verified tasks with reference patches and difficulty labels.
- **Tasks in this adapter:** 100 (the complete verified split). The random split (100) and full split (1,145) are not adapted because they do not provide gold patches.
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

The upstream baseline agent uses a LangGraph-based tool loop (`agents/src/main/solve_openai.py`). Its tools include directory listing, file search and viewing, file editing, test execution, log inspection, and reverting the last edit. The agent operates with temperature 0 (not applied to gpt-5 models; see Notes & Caveats), a maximum of 100 LLM calls, 10 test runs, and a 600-second timeout per test run. Editing test files is prohibited by the tool implementation.

## Adapter Features

- **Complete verified split:** generates all 100 verified records as individual Harbor tasks. Task names follow `tohoku-nlp/timemachine-bench__<owner>__<repo>` (lowercased), providing stable identifiers.
- **Pinned and verified source data:** downloads `benchmark/data/v1/timemachine-bench-verified.jsonl` from upstream commit `9928dbf` and verifies its SHA-256 checksum. A local JSONL file can also be supplied through `--jsonl`.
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
- **Original test execution:** the verifier runs `bash /work/test_<repo>.sh` with a 600-second timeout. The binary reward is 1 if the test script exits successfully, otherwise 0.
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
│           └── test_patch.diff       # 19 records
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

# Run with the parity agent (from the adapters repository root)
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

Results are saved in `jobs/` by default.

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
- `--split`: select the dataset split. Use `verified` for the 100 adaptable tasks or `parity` for the parity subset.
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
- **Estimated API cost:** approximately $4.85 across all six runs, using Azure gpt-5-mini list pricing of $0.25/1M input tokens and $2.00/1M output tokens, without cache discounts.
- **Infrastructure:** the relay recorded 1,812 successful chat-completion HTTP 200 responses. One HTTP 500 at 08:28 was retried by the OpenAI client and the trial completed. Two HTTP 502 errors at 07:25 occurred before the relay's CA-depth fix and before any parity run. Seven HTTP 500 responses on `GET /responses` at 19:06 were caused by Codex's WebSocket probe during the codex smoke test, which fell back to HTTP; they were not parity traffic.

### Oracle and Other Agents

- **Oracle:** 100/100 at reward 1.0 on Harbor 0.27.0, `linux/amd64` (x86_64), adapter commit `c66d05d`, with 0 exceptions; the environment check matched upstream on all 100 tasks.
- **Null agent (`nop`):** all 100 tasks; result to be added.
- **Standard agent (Harbor only):** codex@0.169.0 with gpt-5-mini on the 10 parity tasks; result to be added.

### Links

- Original benchmark: [tohoku-nlp/timemachine-bench](https://github.com/tohoku-nlp/timemachine-bench) (commit `9928dbf`).
- Original-side parity fork: [yyy1000/timemachine-bench](https://github.com/yyy1000/timemachine-bench/tree/458ab1d9d6dc8fa5ebc36422bb42c685a376c23d).
- Adapter PR: [harbor-index/adapters#58](https://github.com/harbor-index/adapters/pull/58).
- Dataset PR: [harbor-framework/harbor-datasets#320](https://github.com/harbor-framework/harbor-datasets/pull/320).
- Parity results: [Harbor parity-experiments discussion #324](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/324). The central repository exceeded the Hugging Face Hub's 1-million-file limit (HTTP 422), so the actual result bundle is mirrored at [elfgum/timemachine-bench-parity-experiments](https://huggingface.co/datasets/elfgum/timemachine-bench-parity-experiments/tree/6c0516d128714fc5739cee752396ecf7d2009fda/adapters/timemachine-bench).

### Reproducing Parity

The following commands reproduce the original-side and Harbor-side parity runs. Both sides need `OPENAI_API_KEY` and, for an OpenAI-compatible endpoint, `OPENAI_BASE_URL`. The reported runs reached Azure through the relay in the fork's `harbor_parity/llm-relay.nginx.conf`.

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

- **Verified-only scope:** only the verified split has gold patches. The random and full splits cannot currently provide the same oracle and precision evaluation. The adapter therefore generates 100 tasks rather than all 1,145 records.
- **Architecture:** upstream resolved its environments on x86_64, so task images are built for `linux/amd64`. On arm64 hosts Docker runs these images under emulation, which is much slower and has not been validated. Native arm64 builds (before the images were pinned to `linux/amd64`) resolved different wheels or versions for some records, e.g. `dlebech/lyrics-generator` (`tensorflow_hub`) and `bguedj/pyrotor` (floating-point tolerance). x86_64 is the reference platform.
- **Separate grading:** the agent executes tests during its interaction loop, but the verifier re-runs the test script in a fresh container. Repository side effects from test execution (for example, rewritten data files) can carry over, matching the upstream behavior of a mounted repository.
- **pass@1 semantics:** upstream pass@1 records success at the agent's own final test run. Harbor grades the final state by executing the test script again in the verifier. The two measurements are not inherently identical, although they matched in all 30 parity trials.
- **Agent network access:** the agent container has public network access because CLI agents may need it. Packages installed by the agent are not available during grading because grading runs in a fresh container.
- **Directory-listing behavior:** upstream `list_dir` intends to hide `setup_` and `test_` scripts but compares against `owner/repo`, so the intended filtering does not work. The adapter deliberately preserves this behavior.
- **Repository restoration (`/work`):** upstream's agent edits a separate clean clone with the record's patches applied, mounted over `/work` for each test run. Files written to `/work` during image setup (including `build/`, `*.egg-info`, and the Poetry source configuration in `k8s-snapshots`) are therefore not visible to the upstream agent. The adapter snapshots `/work` immediately after applying patches and restores it after setup and environment validation. This behavior was fixed in commit `c66d05d`. Before the fix, sanity testing showed additional `build/lib` search matches in `demorest/sdmpy` (four matches versus two upstream).
- **LLM relay:** the Azure VM's outbound connections were dropped after a few idle minutes. Long non-streaming gpt-5-mini requests (over approximately 4–6 minutes of reasoning) could hang until the client's 600-second timeout and be retried. The original and Harbor parity runs therefore used the same nginx relay on the VM, with plain HTTP inbound, HTTPS outbound, and TCP keepalive enabled. Request and response bodies were unchanged. A roughly 390-second request succeeded with TCP keepalive but timed out at 1,200 seconds without it.
- **Precision metric and file creation:** upstream `get_patch.sh` diffs all `.py` files between the initial and final states, so new or deleted Python files can affect upstream prec@1. Harbor only grades modifications to existing files; new/deleted files are recorded in `metrics.json` but are not graded. No parity trial on either side created or deleted a `.py` file through agent edits, so both sides' parity precision results use the same edits. New files observed during runs were test-generated artifacts, including pickle caches, result PNGs, and a test file. No agent edit to a protected test/setup file was discarded in any trial.
- **Build requirements:** building task images requires network access to GitHub and PyPI. Native per-task builds take approximately 1–3 minutes.
- **Paper versus released implementation:** Section 4 of the paper specifies a maximum output length of 512 tokens and temperature 0. However, the released `solve_openai.py` sets temperature 0 without an output-token cap. Both parity implementations use the released code, ensuring parity with each other rather than reproducing the paper's stated cap.
- **Temperature handling:** upstream pins `langchain-openai` 0.3.33, which drops `temperature=0` for `gpt-5*` model names. Consequently, gpt-5 models run at the API default temperature (1), whereas gpt-4.1 models retain temperature 0. This behavior applies equally to both parity sides.
- **Token budget:** the paper's Table 12 reports approximately 9.8M–41.6M input tokens and 0.17M–0.59M output tokens across the complete 100-task verified split, depending on the model. This corresponds to approximately 100k–420k input tokens per task and should be considered when estimating evaluation costs.
- **Prior implementation:** this adapter supersedes [harbor-framework/harbor#2729](https://github.com/harbor-framework/harbor/pull/2729), a previous implementation that shipped only 8/100 tasks, used per-test fractional rewards, froze dependencies instead of using the historical TimeMachine index, and rewrote the upstream setup/test scripts.
- **Dataset publication:** the dataset PR contains `datasets/timemachine-bench` (100 tasks, tag `v1.0`) and `datasets/timemachine-bench-parity` (10 tasks, tag `parity`). Both were generated from the same sources used for oracle and parity evaluation. Publish `parity` before `v1.0` so that `latest` resolves to the full dataset.

## Installation / Prerequisites

- **Harbor:** tested on Harbor `0.27.0` (Git tag `v0.27.0`, commit `96c86af`; adapter evaluation commit `c66d05d`).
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
  | Adapter (oracle and parity runs) | `c66d05d` |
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

This adapter is developed and maintained by [Junhao Liu](https://github.com/yyy1000) as part of the Harbor-Index adapters project.

- **Benchmark adaptation:** TimeMachine-bench verified split integration and task generation.
- **Environment reproduction:** historical Python dependency resolution, repository checkout, patch application, and setup-script execution.
- **Agent integration:** `timemachine-agent`, adapted from the upstream LangGraph implementation.
- **Evaluation:** separate verifier, binary test-based rewards, and upstream-compatible precision metrics.
- **Parity validation:** original-versus-Harbor experiments, result analysis, and reproducibility infrastructure.

For issues, bug reports, or contributions, please use the [adapter pull request](https://github.com/harbor-index/adapters/pull/58) and the main Harbor adapters repository.
