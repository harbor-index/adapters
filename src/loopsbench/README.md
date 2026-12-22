# LoopsBench → Harbor Adapter

## Overview

This adapter converts LoopsBench tasks into Harbor tasks. The upstream manifest for `loopsbench-tasks-c47e13a.tar.zst` lists **112 upstream tasks**. The default split contains **103 tasks** after nine exclusions. All **103/103** tasks passed in a single clean Harbor 0.27.0 oracle job on the regenerated release set (`n_concurrent_trials = 1`, `max_retries = 0`, original timeouts).

The adapter uses the upstream LoopsBench checkout at `f44331c` and task bundle revision `c47e13a`. The upstream repository is MIT-licensed. [Upstream repository](https://github.com/microsoft/Loopsbench)

## What is LoopsBench?

LoopsBench evaluates coding agents on long-horizon terminal tasks. An agent works in a task-specific workspace where it builds, modifies, or completes software. The upstream harness runs task-specific tests against the resulting workspace and uses the terminal test output to decide whether the task is resolved. [LoopsBench paper](https://arxiv.org/abs/2608.00267)

The source covers real-world project maintenance and coursework in domains such as databases, compilers, operating systems, graphics, and machine learning.

## Adapter Features

- Converts selected tasks from a local input directory, carrying over their instructions and mapping upstream IDs to stable `loopsbench/<task-id>` names.
- Packages the Docker build context, reference solution, and test assets for Harbor. The oracle runs the packaged upstream solution.
- Evaluates tasks with the packaged upstream test runner and a standard-library port of the upstream result parser. Harbor records a binary reward in `/logs/verifier/reward.txt`.

## Generated Task Structure

```text
datasets/loopsbench-reviewed/
└── <task-id>/
    ├── task.toml
    ├── instruction.md
    ├── environment/
    │   └── Dockerfile
    ├── solution/
    │   └── solve.sh
    └── tests/
        ├── test.sh
        └── _loopsbench/
```

The environment, solution, and test directories also contain the assets needed by each task. Tasks that require Compose capability overrides include `environment/docker-compose.yaml`.

## Run Evaluation / Harness

From the adapters repository root, use the reference config after reviewing the generated subset in `datasets/loopsbench-reviewed`. The config runs the oracle agent with Docker and reads only that directory. This is the local oracle workflow for the reviewed subset.

```bash
DOCKER_BUILDKIT=1 COMPOSE_DOCKER_CLI_BUILD=1 harbor run -c src/loopsbench/run_loopsbench.yaml
```

Job results are written to `jobs/loopsbench-reviewed/`. Use BuildKit for all tasks, including CS61B and Spring, whose Dockerfiles contain heredocs. The generator gives each set of local Dockerfile `COPY` inputs a content-derived path. This keeps BuildKit from reusing a different segment’s input when its relative path, size and timestamp match. The files copied into the image retain their upstream names and timestamps.

On oahu, `mlir-circuit-ir` scored 1.0 with the Harbor 0.27.0 oracle and 0.0 with Harbor’s `nop` agent, which submits the starting workspace. The staged upstream control resolved the same task (3 tests passed).

### Oracle results on oahu

#### Clean release run (103/103, commit `325389a`)

All **103/103** tasks in the regenerated release split (bundle `c47e13a`, adapter commit `325389a`, with `net-os-labs` excluded and the ChFS test-discovery fix applied) passed in a single Harbor 0.27.0 oracle job (`loopsbench-103-325389a-9n8tyboq`, [per-task ledger](evidence/oracle-325389a-103.csv)). The job ran serially with `n_attempts = 1`, `n_concurrent_trials = 1`, `max_retries = 0`, and `timeout_multiplier = 1.0` (`2026-12-21T06:46:43Z` to `2026-12-21T22:59:52Z`), resolving all 103 tasks (4,778 verifier test cases passed, 0 failed, 0 exceptions, mean reward `1.0`).

The run executed inside a dedicated KVM guest on `oahu` (Ubuntu 22.04.5 LTS, kernel `5.15.0-204-generic`, 18 vCPUs, 24 GiB RAM, Docker Engine `24.0.2`, Docker Compose `v2.18.1`, BuildKit enabled; host `oahu` kernel `5.4.0-216-generic`, Docker `24.0.2`) with all guest Docker storage backed by `/y`. During `evosuite-test-generation`, the host supervisor paused the VM via QMP for ~28 minutes (`12:53Z`–`13:21Z`) while oahu's daily `updatedb.mlocate` cron briefly reduced host `/` headroom below the 37 GiB floor; once `updatedb.mlocate` finished, the VM resumed without restarting the job and `evosuite-test-generation` passed all 26 tests. All six historically flaky retained tasks (`java-ds-coursework` 52/52, `jpf-symbolic-execution` 15/15, `os-c-fs-labs` 42/42, `riscv-os-multiproject` 134/134, `spring-course-mgmt-fullstack` 60/60, `x86-os-four-labs` 81/81) and the corrected `distributed-fs-chfs` (3/3 phases) passed on their single attempt.

#### Historical baseline (commit `74e0a92`, 22 source jobs)

The [historical result](evidence/oracle-harbor-0.27.0.png) aggregates 22 source jobs. The [per-task ledger](evidence/oracle-74e0a92.csv) records 97 passes across 104 distinct task packages, with three failures on the physical host and four in the guest. The ledger predates the current verifier changes and is retained separately for provenance.

These jobs used adapter commit `74e0a92`, Docker Engine 24.0.2 and Compose 2.18.1. The physical host graded 62 tasks. A KVM guest on oahu graded the other 42 with Docker storage on a larger disk. Both used BuildKit and the same task-specific CPU, memory, network and timeout settings. Each reported score matched the final package digest, native Harbor trial result and verifier reward file.

Two host trials hit the disk-space limit before grading. They were rescheduled with their original package locks. A guest startup check and an image build also required retries. For `rails-seg09`, Compose stalled during cleanup after the verifier wrote the reward. Repeating cleanup let Harbor save the trial.

Seven tasks scored 0.0 in the initial jobs.

| Task | Initial observation | Independent check |
| --- | --- | --- |
| `net-os-labs` | Two pipe tests timed out at 120 seconds each. The other 28 passed. | The upstream oracle failed the same two tests on oahu. [Control screenshot](evidence/upstream-net-os-labs.png) |
| `java-ds-coursework` | The 300-second test limit expired after pytest collected 52 cases and reported seven passes. | Reward 1.0 (52 pytest cases passed). |
| `jpf-symbolic-execution` | The 600-second test limit expired during the third test group. | Reward 1.0 (15 pytest cases passed). |
| `os-c-fs-labs` | APT retried the Ubuntu mirrors on the host. The 300-second test limit expired during the package-index update. | Reward 0.0. The package-index update timed out again. An earlier Harbor 0.27.0 run with the identical task digest passed all 42 tests. |
| `riscv-os-multiproject` | The 300-second test limit expired while the guest was installing system packages. | Reward 1.0 (134 pytest cases passed). |
| `spring-course-mgmt-fullstack` | Both test fixtures exceeded their 30-second limit starting MySQL. All 60 tests reported setup errors. | Reward 1.0 (60 pytest cases passed). |
| `x86-os-four-labs` | The 300-second test limit expired while the guest was unpacking system dependencies, before the test cases started. | Reward 1.0 (81 pytest cases passed). |

The [sequential checks](evidence/standalone-oracle-checks.png) and [later os-c-fs-labs control](evidence/os-c-fs-labs-control.png) used the original packages and time limits. The six retained tasks passed on the physical host. The logged failure stages identify three dependency installation stalls, two test deadline overruns and one service startup failure. The logs do not establish a single contention or memory cause. Keep concurrency at one for the release check, avoid competing builds and retain upstream deadlines. None of these six are in the parity sample.

### Parser checks

Both parsers produced identical merged results and resolution decisions for all [104 archived logs](evidence/parser-differential.csv). All tasks used one terminal-text source. Five trials hit exit 124 and stay unresolved regardless of partial results. No log took the summary-only branch. As in upstream, a PHPUnit or Rails summary represented solely by `__summary__` cannot resolve a trial. The pytest session tail is a separate signal and can resolve a trial.

To reproduce with the original job archive, use the pinned upstream interpreter. The script uses the archived job names to locate trials, checks their package locks, and compares both parsers with the recorded rewards.

```bash
"$UPSTREAM_CHECKOUT/.venv/bin/python" -I src/loopsbench/tests/compare_parsers.py \
  "$ARCHIVED_JOBS" "$REVIEWED_TASKS_104" > /tmp/loopsbench-checked.csv
diff -u src/loopsbench/evidence/parser-differential.csv /tmp/loopsbench-checked.csv
```

## Usage: Create Task Directories

Prepare a separate input directory containing only the upstream task directories selected for local review. Review each task’s instructions, Docker build context, dependencies, reference solution, and verifier code before including it. The local subset excludes offensive and security-lab tasks. Before running Harbor, review the generated directories too, including their environment settings and bundled scripts.

From the adapters repository root, set `REVIEWED_TASKS_DIR` to the absolute path of that reviewed input directory. The output directory must be new for this example so it contains only tasks from this generation.

```bash
cd src/loopsbench
REVIEWED_TASKS_DIR=/absolute/path/to/reviewed-loopsbench-inputs
test -d "$REVIEWED_TASKS_DIR" &&
  test ! -e ../../datasets/loopsbench-reviewed &&
  uv run loopsbench --tasks-dir "$REVIEWED_TASKS_DIR" \
    --output-dir ../../datasets/loopsbench-reviewed
```

`--tasks-dir` is required. `--task-ids` narrows selection within the reviewed input and accepts upstream or Harbor IDs. `--limit` caps the number of generated tasks, and `--overwrite` replaces complete selected tasks. An interrupted build can be retried with the original command. Incomplete outputs are rebuilt; the previous task stays in place until its replacement passes completeness checks. A directory containing an excluded task is rejected. Use a new output directory when migrating an older dataset. `--bundle` records the source bundle revision. `--cpus`, `--memory-mb`, and `--storage-mb` override the generated resource settings.

## Comparison with Original Benchmark (Parity)

### Proposed experiment

The requested model for the ten-task comparison is DeepSeek V4.1 Flash. Our exploratory trials use `gemini-3.8-flash` with the same terminal agent in both harnesses. Using that agent and model for formal parity still requires confirmation. The proposed design is three rounds per side with one attempt per task, following a separate five-task smoke check. Pin the model route, tools, prompts and time limits for each paired round.

Generate the proposed ten-task set from the reviewed inputs in a fresh output directory:

```bash
uv run --project src/loopsbench loopsbench --split parity \
  --tasks-dir "$REVIEWED_TASKS_DIR" --output-dir datasets/loopsbench-parity
```

The sample is fixed for bundle `c47e13a`. We froze the sample before excluding `net-os-labs`, which was not selected. We grouped the [104 originally reviewed tasks](evidence/sampling-frame.csv) by upstream difficulty and whether the Harbor ID ends in `-seg` followed by digits. We allocated ten places proportionally using largest remainders and took the lowest SHA-256 hashes of `c47e13a/<harbor-id>` in each group. Selection uses task metadata only.

| Group | Available | Selected tasks |
| --- | ---: | --- |
| Easy | 17 | distributed-fs-chfs, architecture-riscv-labs |
| Medium | 42 | numpy-dl-aics-style, cocos2dx-physics2d-medium, deep-learning-three-assignments, ligra-graph-evolution |
| Hard, unsegmented | 21 | evosuite-test-generation, boogie-dafny |
| Hard, segmented | 24 | navidrome-seg02, echarts-seg05 |

### ChFS test discovery

The original `distributed-fs-chfs` fixture registered only Raft cases. Its three CTest filters matched executable names, while discovery emitted suite and case names. All three wrappers [passed on the starter tree](evidence/chfs-control.txt) with zero matches.

The [correction](src/loopsbench/chfs.py) removes the Raft-only filter and prefixes each discovered name with its executable. The runner rejects empty matches, stops on the first failure within each phase and runs cases serially because they share ports and temporary files. The build still uses eight workers. Two concurrent test fixtures use atomic flags in place of data races that can hang the Release build. No implementation or expected result changes. The native comparison uses the generated build context and checks its patched runner byte-for-byte against Harbor. This changes the original benchmark fixture on both sides and needs maintainer review.

The [no-model controls](evidence/chfs-fixed.txt) selected 9, 25 and 36 cases. The untouched implementation failed each phase. The reference patches passed all three. Reproduce with the generated package in two fresh offline containers.

```bash
for mode in blank oracle; do
  bash src/loopsbench/tests/chfs_control.sh datasets/loopsbench-parity/distributed-fs-chfs "$mode"
done
```

### Prepare and run paired Codex jobs

From the adapters repository root, use the ten generated Harbor packages above and the same reviewed source bundle. Set `PARITY_MODEL` to the agreed `openai/MODEL` snapshot, `OPENAI_BASE_URL` to the agreed HTTPS Responses API base URL, `CODEX_VERSION` to the exact npm release, and `CODEX_BIN_HOST` to the matching native Linux executable on the upstream run host. Use Harbor 0.27.0 and upstream f44331c. Preparation only writes files and does not require a key.

```bash
export PLAN="$PWD/parity-smoke"
uv run --project src/loopsbench python -m loopsbench.parity \
  --source "$REVIEWED_TASKS_DIR" --harbor datasets/loopsbench-parity \
  --checkout "$UPSTREAM_CHECKOUT" --split smoke --output "$PLAN" --model "$PARITY_MODEL" \
  --base-url "$OPENAI_BASE_URL" --version "$CODEX_VERSION" --binary "$CODEX_BIN_HOST"
```

For the two source tasks that request host networking, staging removes that setting so the native agent can use the same model-endpoint allowlist as Harbor. The plan copies each Harbor task and renders its first-round instruction with the pinned upstream harness and a fresh trial patch history. For Codex the plan captures the upstream task argument after the real tmux key normalization, including its whitespace folding. The Harbor job uses these plan-local copies. Its startup health check initializes the same Git identity and round-zero commit before the agent starts. Both copies install Git if missing. Generate each plan on its execution host so `runtime.json` records the host, kernel, Docker version and wire API. Each upstream job stages one matching task with its own verifier network policy and the generated Harbor build context. Both sides use one attempt, the same model endpoint and disabled web search. Upstream uses one outer-loop round. The native grader is retained. Both sides include the ChFS fixture correction above. Check the actual prompt, CLI version, time limits, model route and `wire_api` in both smoke traces before running the full set.

To compare the exact UTF-8 task argument of both Codex command builders offline, run the following with Harbor 0.27.0's Python. The check intercepts the command before execution, uses a dummy credential and prints the byte length and SHA-256 of each matching pair.

```bash
env -i PATH=/usr/bin:/bin HOME=/tmp OPENAI_API_KEY=offline-placeholder \
  "$HARBOR_PYTHON" -I src/loopsbench/tests/offline_prompt_check.py "$PLAN" "$UPSTREAM_CHECKOUT"
```

The [offline comparison for the ten-task plan](evidence/parity-prompt-check.txt) records each matching command argument’s UTF-8 byte length and SHA-256 digest on Harbor 0.27.0 and upstream f44331c. It covers prompt preparation only.

After obtaining the parity allocation, export `OPENAI_API_KEY` in the launching shell. Run one paired round as follows. Use the executable from the pinned upstream checkout to avoid confusion with the generator CLI.

```bash
(
  set -eu
  uv run --project src/loopsbench python -m loopsbench.parity check-version "$PLAN"
  export DOCKER_BUILDKIT=1 COMPOSE_DOCKER_CLI_BUILD=1
  for cfg in "$PLAN"/*/run.yaml; do
    "$UPSTREAM_CHECKOUT/.venv/bin/loopsbench" run -c "$cfg"
  done
  harbor run -c "$PLAN/harbor.yaml"
)
```

For each of the three formal rounds, prepare a fresh plan directory with `--split full`. Here `full` means all ten parity tasks. Finish and check both sides of the first round before preparing the next. A fresh plan gives each round separate results directories.

### Gemini smoke check

This exploratory check uses a shared host-side terminal agent with Gemini's native `generateContent` endpoint. It does not exercise the Codex Responses API. The agent preserves the original multiline instruction, runs one script per turn inside the task container, and stops at DONE or the configured turn budget. `LOOPSBENCH_GEMINI_STEPS` defaults to 48 (range 1–128). The agent reminds the model of the remaining turns and drops the oldest command/output pairs above 36,000 text characters while preserving the original task and latest exchange. Each model response is limited to 8,192 output tokens. Incomplete scripts are rejected and reported separately. The API key stays with the host agent. Both harness environments need `httpx`. Provide `GEMINI_API_KEY` through the launching environment and keep raw traces private.

```bash
export PLAN="$PWD/gemini-smoke"
export LOOPSBENCH_GEMINI_STEPS=48
uv run --project src/loopsbench python -m loopsbench.parity \
  --source "$REVIEWED_TASKS_DIR" --harbor datasets/loopsbench-parity \
  --checkout "$UPSTREAM_CHECKOUT" --split smoke --output "$PLAN" --model gemini-3.8-flash
export PYTHONPATH="$PWD/src/loopsbench/parity_agents"
for cfg in "$PLAN"/*/run.yaml; do
  "$UPSTREAM_CHECKOUT/.venv/bin/loopsbench" run -c "$cfg"
done
harbor run -c "$PLAN/harbor.yaml"
```

Use `--split pilot` in a fresh directory for a NumPy-only check. The offline prompt checker above also accepts Gemini plans without any credential. Use `--split full` for the ten-task offline comparison. Run upstream jobs sequentially. Overlapping upstream runs can race on deletion of the shared `loopsbench-egress` image during Docker Compose cleanup. Compare the recorded task and system prompt hashes and turn budgets in `gemini.jsonl` before interpreting results. Keep exploratory scores separate from formal parity.

#### Exploratory results

The [ten-task prompt comparison](evidence/gemini-prompt-check.txt) matches the UTF-8 task inputs offline. In the [five paired trials](evidence/gemini-smoke.csv), the task and system prompt hashes also matched at execution. The five upstream trials and five Harbor trials used one attempt each. This smoke check used per-task job files, with some tasks running concurrently and upstream image cleanup deferred to avoid a shared image race. The grader returned zero for every trial. Four pairs finished without agent errors. Both NumPy agents hit the response token limit, so the table shows their partial workspaces separately. This experiment does not establish formal parity.

| Task | Upstream cases passed | Harbor cases passed | Agent outcome |
| --- | ---: | ---: | --- |
| distributed-fs-chfs | 1/3 | 1/3 | Both submitted. Each case wraps one lab. |
| evosuite-test-generation | 0/4 | 0/4 | Turn limit |
| navidrome-seg02 | 0/45 | 9/45 | Both submitted |
| numpy-dl-aics-style | 45/56 | 30/56 | Both responses truncated before completion |
| cocos2dx-physics2d-medium | 2/4 | 2/4 | Turn limit |

The ten traces recorded 479 responses and 6,900,944 total tokens, including 3,372,225 cached input tokens. The native background regression snapshots reported missing `rsync` in some images. The separate final test runners still produced case results. The smoke totals and agent errors are excluded from the formal results below.

### Collect a completed round

Keep the plan and raw outputs together. In each upstream per-task run, read the trial in `results.json` under the configured `output_path`. Record its `task_id`, `failure_mode` and Boolean `is_resolved`. In each Harbor trial's `result.json` under the plan's `harbor-results`, record the task identity, `exception_info` and `verifier_result.rewards.reward`. Also retain the Harbor job summary. Normalize upstream IDs to the corresponding plan task IDs. Review exceptions, missing outcomes and repeat attempts against the trial logs before scoring.

For each formal round, check that each side has exactly one graded binary outcome for each of the same ten tasks. Keep the five-task smoke run separate. Each side's round score is its number of resolved tasks divided by ten. For three rounds, report the three raw scores per side, their arithmetic mean and the sample standard deviation divided by the square root of three. Record whether the two observed score ranges overlap. Keep the same units in the README and the results JSON.

### Results

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
| --- | --- | --- | --- | --- | --- | --- |
| Pending | Pending | Resolved rate | — | — | — | — |

Both sides will use the same reviewed tasks and matched settings, with at least two runs per side. The reported scores will use mean ± sample SEM from the raw runs in `parity_experiment.json`, with matching assessed by overlap of the run-score ranges.

#### Round 1 paired run (`mini-swe-agent==2.2.8` + `gemini/gemini-3.8-flash`, pending multi-run completion)

A full ten-task paired Round 1 (20 trials, 1 attempt per side, `offline_prompt_check.py` matched 10/10 UTF-8 SHA-256) completed using built-in `mini-swe-agent==2.2.8` (`agent_class: default`, `cost_limit: 0`) with `gemini/gemini-3.8-flash` on upstream LoopsBench `f44331c` and Harbor `0.27.0` ([per-task ledger](evidence/parity-r1-mini-swe-agent.csv)). Upstream resolved **5/10 (50.0%)** (est. USD 40.94) and Harbor resolved **6/10 (60.0%)** (est. USD 32.18), with **9/10 per-task binary agreement** and identical verifier test case denominators on all ten tasks (285 cases per side). The sole binary difference was `distributed-fs-chfs` (upstream 1/3 vs. Harbor 3/3). Additional rounds await maintainer confirmation of the cohort and model choice before populating `parity_experiment.json`.

For a single upstream oracle comparison, stage the original task with the generated Harbor build context, verifier network policy, CPU limit and memory limit. The helper creates a new directory for each comparison and writes its native LoopsBench run configuration. The upstream harness runs its own oracle and grader with the same ChFS discovery and runner fixes where applicable. Run these commands from the adapters repository root with the pinned LoopsBench checkout and reviewed source directory available.

```bash
export UPSTREAM_CHECKOUT=/absolute/path/to/Loopsbench
export REVIEWED_TASKS_DIR=/absolute/path/to/reviewed-loopsbench-inputs
staging_parent=$(mktemp -d)
uv run --project src/loopsbench python -m loopsbench.verifier_network prepare-upstream \
  --source-task "$REVIEWED_TASKS_DIR/task_mlir_circuit_ir" \
  --harbor-task datasets/loopsbench-reviewed/mlir-circuit-ir \
  --output-dir "$staging_parent/comparison"
DOCKER_BUILDKIT=1 COMPOSE_DOCKER_CLI_BUILD=1 "$UPSTREAM_CHECKOUT/.venv/bin/loopsbench" run \
  -c "$staging_parent/comparison/run.yaml"
```

## Notes & Caveats

- `angr-concolic-execution` and `security-labs` are excluded from task generation. They require vulnerability-trigger generation or attack implementation.
- `django-seg11`, `llvm-alive-verification`, and `typescript-seg01` are excluded because the reference solution fails the same tests in Harbor and the upstream harness.
- `framework-seg04` is excluded after Composer blocked its Laravel requirement on security advisories. `jenkins-seg02` and `jenkins-seg05` are excluded after their Harbor builds failed during Maven archive extraction. All three upstream comparisons ended at the Docker build time bound.
- The adapter removes Dockerfile instructions that copy reference patches into the agent image for upstream tasks `mlir_circuit_ir` and `mlsys_autodiff_pa1`. The reference patches remain in the oracle solution assets. A parity comparison needs the same correction on both sides.
- Harbor snapshots `/workspace` after the agent phase, then restores it in a fresh verifier container from the same image. The archive preserves ignored build outputs, file timestamps, and workspace links. Verifier assets and reward files are created outside the restored workspace. For bundle `c47e13a`, 34 release verifiers run offline and 69 use task-specific host allowlists for dependency installation. Harbor and the upstream comparison helper read the same [policy file](src/loopsbench/verifier_network.toml).
- The grader captures the runner’s combined output over a pipe and publishes both reward formats by atomic replacement after the runner exits. Git setup shares the runner’s timeout. This protects against a competing file left by a completed runner. It does not isolate the grader from a malicious process that stays active with the same privileges.
- The upstream images for `mlir-circuit-ir` and `deep-learning-three-assignments` expose tests to the agent. The MLIR instructions direct the agent to run them. The verifier receives a fresh copy of the grading tests.
- The adapter carries over Compose capabilities where needed. Upstream host networking and custom bridge networks are omitted.
- The Dockerfiles for `navidrome-seg02` and `node-seg03` restore the original cyclic symlinks inside the image. This lets Harbor fingerprint each task directory while preserving its in-container layout.
- The `node-seg03` Dockerfile uses the official Debian security archive for its Bullseye security packages after the original mirror began returning HTTP 404. APT signature verification stays enabled.
- The `db-nanodb` image sets a one-second mtime on the packaged `test_sql.props` resource. Maven copies it to the test classpath with this timestamp, and the Harbor oracle passes all 18 tests.
- The `nodebb-seg05` image supplies Mocha 9.1.3 for the verifier's `npx mocha` command. This version supports the task's Node 14 runtime and keeps the workspace's dependencies intact.
- The `perses-program-reduction` image installs `patch` for the upstream oracle script.
- The `spring-course-mgmt-fullstack` image normalizes epoch-zero Maven resource mtimes so the existing build copies the packaged configuration files.
- `net-os-labs` is excluded from the release. On oahu the upstream `net-os-labs` oracle at `f44331c` and the Harbor 0.27.0 oracle each passed 28 of 30 tests. The named-pipe and unnamed-pipe tests each exceeded their original 120-second limit in both runs, giving the task a score of zero. The upstream control matched the earlier Harbor 0.26.0 run with 4 CPUs, 8 GiB, CPU set 2–5 on NUMA node 0 and public verifier networking. It used the original task Dockerfile and tests. The 0.27.0 verifier ran offline. [Upstream control result](evidence/upstream-net-os-labs.png)
- The two Panda3D images normalize epoch-zero source mtimes because `makepanda` treats those timestamps as missing files. They default to 8 CPUs and limit `makepanda` to 6 threads. During verification, `makepanda` installs the pinned `panda3d-interrogate` wheel from PyPI.
- `compiler-rustlike-rv32` defaults to 16 CPUs. `ns3-network-simulation` and `rdma-ns3-evolution` default to 16 CPUs and 16 GiB. All three complete within their upstream test limits with those allocations. The standard allocation is 4 CPUs and 8 GiB. Explicit `--cpus` and `--memory-mb` values override task defaults.
- In upstream LoopsBench `f44331c`, `MiniSweAgent.perform_task` accepts `timeout_sec` but hardcodes `max_timeout_sec=86400.0` in `TmuxSession.send_keys`, ignoring each task's `max_agent_timeout_sec`. Harbor `0.27.0` enforces the task's configured `[agent].timeout_sec` (e.g., 1800s on `navidrome-seg02`, 2971s on `echarts-seg05`) and still executes the verifier after `AgentTimeoutError`. In Round 1 both tasks failed on both sides (upstream 24/45 and 0/34 vs. Harbor 11/45 and 0/34).

## Installation / Prerequisites

- Python 3.12 or later and `uv` for the adapter package. Run `uv sync` from `src/loopsbench` to install the locked dependencies.
- Harbor CLI `0.27.0` (install with `uv tool install harbor==0.27.0`), Docker Compose, and Docker BuildKit. The generated task configuration uses `version = "1.0"`.
- A running Docker engine, adequate disk space for task images and build caches, and a prepared local directory containing the reviewed upstream task subset.

## Troubleshooting

- **Dataset path missing.** Run the reference config from the adapters repository root and confirm the reviewed output exists at `datasets/loopsbench-reviewed`.
- **Symlink recursion.** Regenerate older outputs for `navidrome-seg02` and `node-seg03` in a new directory so Harbor can fingerprint them with the updated Dockerfiles.
- **Build or verification failure.** Check the Harbor job logs for Docker build errors, dependency installation failures, or verifier timeouts. Record any confirmed upstream failure and its eventual disposition before finalizing the adapted task count.

## Citation

The title and author list below follow the upstream `CITATION.cff`.

```bibtex
@article{li2026loopsbench,
  title = {LoopsBench: From Harness Engineering to Loop Engineering in Coding Agent Evaluation},
  author = {Li, Han and Fang, Zhemin and Feng, Rili and Zhao, Yingqi and Liu, Jiaheng and Gao, Pengfei and Ye, He and Lin, Dayi and Lin, Qingwei and Rajmohan, Saravan and Zhang, Dongmei},
  journal = {arXiv preprint arXiv:2608.00267},
  year = {2026},
  url = {https://arxiv.org/abs/2608.00267}
}
```

## Authors & Contributions

LoopsBench was authored by Han Li, Zhemin Fang, Rili Feng, Yingqi Zhao, Jiaheng Liu, Pengfei Gao, He Ye, Dayi Lin, Qingwei Lin, Saravan Rajmohan, and Dongmei Zhang. Boyuan Zheng contributes the Harbor adapter. [Upstream citation metadata](https://github.com/microsoft/Loopsbench/blob/f44331c/CITATION.cff)
