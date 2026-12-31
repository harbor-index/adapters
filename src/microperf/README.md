# MicroPerf-Bench → Harbor Adapter

## Overview

[MicroPerf-Bench](https://github.com/zyzcjnb/microperf) tests whether coding agents can speed up a microservice system that has an injected performance anti-pattern, without changing its API or behavior. The verifier load-tests the agent's version against the degraded and reference versions and scores how much of the gap the agent closed.

- **Paper:** [Benchmarking Coding Agents for System-Level Performance Optimization](https://arxiv.org/abs/2610.29695) (arXiv:2610.29695)
- **Upstream:** [zyzcjnb/microperf](https://github.com/zyzcjnb/microperf) at `89c3088a4561890b11a3fe60fb9d1c2038a4214f` (MIT)
- **Tasks:** 18 of 65 upstream instances: hotel (10) and martian-bank-demo (8)
- **Metric:** MicroPerf score S in [0, 100]; reward = S / 100

## What is MicroPerf-Bench?

MicroPerf-Bench injects anti-patterns (chatty calls, over-split services, hub topologies, shared-database serialization, cache misuse) into seven open-source microservice systems, giving 65 instances. The agent may change code, architecture and topology, but not resource limits, replicas or configuration.

The score uses three mean end-to-end latencies under a fixed workload, each averaged over three runs: L_D (degraded), L_R (reference, `strong-base`) and L_O (agent):

```
S = clamp(100 · (L_D − L_O) / (L_D − L_R), 0, 100)
```

S is 0 if the agent's version fails to build or run, or its error rate exceeds the degraded system's by more than one percentage point.

## Adapter Features

- **Prompt:** both runners render upstream’s `agents/prompt.txt` with `/workspace/system` as the work directory and remove the two section labels.
- **Docker-in-Docker:** the stack runs inside a privileged `main` container (Ubuntu 22.04, Docker, Compose); the agent uses `docker compose` as upstream does.
- **Separate verifier:** the workspace is graded in a fresh container with its own Docker daemon, so nothing the agent left running affects the measurement.
- **Measurement ported from upstream `scripts/benchmark.sh`:** hotel uses wrk2 (4 threads, 100 connections, 60 s at 5,000 req/s); martian uses locust (60 users, 60 s). Degraded, reference and agent versions are each measured three times in one verifier run.
- **Integrity checks:** the load generator always comes from a pristine copy; `tests/compose_guard.py` resolves each version's compose definition once, accepts only allow-listed settings, requires the paths in the resolved definition to be inside the workspace, and the runner uses that checked result for build, up, exec and down; symlinks leaving the workspace fail the version. No upstream version trips these checks.
- **Infrastructure failures are not scored:** an incomplete baseline measurement, or L_D ≤ L_R, gives a verifier error instead of a 0. Failures of the agent's version still score 0.
- **Oracle:** copies upstream's `strong-base` into the workspace.
- **Splits:** `full` (18 tasks) and `parity` (6 tasks).

## Generated Task Structure

```
datasets/microperf/microperf-hotel-c2/
├── task.toml
├── instruction.md
├── environment/          # Dockerfile, docker-compose.yaml, start-dockerd.sh, system/
├── solution/             # solve.sh, reference/ (strong-base)
└── tests/                # test.sh, runners.sh, compose_guard.py, score.py,
                          # task.env, degraded/, reference/
```

## Run Evaluation / Harness

Requires a Docker host that allows privileged containers. If Docker cannot set CPU and memory limits, add `--cpus ignore --memory ignore`. Run one trial at a time: concurrent trials distort latency.

```bash
# Registry (after the dataset is registered)
harbor run -d microperf/microperf
harbor run -d microperf/microperf -a <agent> -m "<model>"

# Job configs
harbor run -c src/microperf/run_microperf.yaml          # oracle, 18 tasks
harbor run -c src/microperf/run_microperf_parity.yaml   # parity config

# Single trial
harbor trial start -p datasets/microperf/microperf-hotel-c2 -a <agent> -m "<model>"
```

Each trial writes per-iteration measurements to `verifier/results.tsv` and latency, error rates, statuses and the scoring reason to `verifier/metrics.json`.

## Usage: Create Task Directories

```bash
cd src/microperf && uv sync
uv run microperf --output-dir ../../datasets/microperf                       # 18 tasks
uv run microperf --output-dir ../../datasets/microperf-parity --split parity # 6 tasks
```

Other flags: `--microperf-root` (existing upstream checkout), `--systems`, `--task-ids`, `--limit`, `--overwrite`.

## Comparison with Original Benchmark (Parity)

Upstream has no agent runner, so the original side uses one added in a fork ([yc8272/microperf@harbor-parity](https://github.com/yc8272/microperf/tree/harbor-parity), Scenario 2). It runs the same agent CLI on upstream's prompt, measures with upstream's `benchmark.sh` and scores with the paper's formula.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| claude-code@2.1.346 | deepseek-v4-1-flash-261214 | mean reward | 3 | 6 (33% of 18) | 0.8813 ± 0.0575 | 0.7897 ± 0.0881 |

**Parity subset:** parity ran on 6 of the 18 tasks (`--split parity`), not the full set: a full run (18 tasks × 3 runs × 2 sides at about 33 minutes per trial) would take about 59 hours on the single parity host. The subset takes four hotel variants (`c2`, `c2s`, `n`, `s`) and two martian variants (`c2`, `nh`), so it covers different injected anti-patterns and both an easier system (hotel, paper average score 60.4) and a harder one (martian, 6.1). Oracle and nop ran on all 18 tasks.

Per-run means: original 0.7746, 0.9716, 0.8977; Harbor 0.7512, 0.9578, 0.6601. The ranges overlap, meeting the matching criterion. The biggest differences were in round 3. Harbor scored 0 on hotel-c2 (compile error) and 0.1561 on hotel-n (limited latency improvement). The original runner scored 1 on both. The SEMs use the four-decimal run means in `parity_experiment.json`.

| Task | Original | Harbor |
|------|---------:|-------:|
| hotel-c2 | 0.9072 | 0.6667 |
| hotel-c2s | 0.9852 | 0.7075 |
| hotel-n | 0.9312 | 0.6915 |
| hotel-s | 0.9660 | 0.8979 |
| martian-c2 | 0.9587 | 1.0000 |
| martian-nh | 0.5394 | 0.7747 |

**Setup:** both sides on one x86-64 host (8 vCPU, 32 GiB), one trial at a time, interleaved per task; 36 trials in 19 h 44 min (2026-12-19/20); no retries. The model `deepseek-v4.1-flash` resolved to `deepseek-v4-1-flash-261214` throughout.

**Oracle / nop on all 18 tasks:** oracle 0.9497, nop 0.0261, no verifier errors. Nine oracle scores were below 1, including hotel-h at 0.7463. See Notes & Caveats for the measured variation.

**Post-review oracle rerun (December 21, 2026, Pacific time).** With project-scoped builds, all 18 tasks completed without verifier exceptions. The mean was 0.9493, with 9 tasks scoring 1.0. The 162 measurement logs showed nine distinct Compose projects per task. This rerun is separate from the published parity experiment. The compose guard became an allow-list after this rerun; the final Compose configuration of all 36 degraded and reference definitions is unchanged by that. The rerun trials, build logs and summaries are in [`oracle-rerun/`](https://huggingface.co/datasets/harbor-index/parity-experiments-1/tree/39bbc2ad6df3d72c71de7245c801dabdf55df66b/adapters/microperf/oracle-rerun) of the parity PR; the published oracle stays in `oracle/`.

### Reproduction

The [published adapter](https://github.com/yc8272/adapters/tree/3c7f39ad887722297d2ea79b6e3fbdf3c22393c0/src/microperf) and [original runner](https://github.com/yc8272/microperf/tree/b668a6ef2a167bb93b423bb41152f27bb1aa0e8a) were at `3c7f39a` and `b668a6e`, respectively. We used [Harbor 0.28.0](https://github.com/harbor-framework/harbor/tree/v0.28.0). Those results predate the project-scoped builds and the tracing header correction. The pinned model ID records the provider’s response to the undated alias.

For the published schedule, start in the adapter checkout with the two pinned revisions in separate directories. Set `ORIGINAL` to the absolute path of the original runner checkout. Export `ANTHROPIC_API_KEY` and `ANTHROPIC_BASE_URL` in your shell. Use an empty output directory. The original runner skips completed trials when the cumulative run count increases.

```bash
set -euo pipefail
out="$PWD/results/parity"
(cd src/microperf && uv run microperf --output-dir ../../datasets/microperf-parity --split parity)
run_harbor() {
  harbor trial start -p "datasets/microperf-parity/microperf-$task" -a claude-code \
    -m anthropic/deepseek-v4.1-flash --agent-kwarg version=2.1.346 \
    --cpus ignore --memory ignore --trials-dir "$out/harbor/$task/run$round"
}
run_original() {
  "$ORIGINAL/harbor_parity/run_parity.sh" --agent claude-code --agent-version 2.1.346 \
    --model deepseek-v4.1-flash --runs "$round" --out "$out/original" "$task"
}
for round in 1 2 3; do
  for task in hotel-c2 hotel-c2s hotel-n hotel-s martian-c2 martian-nh; do
    if (( round == 2 )); then
      run_original
      run_harbor
    else
      run_harbor
      run_original
    fi
  done
done
```

The standalone parity YAML runs only the Harbor side. The loop above reproduces the interleaved task order.

**Links:**
- Adapter PR: https://github.com/harbor-index/adapters/pull/115
- Dataset PR: https://github.com/harbor-framework/harbor-datasets/pull/396
- Parity experiments (Hugging Face): https://huggingface.co/datasets/harbor-index/parity-experiments-1/discussions/19 ([files](https://huggingface.co/datasets/harbor-index/parity-experiments-1/tree/39bbc2ad6df3d72c71de7245c801dabdf55df66b/adapters/microperf)). It holds the published parity, oracle and nop results, plus the post-review oracle rerun in `oracle-rerun/`. The same files remain in the earlier [public mirror](https://huggingface.co/datasets/yingxichen15/microperf-parity-experiments/tree/48dd3d61ffa48064e4aa628239d38818790f522e/adapters/microperf) (commit `48dd3d6`), which was linked from [harborframework/parity-experiments #392](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/392)

## Notes & Caveats

**Upstream bugs fixed (here and in the parity fork):**
- wrk2's workload scripts need luasocket, which upstream doesn't install, so wrk2 silently benchmarks `GET /`. The image installs `lua-socket`, and Lua errors fail the measurement.
- Upstream's `sed` for wrk2's mean latency never matches the padded output and yields NA; the parser now accepts any whitespace.
- martian-bank-demo's `.env` files were never committed (excluded by `.gitignore`), so the stack can't start; the adapter writes them from values in upstream's code.
- Parallel hotel image builds can race; the build is retried once.

**Task preparation and grading**

- Both sides drop the literal `system prompt:` and `user instruction:` lines. The prompt content is otherwise unchanged.
- Both generators restore the original Uber attribution in Hotel’s `tracing/mux.go` using the reference header. This is the only change to the injected source. Both sides preserve upstream comments that can suggest the bottleneck, including per-hotel queries, centralized authorization and split transfers.
- Each measured version uses a fresh Compose project for each iteration. The checked definition drops explicit image names of local builds and explicit network and volume names, so all of them are project-scoped. External dependencies keep their upstream images. A service that names an image built by the injected stack must build it locally. Entire services may still be removed.
- The compose guard uses an allow-list. A submission scores 0 if it adds a setting outside the list (for example `pid`, `network_mode`, `provider`, `privileged` or lifecycle hooks), an external network or volume, or a build context, Dockerfile, bind mount, config or secret file that resolves to a path outside the workspace. The path check covers the resolved definition: `include`, `extends` and `env_file` may read other files as long as the result passes. Bind mounts are always mounted read-only, so a container that needs to write to one must use a named volume instead. Common settings such as `healthcheck`, `ulimits`, `sysctls` and named volumes are accepted. The guard accepts all 36 upstream definitions used here (18 tasks, degraded and reference) and all 36 archived parity submissions.
- An individual build has a 600-second timeout and one retry. Startup has a 300-second timeout. The verifier keeps its overall budget of 5,400 seconds.

**Other deviations from upstream**
- The integrity checks above (pristine load generator, compose guard, symlink check) close ways to change what is measured; they don't affect legitimate code or architecture changes.
- All wrk2 socket errors (including timeouts) count as errors, matching the paper; upstream counts only non-2xx/3xx responses.
- Baselines are measured in every trial, since absolute latency depends on hardware.
- The paper’s functional API tests and manual fairness audit are unavailable. The public harness checks build, execution and error rate. It does not verify response payloads or persisted state. A fast but functionally incorrect implementation can score highly. We keep the same scoring rules on both sides.

**Measurement noise**

The original PR screenshot used an earlier oracle run (0.9949). Hotel reference measurements then reached 4,854–4,915 of the requested 5,000 requests/s, with per-task reference means of 23–253 ms. In the published oracle run (0.9497), reference throughput fell to 2,199–3,556 requests/s. Across all 285 successful Hotel measurements in the published Harbor oracle, nop and parity runs, reference throughput reached 2,199–4,076 requests/s. In this regime, latency closely tracked `30 s × (1 − throughput / 5,000)` (Pearson r = 0.996). The score largely reflects relative throughput under queuing. We lack host telemetry to attribute the shift to a specific cause.

Across the three parity runs, the ratios of mean degraded latency (Harbor / original) were 1.013, 0.956, 1.007, 0.995, 0.896 and 1.167 in table order. Three of six were within ±3%. Martian differed by about −10% and +17%. Harbor measured in nested Docker and the original runner used the host daemon. The comparison does not isolate the impact of that difference. The small reference gaps and score clipping also make exact oracle and nop scores sensitive to timing.

**Limitations:**
- Not yet adapted: media, robot-shop, pitstop, social, spring-petclinic-micro (47 instances).
- Upstream uses unpinned images (e.g. `consul:latest`, untagged `mongo`), so results may change over time.
- Each trial needs about 2.5 GiB RAM and up to 30 GiB disk, and about 25 min of verification.
- Daytona can't run these tasks (4-CPU sandbox limit; tasks need 8).

## Installation / Prerequisites

- x86-64 Linux with Docker allowing privileged containers, and Docker Compose 2.31 or newer (the guard is tested with 2.31 and with 2.40.3, the version in the task image). The original runner also needs `lua-socket` on the host.
- At least 8 vCPUs, 16 GB RAM and 40 GB free disk per concurrent trial.
- [uv](https://docs.astral.sh/uv/) and Harbor 0.24.0 or newer for the separate verifier. Use Harbor 0.28.0 for the supplied `n_samples` configuration and to reproduce the published runs (`uv tool install harbor==0.28.0`).

## Troubleshooting

- **`unable to apply cgroup configuration`:** add `--cpus ignore --memory ignore`.
- **Inner Docker daemon fails to start:** the container isn't privileged; see `/var/log/dockerd.log`.
- **HTTP 429 pulling images:** Docker Hub rate limit; wait or log in.
- **Verifier error, no reward:** a baseline measurement failed; regrade with `harbor trial regrade <trial_dir> -p <task_dir>`.
- **Disk full:** run `docker system prune` between jobs.

## Citation

```bibtex
@misc{zhang2026benchmarkingcodingagentssystemlevel,
      title={Benchmarking Coding Agents for System-Level Performance Optimization},
      author={Yanze Zhang and Maggie Yongqi Guan and Shudong Liu and Qi Hao and Kanye Ye Wang and Meng Qu and Xiaobo Zhou},
      year={2026},
      eprint={2610.29695},
      archivePrefix={arXiv},
      primaryClass={cs.SE},
      url={https://arxiv.org/abs/2610.29695},
}
```

## Authors & Contributions

Adapter developed and maintained by Yingxi Chen (yingxi.chen@outlook.com) for Harbor Index 2.0. MicroPerf-Bench and all its systems, instances, prompts and measurement scripts are by Yanze Zhang, Maggie Yongqi Guan, Shudong Liu, Qi Hao, Kanye Ye Wang, Meng Qu and Xiaobo Zhou.

Issues and contributions: [harbor-index/adapters](https://github.com/harbor-index/adapters).
