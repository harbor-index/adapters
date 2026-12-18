# NextUnit-Bench → Harbor Adapter

## Overview

NextUnit-Bench evaluates LLM agents as modelers for prognostics and health management (PHM): given the development
units of one fold, an agent has two hours to deliver an executable predictor, which is then sealed and run offline on
held-out units it never saw. This adapter turns every fold of NextUnit-Bench v1.0 into one Harbor task.

- **Source benchmark**: NextUnit-Bench v1.0 ([JialingRichard/nextunit-bench](https://github.com/JialingRichard/nextunit-bench), commit `e5693a2`, benchmark manifest hash `839412c8…92f5ca`)
- **Paper**: [Moving Generality from Model to Modeler: LLM Agents for PHM on a Deployment-Style Benchmark](https://arxiv.org/abs/2611.25252) (arXiv:2611.25252)
- **Domain**: prognostics and health management; time-series regression, classification and anomaly detection on bearings, batteries, turbofan engines, wind turbines, process plants and more
- **Task count**: 58 tasks (all 58 folds of the 24 datasets; nothing excluded)
- **Reward**: the benchmark's fold score `S = 100·max(0, 1 − E/B)` divided by 100, where `E` is the fold loss and `B` the frozen baseline loss; the benchmark's aggregates S24 and S_noshortcut are computed from a Harbor job by `scripts/nextunit_results.py`

## What is NextUnit-Bench?

NextUnit-Bench (Zhenling Chen, Zhiguo Zeng and Anne Barros; CentraleSupélec, Université Paris-Saclay) asks whether generality in PHM should reside
in a model or in the agent that builds a model for each new machine. It covers 24 public PHM datasets split into 58
folds that hold out units (or, for CWRU, SEU and HSF15, operating conditions). For each fold the agent sees the
task description and physical information (in Chinese, as in the paper), the development units with their labels,
and two compute tools; it must deliver `artifact.py` with `predict(input_directory, output_file)` plus
`resources.json` in `/workspace`. The evaluator then runs the sealed artifact on each hidden unit in a fresh offline
process (stream tasks receive one chunk at a time) and scores it with the task's metric (accuracy, balanced accuracy,
MAE, RMSE, ROC-AUC or average precision). Per fold, `E` is the loss (one minus the metric for score metrics) and
`S = 100·max(0, 1 − E/B)`; S24 averages folds within a dataset, then datasets with equal weight, with a 95% bootstrap
interval over datasets; S_noshortcut leaves out AHU21, THREEW and CARE. The paper reports frontier agents between
S24 ≈ 31 and 43, ahead of AutoML.

## Adapter Features

- **One task per fold, from the benchmark's own definition.** Task names are `nextunit-bench/<dataset>-fold-<k>`
  (e.g. `nextunit-bench/cmapss-fold-1`). The adapter reads `nextunit/benchmark/` from a checkout pinned to v1.0 and
  refuses any other commit or manifest hash.
- **The paper's agent setup, unchanged.** `instruction.md` is the paper's initial prompt byte for byte; `/workspace`
  holds the paper's `task.md`, `info.md` and `development/entity_XXXX/{inputs,labels.csv}`, written by the benchmark's
  `export-dev`, at the paths the original runner used, with write permission removed (upstream mounts them read-only;
commands here run as root, so this is advisory).
- **The paper's compute tools.** Each task declares an MCP server `compute` serving `run_command` and
  `run_light_command` with the upstream tool descriptions and schemas (the upstream `compute_mcp.py` is copied into
  the image verbatim and used for the MCP framing; requests are validated by the upstream rules). Commands run one at
  a time in `/workspace` with the sandbox's environment (no agent credentials), the requested thread count, a fresh
  private HOME and TMPDIR, and cancellation and clean-up as upstream. The server and the upstream file live in
  `/opt/compute-tools`; nothing the adapter adds to the agent's image names the benchmark (the runtime lock is
  installed without its comment lines), which `tests/test_adapter.py` checks for every generated task.
- **Hidden data never enter the agent's container.** The verifier is a Harbor *separate* verifier environment
  (`tests/Dockerfile`): only that image holds the fold's hidden units and labels. Harbor collects the agent's
  `/workspace` (without the development view) as an artifact and hands it to the verifier.
- **The fixed evaluator, called, not re-implemented.** The verifier builds and seals the submission as the original
  runner does (workspace copy, artifact-specification check, the dataset's `info.md` added, file hashes recorded),
  runs `nextunit.eval.evaluator.evaluate` on the hidden units and scores the fold with
  `nextunit.eval.score.score_fold`, exactly as the original runner's deployment phase. The predictor runs in the
  upstream bubblewrap sandbox when the container allows it; otherwise as an unprivileged user that cannot read the
  labels, with the same paths and environment, in a verifier that has no network, and with nothing carried over
  from one hidden unit to the next.
- **No redistributed data.** Both images download the raw files from the routes the benchmark records (official
  source first, the PHMD mirror where it is the only route), check every raw file against the shipped SHA-256 list,
  run the benchmark's converter and verify every prepared file against the shipped checksums before use. A build
  fails rather than produce different data.
- **Exact oracle check.** The oracle is the benchmark's constant predictor delivered as an artifact. Its loss on each
  fold must equal the shipped reference value (`reference_scores.csv`, predictor `constant`) to a relative tolerance of
  1e-12, the benchmark's own self-check criterion; `scripts/nextunit_results.py check-oracle` verifies a whole job.
- **Benchmark-native reporting.** `scripts/nextunit_results.py score JOB_DIR` collects each trial's `E` and status and
  runs the benchmark's scoring to report S per fold, S24 and S_noshortcut with their bootstrap intervals.
- **Runtime variants.** `--runtime-variant cpu` (default) installs the paper's 208-package runtime with the CPU build
  of PyTorch 2.11.0 (same versions; the 19 CUDA-only packages left out); `--runtime-variant cuda` uses the upstream lock
  verbatim for GPU hosts.

## Generated Task Structure

```
datasets/nextunit-bench/
├── cmapss-fold-1/
│   ├── task.toml                      # agent: 2 h, 4 CPUs, 8 GiB, public network; verifier: separate, no network
│   ├── instruction.md                 # the paper's initial prompt
│   ├── environment/                   # agent image
│   │   ├── Dockerfile                 # runtime + /workspace/{task.md,info.md,development/}
│   │   ├── tools/compute_mcp_local.py   # run_command / run_light_command (MCP server "compute")
│   │   ├── tools/relink_workspace.py    # collect hook: absolute links into /workspace made relative
│   │   ├── runtime.lock               # the predictors' runtime (paper lock, CPU PyTorch by default)
│   │   └── tools.lock                 # the converters' environment (runtime + runtime/tools.lock)
│   ├── solution/
│   │   ├── solve.sh                   # oracle: the benchmark's constant predictor as an artifact
│   │   └── constant_artifact.py       # upstream nextunit/selfcheck/constant_artifact/artifact.py
│   └── tests/                         # verifier image (Harbor separate verifier)
│       ├── Dockerfile                 # runtime + pinned evaluator + this fold's hidden units
│       ├── test.sh
│       ├── evaluate_submission.py     # submission, seal, evaluate, score (calls the pinned NextUnit-Bench code)
│       ├── runtime.lock
│       └── tools.lock
└── ...                                # 58 task directories
```

Adapter code layout:

```
src/nextunit-bench/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── parity_task_ids.txt                # the parity subset (--split parity)
├── pyproject.toml
├── run_nextunit-bench.yaml            # oracle by default; parity and other agents commented
├── scripts/nextunit_results.py        # S24 / S_noshortcut from a job; exact oracle check
├── tests/test_adapter.py              # checks of the generated task set and the results script
└── src/nextunit_bench/
    ├── adapter.py
    ├── main.py
    └── task-template/
        ├── task.toml
        ├── common_stages.Dockerfile   # stages shared by the agent and verifier images
        ├── instruction.md             # {{INITIAL_PROMPT}}: the paper's prompt, inserted verbatim
        ├── environment/{Dockerfile,tools/compute_mcp_local.py,tools/relink_workspace.py}
        ├── solution/solve.sh
        └── tests/{Dockerfile,test.sh,evaluate_submission.py}
```

## Run Evaluation / Harness

### Running with Datasets Registry

```bash
# Oracle (the constant predictor); then check every fold against the shipped reference
harbor run -d nextunit-bench/nextunit-bench
python src/nextunit-bench/scripts/nextunit_results.py check-oracle jobs/<job>

# An agent and model; then the benchmark's aggregates
harbor run -d nextunit-bench/nextunit-bench -a <agent_name> -m "<model_name>"
uv run --with numpy python src/nextunit-bench/scripts/nextunit_results.py score jobs/<job>
```

### Using Job Configurations

```bash
# From the adapters repository root; oracle by default, parity agent configuration commented in the file
harbor run -c src/nextunit-bench/run_nextunit-bench.yaml
harbor run -p datasets/nextunit-bench -a <agent_name> -m "<model_name>"
```

### Running Individual Trials

```bash
harbor trial start -p datasets/nextunit-bench/cmapss-fold-1                       # oracle
harbor trial start -p datasets/nextunit-bench/cmapss-fold-1 -a <agent_name> -m "<model_name>"
```

Each trial's `verifier/metrics.json` holds `E`, `B`, `S`, `D`, the status, any error, the sandbox mode and timings;
`verifier/reward.json` holds `{"reward": S/100}`.

## Usage: Create Task Directories

```bash
cd src/nextunit-bench
uv run nextunit-bench --output-dir ../../datasets/nextunit-bench                 # all 58 folds
uv run nextunit-bench --output-dir ../../datasets/nextunit-bench --split parity  # the 10 parity folds
uv run nextunit-bench --task-ids cmapss-fold-1 cwru-fold-2 --overwrite
uv run nextunit-bench --datasets CMAPSS CWRU --limit 3
uv run nextunit-bench --runtime-variant cuda                                     # exact upstream lock, GPU hosts
uv run nextunit-bench --nextunit-repo /path/to/nextunit-bench                    # use a local v1.0 checkout
```

The adapter clones NextUnit-Bench into a temporary cache at the pinned commit unless `--nextunit-repo` is given.

## Comparison with Original Benchmark (Parity)

Parity has not been run yet; agents, model and number of runs will be agreed with the Harbor team before any run.
The table will report `S24`-style fold means over the parity subset (S per fold, mean ± sample SEM over runs).

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| opencode@1.19.0 (paper harness) | pending | mean fold S (parity subset) | pending | 10 (17.2%) | pending | pending |

**Plan.** The parity subset (`parity_task_ids.txt`, 10 folds of 10 datasets: batch and stream tasks, accuracy, balanced
accuracy, MAE, RMSE and average precision, and SCANIA's auxiliary data) runs on both sides with the same agent, model
and settings. The original side uses the upstream runner (`python -m nextunit.runner run`, OpenCode 1.19.0, own tools
denied, compute tools via the broker, `"pool": {"cpus": 4, "memory_gb": 8, "gpus": 0}` to match the Harbor container).
The Harbor side uses stock Harbor OpenCode 1.19.0 with the commented block in `run_nextunit-bench.yaml`, which
reproduces the runner's OpenCode configuration (`Backend.config`) field for field: the same model registration and
`max` reasoning variant, own tools and skills denied, `compute_*` allowed, and the same MCP timeout. The
`--dangerously-skip-permissions` flag Harbor passes approves only `ask` rules, so the `deny` rules hold.

**Oracle.** The oracle is the benchmark's constant predictor, so its reward is the constant's `S / 100` (mostly 0),
not 1.0; the check is that its loss `E` equals the shipped reference (`reference_scores.csv`, predictor `constant`) to
a relative tolerance of 1e-12 on every fold (`scripts/nextunit_results.py check-oracle`).

- *Current code, Harbor 0.28.0, local Docker (arm64):* exact on **30 folds of 12 datasets** (all folds of AHU21,
  BACKBLAZE, CALCE, CMAPSS, CWRU, HSF15, IMS, NB1, PHME20, PRONOSTIA, SCANIA and SEU), 0 trial exceptions, and every
  trial's task digest equals the dataset manifest.
- *Earlier revision (2026-12-15):* also exact on all folds of CARE, NB14, PHM10 and THREEW (12 folds). Later changes
  touch only the agent image (tool paths, comment lines of the runtime lock) and `[task].authors`; the data stages,
  verifier image and evaluator are unchanged. These folds were not re-run for lack of local disk space.
- *CFRP (3 folds) does not build:* the upstream `NASA_2_Composites.zip` no longer matches the size and SHA-256 that
  NextUnit-Bench records, so the benchmark's fetch step rejects it before any task code runs (re-checked 2026-12-17).
- *Not run locally (13 folds of 7 datasets):* TEP's converter needs about 15.4 GiB of memory; MATR, MATWI, MIMII DUE,
  NCMAPSS, PUBD16 and XJTU-SY need 5-18 GB downloads and up to 17 GB of prepared data per image.

Controls on CMAPSS fold 1 and NB1 fold 1: the `nop` agent scores `NO_VALID_SUBMISSION` (reward 0) on both, and an
empty submission (empty `artifact.py`, `{}` resources) scores `DEPLOYMENT_EVALUATION_FAILED` (reward 0) on both.

Reproduction:

```bash
# Harbor side
uv run --project src/nextunit-bench nextunit-bench --split parity --output-dir datasets/nextunit-bench-parity
harbor run -c src/nextunit-bench/run_nextunit-bench.yaml -p datasets/nextunit-bench-parity   # with the opencode block
uv run --with numpy python src/nextunit-bench/scripts/nextunit_results.py score jobs/<job>

# Original side (NextUnit-Bench v1.0 checkout, data built per FIELD_MANUAL.md chapter 1)
python -m nextunit.runner run --config RUN.json --dataset CMAPSS --fold 1   # one line per parity fold
python -m nextunit.runner score --config RUN.json
```

## Notes & Caveats

- **Data licences.** The datasets keep their original licences (see upstream `docs/datasets.md`); Paderborn (PUBD16)
  and MIMII DUE are non-commercial, MATWI, CARE and MIMII DUE share-alike. Images download the data at build time;
  pushing built images to a public registry redistributes the data. Where the PHMD mirror is used (PHME20, PHM10,
  CALCE, and the manual-route datasets PUBD16, XJTU-SY, IMS), cite the original publisher and PHMD (upstream
  FIELD_MANUAL.md 1.4).
- **Build resources.** Images are built per fold. Downloads range from 12 MB (CMAPSS) to about 16 GB (NCMAPSS); TEP's
  converter peaks at 15.4 GiB of memory; prepared data reach 17.7 GB (MATWI). The development view in the agent image
  and the hidden units in the verifier image together hold one dataset's prepared data. Folds of one dataset share all
  build layers up to the fold-specific step.
- **Deviations from the original runner, and why.**
  - *No GPU.* The default runtime uses CPU PyTorch and tasks request no GPU; the paper's pool had one GPU. The tool
    descriptions still offer a GPU, as in the paper's own `"gpus": 0` configuration. Use `--runtime-variant cuda` and
    add GPUs to `task.toml` to restore it.
  - *Compute isolation.* The original broker runs every command in its own bubblewrap sandbox under systemd cgroup
    limits; here commands share the agent's container and file system (a file written to a literal `/tmp` path
    survives the command; HOME and TMPDIR are fresh per command, as upstream). Per-command CPU and memory caps use
    cgroup v2 when the container allows it; Docker usually does not, and then commands are pinned to the requested
    number of cores and memory is bounded only by the container's 8 GiB. When a command ends, times out or is
    cancelled, every process it started is killed: the server is a child subreaper, so processes that daemonize,
    change session or clear their environment are found too, as the original broker's cgroup kill does.
  - *Budget clock.* The original two hours exclude time spent queueing for shared compute and resume after provider
    stalls (at most twice); a Harbor trial has its own container, so the agent timeout is a plain 7,200 s. Upstream
    a trajectory that runs out of time fails (DEVELOPMENT_WALL_TIMEOUT, S = 0); Harbor still scores the workspace it
    collects. Harbor's mean reward therefore includes timed-out trials, while `scripts/nextunit_results.py score`
    counts them as failed, as upstream (`--keep-timed-out` keeps Harbor's scores).
  - *Repair loop.* When an agent ended its turn, the original runner smoke-checked the workspace on the first
    development unit and returned failures to the agent while budget remained. Harbor runs the agent once and scores
    what it leaves: an invalid submission scores S = 0, as a trajectory that never passed the smoke check does
    upstream, and a submission that would fail the smoke check but runs on the hidden units is scored.
  - *Predictor sandbox.* Container runtimes usually forbid the namespaces bubblewrap needs; the verifier then runs the
    predictor as an unprivileged user with the sandbox's paths and environment. `metrics.json` records which mode ran.
    The verifier container has no network from start-up, `/logs/verifier` is closed to the predictor user, and files
    there that the verifier did not write are deleted before the reward is written. Before each hidden unit (a fresh
    sandbox upstream), every process of the predictor user is killed, its files in `/tmp`, `/var/tmp` and `/dev/shm`
    are deleted, the previous unit's paths are closed, and the sealed artifact is root-owned and not writable. Since
    the predictor is not the files' owner here, the submission is made readable by all users (owner-only modes from
    `mkstemp` would otherwise fail). The predictor shares the verifier's 8 GiB with the evaluator.
  - *Artifact-caused evaluator errors.* An exception that the artifact provokes inside the evaluator and that the
    original runner does not catch (e.g. malformed worker output) would stop the original run without a score; here
    it scores S = 0 with `uncaught_upstream` set in `metrics.json`, so that Harbor does not drop the trial.
  - *Submission links.* The original runner rewrites absolute links into the workspace as relative ones when it copies
    the submission; Harbor's artifact transfer drops absolute links, so a `[[verifier.collect]]` hook does the same
    rewrite in the agent's container before collection. Links that point outside the workspace, which the artifact
    specification rejects upstream, are dropped by Harbor's transfer instead.
- **Internet during development.** As upstream (KNOWN_ISSUES.md D3, FIELD_MANUAL.md 3.4), the agent's container has
  public network access so that it can install packages and read documentation. The datasets and the benchmark
  repository are public, and upstream forbids using them (extra samples, labels, splits) by a rule stated in `task.md`,
  not by a filter; the same holds here. Deployment is offline: the verifier container has no network. Agents
  recognize most datasets from the task documentation (D4). Every command the agent runs through the compute tools is
  logged by the compute server under `/logs/agent/compute/`, which Harbor keeps with the trial.
- **Known benchmark properties** (upstream KNOWN_ISSUES.md): AHU21, THREEW and CARE carry shortcuts kept on purpose
  (always report S_noshortcut beside S24); on some folds `B` is weaker than a constant (a constant scores S24 = 3.9);
  the paper's own GPU-trained CNN half of `B` is frozen, never recomputed.
- **Reward aggregation.** Harbor's mean reward is the mean of S/100 over the trials run; the benchmark's S24 weights
  datasets equally, so use `scripts/nextunit_results.py score` for the benchmark's number.

## Installation / Prerequisites

- Docker, and Harbor (`uv tool install harbor`) at a version with separate verifier environments and task-level MCP
  servers (developed with Harbor 0.28.0).
- Python 3.11+ and `uv` for the adapter.
- Disk for the images of the folds you run (see Build resources); 20 GiB of memory to build TEP.
- API keys for the agent's model.

## Troubleshooting

- *A build stops at `verify-raw` or `verify`.* A download differs from the recorded hash or a route has moved. The
  build deliberately fails; re-run later, or report the route upstream. Never edit raw or prepared files.
- *A build is slow.* Some official servers are slow (HSF15 from UCI ran at about 10 kB/s upstream); raise
  `--environment-build-timeout-multiplier`.
- *`metrics.json` has no `S` and the trial errored.* An infrastructure error in the verifier (not a failed fold); its
  `traceback` field says where.
- *The oracle check reports a mismatch.* Check `sandbox` and the `evaluator.error` field of that fold's
  `metrics.json`; a mismatch means the adaptation changed the data or the evaluation.

## Citation

```bibtex
@article{chen2026nextunit,
  title   = {Moving Generality from Model to Modeler: LLM Agents for PHM on a Deployment-Style Benchmark},
  author  = {Chen, Zhenling and Zeng, Zhiguo and Barros, Anne},
  journal = {arXiv preprint arXiv:2611.25252},
  year    = {2026}
}
```

Cite the original datasets as listed in upstream `docs/datasets.md` and `docs/datasets.bib`.

## Authors & Contributions

This adapter is developed and maintained by [Yuyao Wang](mailto:yuyaow@bu.edu).

Issues and contributions: open an issue or pull request in [harbor-index/adapters](https://github.com/harbor-index/adapters).
