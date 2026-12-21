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

- **Prompt:** upstream's `agents/prompt.txt` verbatim, with `{work_dir}` = `/workspace/system`.
- **Docker-in-Docker:** the stack runs inside a privileged `main` container (Ubuntu 22.04, Docker, Compose); the agent uses `docker compose` as upstream does.
- **Separate verifier:** the workspace is graded in a fresh container with its own Docker daemon, so nothing the agent left running affects the measurement.
- **Measurement ported from upstream `scripts/benchmark.sh`:** hotel uses wrk2 (4 threads, 100 connections, 60 s at 5,000 req/s); martian uses locust (60 users, 60 s). Degraded, reference and agent versions are each measured three times in one verifier run.
- **Integrity checks:** the load generator always comes from a pristine copy; `tests/compose_guard.py` rejects compose files that reach outside the workspace or use privileged mode, capabilities, devices or host namespaces; compose files are named with `-f`; symlinks leaving the workspace fail the version. No upstream version trips these checks.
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

Each trial writes `verifier/metrics.json` with every run's latency, throughput, errors, status and the score reason.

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

Per-run means: original 0.7746, 0.9716, 0.8977; Harbor 0.7512, 0.9578, 0.6601. The ranges overlap, meeting the matching criterion. Most of the gap is Harbor round 3, where the agent's hotel-c2 change did not compile (score 0).

| Task | Original | Harbor |
|------|---------:|-------:|
| hotel-c2 | 0.9072 | 0.6667 |
| hotel-c2s | 0.9852 | 0.7075 |
| hotel-n | 0.9312 | 0.6915 |
| hotel-s | 0.9660 | 0.8979 |
| martian-c2 | 0.9587 | 1.0000 |
| martian-nh | 0.5394 | 0.7747 |

**Setup:** both sides on one x86-64 host (8 vCPU, 32 GiB), one trial at a time, interleaved per task; 36 trials in 19 h 44 min (2026-12-19/20); no retries. The model `deepseek-v4.1-flash` resolved to `deepseek-v4-1-flash-261214` throughout.

**Oracle / nop on all 18 tasks:** oracle 0.9497, nop 0.0261, no verifier errors. Both deviate from 1 and 0 only through measurement noise (see Notes & Caveats).

### Reproduction

Harbor side:

```bash
cd src/microperf && uv sync
uv run microperf --output-dir ../../datasets/microperf-parity --split parity --overwrite
cd ../..
# ANTHROPIC_API_KEY and ANTHROPIC_BASE_URL set
harbor run -c src/microperf/run_microperf_parity.yaml --cpus ignore --memory ignore
```

Original side (x86-64 Linux, Docker with privileged containers, `lua-socket`):

```bash
git clone -b harbor-parity https://github.com/yc8272/microperf.git && cd microperf
harbor_parity/run_parity.sh --agent claude-code --agent-version 2.1.346 --model deepseek-v4.1-flash \
  --runs 3 --out results/parity hotel-c2 hotel-c2s hotel-n hotel-s martian-c2 martian-nh
```

**Links:**
- Adapter PR: https://github.com/harbor-index/adapters/pull/115
- Dataset PR: https://github.com/harbor-framework/harbor-datasets/pull/396
- Parity experiments (Hugging Face): https://huggingface.co/datasets/harborframework/parity-experiments/discussions/392. The shared dataset is over Hugging Face's file limit, so the files are in a public mirror pinned at commit `6d6a650`: https://huggingface.co/datasets/yingxichen15/microperf-parity-experiments/tree/6d6a6505636539b3bac60bf47c2876d894ff072f/adapters/microperf

## Notes & Caveats

**Upstream bugs fixed (here and in the parity fork):**
- wrk2's workload scripts need luasocket, which upstream doesn't install, so wrk2 silently benchmarks `GET /`. The image installs `lua-socket`, and Lua errors fail the measurement.
- Upstream's `sed` for wrk2's mean latency never matches the padded output and yields NA; the parser now accepts any whitespace.
- martian-bank-demo's `.env` files were never committed (excluded by `.gitignore`), so the stack can't start; the adapter writes them from values in upstream's code.
- Parallel hotel image builds can race; the build is retried once.

**Deviations from upstream:**
- The integrity checks above (pristine load generator, compose guard, symlink check) close ways to change what is measured; they don't affect legitimate code or architecture changes.
- All wrk2 socket errors (including timeouts) count as errors, matching the paper; upstream counts only non-2xx/3xx responses.
- Baselines are measured in every trial, since absolute latency depends on hardware.
- The paper's functional API tests and manual fairness audit are not public, so only the build/run and error-rate gates apply.

**Measurement noise:** on the 8-vCPU parity host, hotel's reference systems reached only about 2,200–3,600 of the requested 5,000 req/s, so requests queue and latencies are seconds rather than milliseconds. Martian's L_D − L_R gap is only 25–125 ms, so small noise moves scores noticeably. Because scores are clamped, noise pulls the oracle below 1 and the nop above 0. Both parity sides saw the same conditions (their L_D agree within about ±3% on five of six tasks).

**Limitations:**
- Not yet adapted: media, robot-shop, pitstop, social, spring-petclinic-micro (47 instances).
- Upstream uses unpinned images (e.g. `consul:latest`, untagged `mongo`), so results may change over time.
- Each trial needs about 2.5 GiB RAM and up to 30 GiB disk, and about 25 min of verification.
- Daytona can't run these tasks (4-CPU sandbox limit; tasks need 8).

## Installation / Prerequisites

- x86-64 Linux with Docker allowing privileged containers, and Docker Compose v2.
- At least 8 vCPUs, 16 GB RAM and 40 GB free disk per concurrent trial.
- [uv](https://docs.astral.sh/uv/) and Harbor (`uv tool install harbor`; results used 0.28.0).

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
