## OpticsLab → Harbor Adapter

## Overview

This adapter covers 40 of the 200 OpticsLab Lite200 v3 experiments. It includes
every instance in four labs. The [oracle run](https://github.com/harbor-index/adapters/pull/171)
passed 40/40. Model comparisons are pending.

## What is OpticsLab?

[OpticsLab](https://github.com/qhjqhj00/OpticsLab/tree/ef94a411ea5a34fe22cf9639aee6c8acdbd64bc8)
asks agents to choose measurements under a lab budget and submit physical
estimates with units and uncertainties. The upstream FullCalib verdict determines
the binary reward. The four labs here are Fabry-Pérot (T7, 4), thin films
(T8, 4), crystal phase matching (T10, 16) and Z-scan (T19, 16).

## Adapter Features

The generator checks the upstream archive digest. A separate Docker Compose
service runs the simulator and scorer. The scientist container connects over
a Unix socket via the stdio MCP client and mounts the exchange volume read-only.
The verifier reads the lab's verdict. The first submission stands, even if the
agent submits twice in a turn. Missing submissions score zero.

The host-side [OpticsLabAgent](parity_agent.py) runs the pinned upstream
evaluation loop with a different transport. It loads the brief outside the
conversation, preserves the upstream prompts, tools and instrument budgets,
and exposes only lab tools to the model. Each episode allows 80 turns and
2,400 seconds within Harbor's 3,600-second agent timeout.

## Generated Task Structure

```text
t10-01/
  task.toml       # Registry name, host metadata, MCP and limits
  instruction.md  # Instructions for accessing the lab
  environment/    # Dockerfile, Compose services, bridge and upstream archive
  solution/       # Oracle protocol and solver
  tests/          # Verifier, reward initialization and verdict check
```

## Run Evaluation / Harness

After generating the test set, run from the adapters repository root.
The default job runs the oracle once per task with zero retries.

```bash
harbor run -c src/opticslab/run_opticslab.yaml
harbor run -p datasets/opticslab/t7-01 -a nop
```

## Usage: Create Task Directories

Run these commands from the adapters root in Bash. Start with empty output
directories. The generator accepts `--limit`, `--overwrite` and `--task-ids`.
For offline generation, add `--archive` with the pinned codeload tarball.

```bash
(
  cd src/opticslab || exit 1
  uv run opticslab --output-dir ../../datasets/opticslab
  uv run opticslab --split parity --output-dir ../../datasets/opticslab-paired
  uv run opticslab --split parity --task-ids t7-01 t8-01 t10-01 t19-01 t10-05 \
    --output-dir ../../datasets/opticslab-smoke
)
```

## Comparison with Original Benchmark (Parity)

Proposed protocol, pending team confirmation of scope, model revision,
gateway and budget. No paid episodes have run. The paired split takes every
fourth instance starting with the first in each topic's manifest order.
T7/T8/T10/T19 contribute 1/1/4/4 tasks. Exclude the five smoke tasks per
side from reporting when run as a smoke check. All ten tasks count in each
of three subsequent paired rounds.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|------------------|--------------|------------------------------|----------------------------|
| opticslab-eval@0.3.0 | Pending | FullCalib pass@1 | 0 | 10 proposed | Pending | Pending |

Use a separate host environment for Harbor and the original OpticsLab Python
package. Both the generator and the original package import as `opticslab`.
Run from the repository root with the host environment active.

```bash
git clone https://github.com/qhjqhj00/OpticsLab.git ../OpticsLab-native
git -C ../OpticsLab-native checkout --detach ef94a411ea5a34fe22cf9639aee6c8acdbd64bc8
export PYTHONPATH="$PWD/src/opticslab:$PWD/../OpticsLab-native"
python -m opticslab.cli eval --help
```

After approval, set `MODEL` to the agreed revision and export
`OPTICSLAB_BASE_URL` and `OPTICSLAB_API_KEY` on the host. Prepare one
job per stage. The helper checks the local task set and prints the native
IDs from host metadata. No credentials are written to the job configuration.

```bash
set -eu
stage=smoke
split=smoke
flags=(--smoke)
# For each subsequent round use stage=round1, round2 or round3,
# split=paired and flags=() before generating a fresh job.
job="opticslab-$stage.json"
ids=$(python src/opticslab/parity_config.py "datasets/opticslab-$split" \
  "${MODEL:?set the approved model}" "$job" "${flags[@]}")
python -m opticslab.cli eval --split eval200 --tasks "$ids" --model "$MODEL" \
  --base-url "${OPTICSLAB_BASE_URL:?}" --api-key-env OPTICSLAB_API_KEY \
  --concurrency 3 --timeout 2400 --run-tag "$stage" --runs-dir native-runs
harbor run -c "$job" --job-name "opticslab-$stage"
```

Inspect both sides before advancing. If a command exits early, reconcile
its scheduled tasks before continuing. Save native records, Harbor results,
the generated config and each job's `job.log`. Harbor removes replaced
attempt folders. The config permits one replacement for `ApiError` or
`ApiRateLimitError` only. On either side, replace only a pre-submission
model API failure on the same task, log it and withhold unresolved rounds.
Keep crashes, timeouts and missing submissions as zeros. Never rerun a low score.

For each side divide FullCalib passes by ten per completed round. The
native strict eval200 summary uses 200 as its denominator, so compute
subset scores from individual records. Report the three scores, their
mean ± sample SEM, range overlap and paired MSE. Record the model,
sampling defaults, revisions, environment and retries alongside results.

## Notes & Caveats

The original task ID reveals the simulator seed. Stable topic ordinals
replace IDs in task paths and the bridge filters identifying fields.
The public manifest and prompt constants can still identify some tasks.
Treat shell-enabled runs separately from the MCP-only comparison.
The T10 oracle uses the public lab catalog. The other 16 labs are outside
this subset, so these scores cannot stand in for the full paper benchmark.
## Installation / Prerequisites

Use Python 3.13, uv, Harbor and Docker with Compose. For parity, use a
dedicated host virtual environment with Harbor, NumPy, SciPy and PyYAML
installed. Pin the same versions for all rounds. The simulator runs offline.
Image builds require dependencies or matching Linux CPython 3.13 wheels
supplied via `--wheel-dir`.
## Troubleshooting

- For a module or digest error, check the pinned checkout and host
  `PYTHONPATH`. Keep the generator virtual environment separate.
- If an old dataset contains seed-based names, generate into a fresh directory.
- If the lab fails to start, check Compose support, the health check and
  the shared socket. Keep the crash in the results.
## Citation

```bibtex
@article{qian2026opticslab,
  title   = {OpticsLab: Can LLM Agents Run Laboratory Experiments?},
  author  = {Qian, Hongjin and Gao, Jingsong and Xiong, Lei and Hu, Yuyang and Dong, Guanting and Zhu, Yutao and Dou, Zhicheng and Liu, Zheng},
  journal = {arXiv preprint arXiv:2612.13082},
  year    = {2026}
}
```

## Authors & Contributions

Zehao Li built the Harbor adapter, lab bridge, oracle protocols and parity agent.

## Acknowledgement

The OpticsLab authors provide the lab implementations, prompts, evaluation loop
and scoring rules under the [MIT license](https://github.com/qhjqhj00/OpticsLab/blob/ef94a411ea5a34fe22cf9639aee6c8acdbd64bc8/LICENSE).
