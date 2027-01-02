# SOL-ExecBench Harbor adapter

## Overview

This adapter converts [NVIDIA SOL-ExecBench](https://github.com/NVIDIA/SOL-ExecBench)
GPU kernel optimization problems into Harbor tasks. Each submission is a
single PyTorch file. A task earns 1 only if NVIDIA's CLI exits successfully
and every expected workload passes. Timing is optional for the reference
implementation. Speedup does not affect the reward.

The proposed **standard split** targets one GPU with about 80 GiB of device
memory. It includes 216 of the 235 upstream tasks and 3,669 of the 3,957
workloads. The [hardware exclusions](#hardware-exclusions) are fixed before
evaluation. Use `--split full` to generate all 235 tasks. Both modes validate
the entire upstream export before selecting tasks.

| Category | Standard tasks | Standard workloads | Upstream tasks |
|---|---:|---:|---:|
| FlashInfer-Bench | 26 | 660 | 26 |
| L1 | 92 | 1,464 | 94 |
| L2 | 80 | 1,267 | 82 |
| Quant | 18 | 278 | 33 |
| **Total** | **216** | **3,669** | **235** |

## What is SOL-ExecBench?

SOL-ExecBench measures correctness and performance of GPU kernels. The
upstream evaluator can run solutions in multiple languages and frameworks.
The adapter currently supports single-file PyTorch submissions.
The [pinned evaluator](https://github.com/NVIDIA/SOL-ExecBench/blob/08f66938bcca823a4406c7b0fc6ce546d3731aa7/src/sol_execbench/driver/templates/eval_driver.py#L226-L239)
blocks `torch.utils.cpp_extension.load` and `load_inline` during Python
evaluation. NVIDIA routes CUDA/C++ submissions through a separate compile
stage. This adapter does not expose that submission format.

- [Pinned NVIDIA evaluator](https://github.com/NVIDIA/SOL-ExecBench/tree/08f66938bcca823a4406c7b0fc6ce546d3731aa7)
- [Pinned NVIDIA dataset](https://huggingface.co/datasets/nvidia/SOL-ExecBench/tree/63699402f003496acc3af4eb534a5304a8ac1ea9) with 235 tasks and 3,957 workloads

**Data license.** Review the [NVIDIA Evaluation Dataset License](https://huggingface.co/datasets/nvidia/SOL-ExecBench/blob/63699402f003496acc3af4eb534a5304a8ac1ea9/LICENSE)
before downloading. Sections 1–3 restrict use to authorized internal AI
evaluation, prohibit training and restrict redistribution of any portion,
including metadata. Generate tasks privately and keep task directories,
model requests, raw logs, artifacts and caches in the authorized environment.
Removing the standalone reference file leaves licensed content in other files.
A host-side model client can transmit instructions even when the task
container has no network. Confirm authorization for any endpoint or third
party involved. The evaluator source has its own Apache-2.0 license.

## Adapter Features

- Validates the upstream Git revision, data fingerprint and argument order before generating any tasks.
- Packages the pinned evaluator source for Docker builds. With a verified local FlashInfer cache, only the verifier receives the required tensors. Otherwise the build downloads the exact tensor files each task needs.
- Shows both positional `run` signatures in the instructions. By default, `run` returns its outputs. To fill preallocated buffers, declare `destination_passing_style = True` at module scope in `solution.py`. Renaming parameters leaves the calling convention unchanged.
- Runs NVIDIA's CLI in a separate verifier and checks the exit status, workload identities and evaluation results.
- Includes tools to audit Harbor oracle runs and to reproduce individual checks locally.

## Generated Task Structure

```
sol_execbench/
├── {task_id}/
│   ├── task.toml                 # Harbor task configuration
│   ├── instruction.md            # Task instructions for the agent
│   ├── environment/              # Container definition
│   │   ├── Dockerfile
│   │   ├── docker-compose.yaml   # GPU device reservations
│   │   └── sol_execbench/        # Bundled benchmark snapshot
│   ├── solution/                 # Reference solution for the oracle agent
│   │   ├── solve.sh              # Copy the reference into the workspace
│   │   └── reference.py          # Original reference implementation
│   └── tests/                    # Test assets and scripts
│       ├── test.sh               # Verifier script
│       ├── verify.py             # Submission packaging and trace checks
│       ├── bench_config.json     # Reference timing option
│       ├── flashinfer-trace/     # Optional verifier-only input tensors
│       ├── task_meta.json        # Problem metadata
│       └── problem/
│           ├── definition.json   # Includes the upstream reference for correctness
│           └── workload.jsonl
```

## Run Evaluation / Harness

Use Harbor with separate verification and network policy support. With Harbor
0.30.0, the task requests one GPU per environment and sets `no-network` on the
environment, agent and verifier. Both containers start with this policy and
keep it through their respective phases. The allowed host lists are empty.
Image builds have separate network requirements. The only submission file is
`/workspace/solution.py`. Directory contents at that path are excluded.

Harbor 0.30.0 normally transfers the agent's entire `/logs/artifacts` directory.
The task replaces that default with an empty filtered copy staged at a separate
host destination. This keeps files already on the agent's bind mount out of
the verifier handoff. The agent's original logs may remain on the host.
Keep the whole trial directory private. Use fresh jobs without extra artifacts.

After [generating the tasks](#usage-create-task-directories) in
`datasets/sol-execbench`, run the following command from the adapter directory
on a Docker host with the NVIDIA Container Toolkit and driver 580 or later.

```bash
harbor run -c sol-execbench.yaml
```

### Reproducing oracle checks

Use the [local-cache instructions](#usage-create-task-directories) to prepare
`/private/tasks`. Run the commands below in a Harbor environment with the
adapter source on the import path. Record the allocated device privately in
`/private/device.json` with a `gpu` field from `torch.cuda.get_device_name()`.
Use the same task directory and job paths for the run and audit.

```bash
umask 077
harbor run -p /private/tasks -a oracle -e docker -n 1 -k 1 --max-retries 0 \
  --jobs-dir /private/jobs --job-name RUN
PYTHONPATH=src python -m sol_execbench.audit_oracle /private/tasks /private/jobs/RUN \
  --device-record /private/device.json
```

The audit expects 216 tasks and 3,669 workloads by default. Set
`--expected-tasks 235` for the full export or `--expected-tasks 194` for
the historical cohort. For these three sizes the audit checks a digest of
task names, definitions and workload UUID counts. For other diagnostic
sizes, `--expected-tasks N` uses the supplied task directory as the inventory.

Missing, duplicate and unfinished attempts or failed workloads prevent an
all-passed result. Each successful trial must retain the exact oracle file,
an empty filtered publish directory and `artifacts/manifest.json`. Preserve
both staged paths until the audit finishes. A matching device label checks
consistency only. Verify network enforcement, native operations, hardware
identity and clock settings separately. If you know the GPU model, you can
specify it directly with `--gpu B200`, for example, in place of `--device-record`.

For a separate host diagnostic on previously generated tasks, set the
[local environment variables](#installation--prerequisites). This method
runs the scripts directly and has no Harbor isolation.

```bash
umask 077
python validate_local_oracle_batch.py /private/tasks --output /private/oracle-results.json
```

## Usage: Create Task Directories

After [local data preparation](#installation--prerequisites), run these commands in
`src/sol-execbench/` on a private filesystem. Prepare one fresh output directory per selection.

```bash
umask 077
uv sync --locked
uv run sol-execbench --benchmark-dir /path/to/SOL-ExecBench/data/benchmark --output-dir datasets/sol-execbench
```

For the full upstream set, choose a separate directory.

```bash
uv run sol-execbench --benchmark-dir /path/to/SOL-ExecBench/data/benchmark \
  --split full --output-dir datasets/sol-execbench-full
```

The generator validates the complete 235-task export before filtering. It checks the Git
revision and tracked source, matches each reference to its definition, and checks a
fingerprint of the parsed definitions, positional orders and workload bytes against
the dataset revision above. If the Hub default branch changes, restore the indicated
revision in a fresh checkout. Generated tasks contain the evaluator and data revisions.

For verifier-only input files, first populate a private cache from [FlashInfer Trace](https://huggingface.co/datasets/flashinfer-ai/flashinfer-trace/tree/4ee6fc905cdef5ef6b941b73ff4a220c92aec470).
Use the Hub CLI in a separate environment with access to this public source.
Run the generator with a fresh output path.

```bash
hf download flashinfer-ai/flashinfer-trace --repo-type dataset \
  --revision 4ee6fc905cdef5ef6b941b73ff4a220c92aec470 \
  --include 'blob/workloads/*' --local-dir /private/trace
uv run sol-execbench --benchmark-dir /path/to/SOL-ExecBench/data/benchmark \
  --flashinfer-trace-dir /private/trace --output-dir /private/tasks
```

The adapter checks the 304 required files against a combined digest of the pinned
LFS hashes before filtering. It copies only the files each of nine tasks requires
into its verifier tests. The agent image contains no dataset download step in this
mode. The other 207 standard tasks need no external tensors. Without a cache the nine
images download explicitly named workload tensors at build time. Neither mode
downloads FlashInfer definitions. Hugging Face clients run offline after the build.
Network enforcement still requires a supported Harbor runtime.

For development, use `--limit 1` or `--task-ids` with local problem IDs. For an
agreed parity subset use `--split parity --parity-ids-file /private/ids.txt` with one
upstream ID or task directory name per line. Use a fresh output directory for each
selection. ID and category filters operate within the chosen split. Parity IDs
must belong to the standard split. Use `--split full` with `--task-ids` to select
an excluded task. The `--historical-subset` flag reproduces the 194-task
selection of the original local experiment.

**Check host memory before launching a run.** CUPTI can retain a large
number of activity records in host RAM. Provision these working limits
before launch. Actual requirements vary by hardware and solution.

| Task group | Host RAM (MiB) | Verifier (s) | CLI evaluation (s) |
|---|---:|---:|---:|
| FlashInfer-Bench 014 | 786432 | 43200 | 43140 |
| Other FlashInfer-Bench tasks | 98304 | 21600 | 21540 |
| Other categories | 65536 | 3600 | 3540 |

Use `--memory-mb` and `--verifier-timeout-sec` to independently override host
RAM and the verifier budget for every selected task. The memory setting applies
to the generated environment and does not increase GPU VRAM.
The adapter reserves 10% of the verifier budget for startup and logging,
with a minimum of one second and a maximum of 60 seconds. Regenerate tasks
to apply any changes. Use the same CLI timeout for direct NVIDIA runs.
A positive `--agent-timeout-sec` sets the agent budget independently.
`--benchmark-reference` enables additional reference timing, which can take over an hour.

Use separate Python environments for this generator and the upstream evaluator.
Both projects install a command named `sol-execbench`.

## Comparison with Original Benchmark (Parity)

We have not run a matched model experiment. The entry in `parity_experiment.json`
records zero evaluated tasks, zero runs and null scores. The table below
reserves both performance columns for matched model runs.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
|---|---|---|---:|---:|---|---|
| Pending | Pending | Binary correctness pass rate (%) | 0 | 0 | Unmeasured | Unmeasured |

### Matched agent runs

Agree on the agent, model version, authorized inference environment, scope
and budget with the maintainers. Verify the oracle on the target Docker host
before running a model.

1. Match the tasks, instructions, GPU, clocks, software, timeouts and timing
   options. Use the same definitions on both sides, including `hf_id: null`
   for the 26 empty FlashInfer IDs. Pass an explicit solution file with the
   selected calling convention to the pinned NVIDIA CLI.
2. Pilot both paths on 5–10 tasks, then run the agreed selection once per
   side before scaling to three runs each. Track timeouts and missing trials
   against the full plan. Resolve infrastructure errors before scoring a round.
   Never substitute an oracle solution for a missing model submission.
3. Report the pass rate for each run, the mean and the standard error of the
   mean (SEM) across runs. Sample SEM requires at least two runs per side.
   Compare the ranges of pass rates across the two paths.

Generate the agreed subset in a fresh directory. Keep its IDs private.

```bash
uv run sol-execbench --benchmark-dir /path/to/SOL-ExecBench/data/benchmark \
  --split parity --parity-ids-file /private/ids.txt --benchmark-reference \
  --flashinfer-trace-dir /private/trace --output-dir /private/parity
```

### Reproducing the two evaluation paths

The model agent, exact endpoint, budget and run count still require agreement.
The following commands describe how to evaluate independent submissions once
that protocol is in place. Keep credentials, reference data and verifier inputs
out of the agent environment. In both runs use the agreed agent installation,
tool settings and prompt bytes. The only task file the upstream-side agent
needs is the generated `instruction.md`.

On the upstream side, pass the independently generated `solution.py` to a
private verifier. Package it in NVIDIA's solution JSON format with entry point
`solution.py::run`, language `pytorch` and the same explicit
`destination_passing_style` flag. In the pinned evaluator environment set
`INPUT` to the normalized definition and workload directory, `CONFIG` to
the matching benchmark config and `LIMIT` to the task's CLI budget in seconds.
Set `CANDIDATE` to that solution JSON and `RUN` to an empty private log directory.
For tensor-backed tasks set `FLASHINFER_TRACE_DIR` to the verified input cache.

```bash
sol-execbench --definition "$INPUT/definition.json" --workload "$INPUT/workload.jsonl" \
  --solution "$CANDIDATE" --config "$CONFIG" --timeout "$LIMIT" --json \
  > "$RUN/benchmark.jsonl" 2> "$RUN/benchmark.stderr"
```

Record the exit status and check every trace against the intended submission
and the complete workload multiset, using the reward rule below. Keep failed
submissions and missing measurements in the attempt log.

On the Harbor side, use a fresh job name for each round. Set `AGENT` and
`MODEL` to the agreed, pinned identifiers. Supply the approved matching agent
configuration and verify its effective settings before running the full split.

```bash
harbor run -p /private/parity -a "$AGENT" -m "$MODEL" -e docker -n 1 -k 1 \
  --max-retries 0 --jobs-dir /private/jobs --job-name "$ROUND"
```

After both runs, use a private JSON manifest with `tasks` (a list of task keys)
and `rounds` (a list of paired `original` and `harbor` maps from key to binary
reward). Use the same task keys in every round.

```bash
uv run python -m sol_execbench.summarize_parity /private/manifest.json
```

The summary rejects incomplete rounds, duplicates and missing outcomes.
Investigate infrastructure errors before producing the manifest.

## Notes & Caveats

### Scoring and limitations

- The binary reward tracks the public NVIDIA CLI. It requires a successful exit and
  a PASSED trace for every expected workload, with matching task, solution and UUID
  counts. Errors during candidate timing can cause the CLI to fail. There is no
  speedup threshold.
- On success, `performance.json` reports coverage and per-task geometric means across
  workloads for candidate latency (ms) and optional reference speedup. Only positive,
  finite measurements count. Each incomplete metric has a null mean, including
  speedup when reference timing is disabled or fails. These diagnostics do not affect
  the reward. The pinned CLI uses CUPTI, 10 warmups, 50 iterations and seed 200.
- The [leaderboard SOL score](https://arxiv.org/html/2603.19173v1#S4.SS5) requires
  optimized scoring baselines and hardware bounds. Timing the public correctness
  reference does not supply these inputs. This adapter makes no leaderboard claim.
- Upstream uses B200 GPUs with SM clocks locked at 1,500 MHz. Select hardware and
  record actual clocks on the host. Upstream's `--lock-clocks` checks an environment
  flag. This image does not use the upstream clock-setting entrypoint.
- Inspect `error.txt`, `benchmark.stderr` and `benchmark.jsonl` in verifier logs.
  The script initializes reward to zero. Harbor-level interruptions may still leave
  a trial without a collected reward.
- The verifier still depends on upstream's execution and trace reporting. Validate
  isolation and GPU availability in the deployment environment before using results.

### Adaptation choices

The upstream CLI accepts kernel submissions. It does not define a model
prompt. The adapter combines each problem description, axes, inputs and outputs
with instructions for the single-file interface and both calling conventions.
Apply the same instructions to both sides of a paired experiment.

The dataset contains 26 empty FlashInfer Hub IDs. The pinned evaluator
rejects the empty string. During export the adapter converts this field to
JSON `null`, leaving the reference, argument order and workload records
unchanged. Apply the same normalization to direct NVIDIA CLI inputs.
The [upstream batch helper](https://github.com/NVIDIA/SOL-ExecBench/blob/08f66938bcca823a4406c7b0fc6ce546d3731aa7/scripts/run_dataset.py#L168-L176)
would replace `stream` even inside longer names. It would change 14 source
files. Two contain the standalone word that triggered the old validation
errors. The pinned CLI accepts the original sources. Supply the unchanged
files explicitly on both sides.

### Hardware exclusions

The generator validates all 235 upstream tasks before applying a fixed set
of exclusions by category and ordinal. The selection is independent of run
results. Failures and timeouts within a split stay in its denominator.

| Upstream category and ordinals | Tasks | Workloads | Reason |
|---|---:|---:|---|
| Quant 008–009, 018–020, 024–033 | 15 | 240 | Native NVFP4 reference operations require a supported GPU. |
| L1 026, 028 and L2 025, 028 | 4 | 48 | These cases may exceed device memory on a single GPU of the proposed size. |

The 19 exclusions account for 288 workloads. The standard split covers 91.91%
of tasks and 92.72% of workloads. These figures describe dataset coverage.
All 26 FlashInfer tasks remain in the standard split. On hardware with native
NVFP4 support and sufficient device memory, use `--split full` to evaluate all
235 tasks with the same verifier.

Check PyTorch's CUDA capability, available memory and native operation
support inside the worker. A device name or scheduler label alone cannot
establish that a reference kernel is supported.

### Docker dependency baseline

The generated image follows [NVIDIA's Dockerfile at 08f66938](https://github.com/NVIDIA/SOL-ExecBench/blob/08f66938bcca823a4406c7b0fc6ce546d3731aa7/docker/Dockerfile).
It uses CUDA 13.1.1 with cuDNN on Ubuntu 24.04, CUTLASS v4.4.1, the native
build toolchain and uv 0.11.26. Both frozen sync steps install all groups.
BuildKit mounts the uv download cache during both steps to keep it out of
the final image.
The final installation replaces Triton with fbtriton 3.7.1 and reinstalls
`nvidia-cutlass-dsl-libs-cu13==4.4.2`. Use the installed CLI directly.
Running `uv sync` again can undo the upstream overrides.

Harbor controls GPU allocation, artifact delivery and phase isolation. The image
omits the upstream host user mapping, debugging tools, sudo rules and clock
entrypoint. Neither the agent nor the verifier needs privileged mode, host IPC
or a bind mount of the benchmark repository. Set and verify any required clock
lock on the authorized host. Regenerate tasks and rebuild images after changes.

The default environment build budget is 3,600 seconds. Cold builds on a slow
host can exceed it. With Harbor 0.30.0, add
`--environment-build-timeout-multiplier 6` to `harbor run` for a six-hour
build budget. This leaves the agent, verifier and NVIDIA CLI limits unchanged.
Record the build setting separately for any paired comparison.

To check a generated image on a GPU Docker host, set `TASK` to one generated
task directory and `SOL_REPO` to the absolute path of the pinned checkout.
These checks mount only the upstream dependency tests and their pytest fixture
into a disposable container. Run the Harbor oracle on the intended split separately.

```bash
docker build -t sol-execbench-deps:08f66938 "$TASK/environment"
docker run --rm --gpus 1 --network none -w /sol-execbench \
  -v "$SOL_REPO/tests/docker:/sol-execbench/tests/docker:ro" \
  -v "$SOL_REPO/tests/conftest.py:/sol-execbench/tests/conftest.py:ro" \
  sol-execbench-deps:08f66938 python -m pytest -n 0 -ra tests/docker/dependencies
```

### Docker builds and network controls

Docker Engine 29.1.3 built and started all ten distinct linux/amd64 image
configurations. With a local FlashInfer cache, all 235 tasks share one image.
Without the cache, nine tasks need additional builds, each with its own
set of tensors. We verified all 304 tensor files after starting the images
offline.

The shared image compiled and linked a CUDA module targeting SM 90
and SM 100 with nvcc 13.1.115, CMake, Ninja, Python headers and CUTLASS.
The NVIDIA CLI displayed its help text, and all 131 upstream CPU tests
passed offline.
These checks covered compilation and CPU behavior only.

Harbor 0.30.0 and 0.32.0 each ran the same two synthetic CPU cases with
Docker Compose 5.0.0 and their own network policy sidecars. Both
containers started with `no-network` and empty allowlists. TCP controls on
each private bridge succeeded while the two restricted containers could not
reach the listeners. The verifier received just `solution.py` and an empty
publish directory. Hidden files, nested content and extra directories stayed
out of the handoff.

With the generated scripts and a stub CLI, a trial with two complete
records earned 1. A trial missing one record earned 0 despite a successful
exit. Both Harbor versions counted both trials without exceptions.

On 0.30.0, five more cases earned 0. They covered missing, unreadable
and malformed submissions, an invalid style flag and a directory in place
of the submission file. A valid submission with an unrelated directory
earned 1. Harbor recorded all six trials without framework exceptions.
These tests used synthetic inputs only.

With Compose 5.8.1, each Harbor release also rendered both phases of all
235 tasks for both input modes. The 940 configurations per version requested
one GPU and `no-network` at startup and during the selected phase. These
configuration checks assumed kernel support and started no containers.

### GPU validation and review status

We ran the full 235-task inventory twice on GPUs using native operations,
once through NVIDIA's CLI in an image built from its original Dockerfile
and once through the Harbor 0.30.0 oracle agent in the generated image.
Both runs used trusted reference implementations with the same inputs
and time limits. They ran as independent jobs on a private OCI backend.
Separate timing checks ran both paths on the same GPU.

The CPU checks above cover Docker Compose networking and file transfer.
A GPU run using Harbor's standard Docker Compose backend is still pending.
We are keeping the task data, logs, timings and oracle scores private
while we confirm what evidence can be shared.

The NVIDIA evaluator imports submissions during verification. Stage
isolation alone does not establish safety for arbitrary untrusted code.
Review this boundary before model evaluation. Keep any compatibility
experiments distinct from native checks and from model runs.

## Installation / Prerequisites

Review the data license and prepare a private checkout. The upstream download
script defaults to the Hub's current revision. The command below pins that
script's data source to the revision verified by this adapter.

```bash
umask 077
git clone https://github.com/NVIDIA/SOL-ExecBench.git
cd SOL-ExecBench
git checkout 08f66938bcca823a4406c7b0fc6ce546d3731aa7
uv run --no-project --with datasets python - <<'PYDATA'
from functools import partial
from scripts import download_solexecbench as upstream
upstream.load_dataset = partial(upstream.load_dataset, revision="63699402f003496acc3af4eb534a5304a8ac1ea9")
upstream.main()
PYDATA
```

- **GPU compatibility.** NVIDIA uses B200 GPUs for the full benchmark. All 15
  NVFP4 references call `torch._scaled_mm` with FP4 tensors. [NVIDIA's cuBLAS guide,
  §3.1.4](https://docs.nvidia.com/cuda/archive/13.0.1/cublas/index.html#narrow-precision-data-types-usage)
  describes the requirements for hardware FP4 support on Blackwell GPUs.
  Check native FP4 support using the pinned runtime before a full run.
  Keep `CUBLAS_STATUS_NOT_SUPPORTED` and `INVALID_REFERENCE` in the
  diagnostic logs and count failed tasks in the planned denominator.
  Compose reserves a GPU by count. Verify the architecture separately.
- Docker installed and running with NVIDIA GPU support (`nvidia-docker` or `--gpus` flag)
- A working [Harbor installation](https://docs.harborframework.com/getting-started/quick-start)
- Python environment for the generator
  ```bash
  uv sync --locked
  ```
- For local oracle diagnostics outside Docker
  - A working SOL-ExecBench installation with GPU access
  - Use the bundled evaluator source or set `HARBOR_SOLEXECBENCH_SRC` to a checkout of the same revision.
  - Set `FLASHINFER_TRACE_DIR` for tasks needing external tensors unless the inputs are already in the verifier tests.
  - Set the following variables to your local paths
    ```bash
    export HARBOR_PYTHON_BIN=/path/to/sol-execbench-env/bin/python
    export HARBOR_SOLEXECBENCH_SRC=/path/to/sol-execbench/src
    export FLASHINFER_TRACE_DIR=/path/to/sol-execbench/data/flashinfer-trace
    ```

### Local checks

From the adapter directory, run `uv run python -m unittest discover -s tests -v`
for CPU regression tests with a stub CLI. Two integration tests require Harbor.
Run the complete suite with Harbor installed. All 38 tests passed with
0.30.0 and again with 0.32.0.

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

Use `harbor run -e docker` for validation on the destination GPU Docker host.

## Troubleshooting

- If the FlashInfer download fails, regenerate with `--flashinfer-trace-dir`
  and a verified local cache.
- If a container cannot access a GPU, check the host's NVIDIA Container
  Toolkit configuration and the Compose reservation.
- For host diagnostics, check `FLASHINFER_TRACE_DIR` and the evaluator CLI
  installed alongside `HARBOR_PYTHON_BIN`. The adapter CLI has the same name.
- Large intermediate tensors can exhaust GPU memory. A successful CLI exit
  with missing records still earns zero. For a trusted reference, replay the
  upstream command privately with `--verbose` and inspect subprocess stderr.
  Report diagnostic reruns separately.

## Citation

Credit the [original SOL-ExecBench paper and its authors](https://arxiv.org/abs/2603.19173).
The [arXiv BibTeX record](https://arxiv.org/bibtex/2603.19173) provides
the full author list for bibliographies.

This abbreviated citation credits the authors collectively.

```bibtex
@misc{solexecbench2026,
  title = {{SOL-ExecBench}: Speed-of-Light Benchmarking for Real-World GPU Kernels Against Hardware Limits},
  author = {{SOL-ExecBench paper authors}},
  year = {2026},
  eprint = {2603.19173},
  archivePrefix = {arXiv},
  primaryClass = {cs.LG},
  url = {https://arxiv.org/abs/2603.19173}
}
```

## Authors & Contributions

The SOL-ExecBench adapter contributors maintain this integration.
The [original benchmark](https://github.com/NVIDIA/SOL-ExecBench) and its evaluator
are maintained upstream. Please file adapter issues and pull requests in the
[Harbor Index adapters repository](https://github.com/harbor-index/adapters).
