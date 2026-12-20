# EmbodiedLab → Harbor Adapter

## Overview

This adapter converts [EmbodiedLab](https://github.com/HexaFuture/EmbodiedLab) 0.2.1 into Harbor tasks. In each task
a robot agent runs its own experiment in a physics-based laboratory (NVIDIA Isaac Sim) to determine a quantity it
cannot look up: it operates a Franka arm through a Python API, reads the instruments through three cameras and
submits a value with the evidence it recorded.

- **Adapted:** 35 tasks, one per experiment, at interface level T0 (raw control), on one public dev instance each.
  30 are determination experiments (a hidden quantity within a tolerance) and 5 are optimization experiments (the
  best result the apparatus allows).
- **Scope:** all 35 experiments of the benchmark. Interface level T1 is not adapted.
- **Reward:** 1 when the EmbodiedLab evaluator marks the task completed, else 0, so the mean reward is the success
  rate, the benchmark's headline metric. The verifier also writes the process score (0 to 1) to `details.json`.
- **Hardware:** one RTX-class GPU with 24 GB per trial (Isaac Sim renders with RT cores).

## What is EmbodiedLab?

EmbodiedLab ([paper](https://arxiv.org/abs/2610.35385)) benchmarks embodied agents that *act to know*: the agent
gets an objective and the apparatus, with no method, changes the state of a physical system, observes the feedback
and keeps exploring until it knows what the objective asks. It has 35 quantitative science experiments in mechanics,
circuits, optics, thermal physics and chemistry. The hidden parameters are drawn per instance, so the agent has to
measure them, and the result can be scored exactly.

A run succeeds only if all of the following hold: the result is within the tolerance the instruments allow (0.2% to 5%
for most quantities), it is grounded in readings recorded during the episode, and the bench is left in the state the
task card requires. On an optimization experiment the first condition becomes a distance from the best result the
apparatus allows. All of this is computed offline from what the environment recorded; the agent's own words are never
used.

## Adapter Features

- **One container per trial, with the GPU in it.** The task image holds Isaac Sim, the EmbodiedLab environment daemon
  and benches, and a small tool gateway. The agent runs as an unprivileged user (`[agent].user = "agent"`).
- **The agent works through the public interface.** The environment daemon listens on a Unix socket only root can
  open; the gateway forwards the three public routes of the EmbodiedLab API (list tools, call a tool, poll an
  operation) on `127.0.0.1:18731`. The instance record, the task settings, the evidence directory, and the benches,
  scenes and environment SDK of the lab image are readable by root only. The agent's workspace is rendered by the
  gateway at start, as the original trial runner renders it: `README.md`, `task_card.md`, `task_spec.json`,
  `tools.json` and the standard-library client `embodiedlab_api`.
- **Starts without an entrypoint.** Cloud sandboxes do not run image entrypoints, so the environment healthcheck
  (`/opt/el-harbor/up.sh`, run as root before the agent is set up) starts the daemon and the gateway on its first call
  and passes once the workspace is ready.
- **Scoring in a separate verifier.** A `[[verifier.collect]]` step asks the simulator to seal the episode's
  evidence; the evidence travels as an artifact to the verifier container, which holds the instance record and runs
  the unchanged EmbodiedLab offline evaluator without network. Reference optima that the evaluator would otherwise
  compute while scoring (the active filter, the vibration absorber and the truss bridge) are computed when the task
  is generated and shipped with the verifier.
- **Oracle from recorded runs.** `solution/` replays a recorded successful T0 run of the same instance through the
  public API, call for call; only the episode id inside state and evidence ids is rewritten. The 35 recorded runs
  are published as `embodiedlab-oracle-0.2.1.tar`, a release asset of
  [EmbodiedLab v0.2.1](https://github.com/HexaFuture/EmbodiedLab/releases/tag/v0.2.1). The adapter downloads it and
  checks its SHA-256 against `oracle.json` (`--oracle-bundle` takes a local copy or another link, `--no-oracle`
  skips it); `solution/` is not copied into the agent's environment.
- **Timeouts from the benchmark.** The agent timeout is the experiment's wall-clock limit (2 to 8 hours for the
  determination experiments, 11.5 to 63.5 hours for the five optimization experiments); the simulated-time budget is
  enforced inside the simulator, as in the original.

## Generated Task Structure

```
embodiedlab/
├── hooke-k/
│   ├── task.toml              # metadata, the shared image, one GPU, healthcheck, agent user, timeouts
│   ├── instruction.md         # the original agent prompt (the task itself is in the rendered task_card.md)
│   ├── environment/
│   │   └── Dockerfile         # names the shared image
│   ├── solution/
│   │   ├── solve.sh           # oracle entry point
│   │   ├── replay.py
│   │   └── calls.jsonl.xz     # the recorded successful run of this instance
│   └── tests/
│       ├── test.sh            # writes /logs/verifier/reward.txt
│       ├── score.py           # runs the EmbodiedLab offline evaluator on the sealed evidence
│       ├── Dockerfile         # the verifier image
│       ├── docker-compose.yaml  # the verifier gets no network
│       └── el/                # evaluator packages, the instance record, reference optima where needed
├── pendulum-g/
└── ...
```

The tasks use the published shared image `ghcr.io/hexafuture/embodiedlab-harbor:0.2.1`, pinned by digest. The
adapter also writes the image's build context to `<output-dir>-image/`, with the instance record and settings of every
task, for building the image yourself (`--image <tag>`, then `scripts/build_image.sh`).

Adapter code:

```
src/embodiedlab/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_embodiedlab.yaml
├── scripts/build_image.sh
├── scripts/test_generation.py    # interrupted task generation and retries
├── scripts/test_run_original.sh  # original agent launch and exit handling
├── scripts/test_verifier.sh      # episode status and process scoring
└── src/embodiedlab/
    ├── adapter.py
    ├── main.py
    ├── oracle.json            # oracle index: dev seed, call count and checksum of each recorded run
    ├── image/                 # the shared image: Dockerfile, start script, gateway, workspace renderer
    └── task-template/
```

## Run Evaluation / Harness

From the registry (after publication):

```bash
harbor run -d embodiedlab/embodiedlab -a <agent> -m <model>
harbor run -d embodiedlab/embodiedlab-parity@parity -a <agent> -m <model>
```

From locally generated tasks (see Usage), from the adapters repository root:

```bash
# oracle (default in the config)
harbor run -c src/embodiedlab/run_embodiedlab.yaml

# an agent on the local dataset
harbor run -p datasets/embodiedlab -e docker -n 1 -a <agent> -m <model>

# one task
harbor run -p datasets/embodiedlab/hooke-k -e docker -a oracle

# Daytona (GPU sandboxes, untested)
harbor run -p datasets/embodiedlab -e daytona -a <agent> -m <model>
```

Run one trial per GPU. The published tasks require a runner that supports an agent-phase network allowlist.
For Docker, check that the host kernel supports the nftables rules used by Harbor's egress control.

### Oracle Results

The 35 recorded oracle trials used Harbor 0.26.0 on local RTX 4090s. A Compose override assigned the GPU and
subnet for each trial. The runs used local images before the GHCR permissions update and verifier fixes.

| Agent | Tasks | Mean reward |
|-------|-------|-------------|
| oracle | 35 | 1.0 (35/35) |

The oracle trial of each task (config, result, log, verifier output) and `summary.json` are at
[Leo-Zheng/embodiedlab-parity-experiments@43f60aa](https://huggingface.co/datasets/Leo-Zheng/embodiedlab-parity-experiments/tree/43f60aae176eaf9384485c393b76002494d2286f/adapters/embodiedlab/oracle).

## Usage: Create Task Directories

```bash
cd src/embodiedlab
uv sync

# all 35 tasks with their oracle replays (clones EmbodiedLab v0.2.1, downloads the oracle bundle)
uv run embodiedlab --output-dir ../../datasets/embodiedlab

# the same from a local copy of the bundle, or without the oracle replays
uv run embodiedlab --output-dir ../../datasets/embodiedlab --oracle-bundle /path/to/embodiedlab-oracle-0.2.1.tar
uv run embodiedlab --output-dir ../../datasets/embodiedlab --no-oracle

# the parity subset
uv run embodiedlab --split parity --output-dir ../../datasets/embodiedlab-parity

# selected tasks, from a local checkout and a local copy of the oracle runs
uv run embodiedlab --output-dir ../../datasets/embodiedlab --task-ids hooke-k pendulum-g \
  --source-dir /path/to/EmbodiedLab --oracle-dir /path/to/oracle --overwrite

# original runner with stubbed Docker and trial commands
scripts/test_run_original.sh

# interrupted task generation, using a local v0.2.1 checkout and a stubbed reference computation
uv run python scripts/test_generation.py /path/to/EmbodiedLab

# regression test of the verifier on synthetic captures (builds one task's verifier image; no GPU)
scripts/test_verifier.sh ../../datasets/embodiedlab/pendulum-g

# your own build of the shared image, if you change the image or the adapter (needs the lab image
# embodiedlab/lab:0.2.1 built from the EmbodiedLab checkout); generate the tasks with --image <tag> first
scripts/build_image.sh ../../datasets/embodiedlab-image <tag>
```

Options: `--limit N`, `--overwrite`, `--task-ids` (task names or experiment ids), `--split full|parity`,
`--source-dir`, `--oracle-bundle`, `--oracle-dir`, `--no-oracle`, `--image` (the image reference written into the
tasks; default the published image), `--image-context`, `--cache-dir`.

The generator builds each task in a temporary directory and moves it into place when complete. After an
interruption, rerun the same command. If an older run left a task with a missing or invalid reference cache,
rerun with the same options and select just that task, for example `--task-ids active-filter --overwrite`.

## Comparison with Original Benchmark (Parity)

The parity subset (`--split parity`) has 4 of the 35 experiments: `rod_expansion`, `pendulum_g`, `coupled_modes` and
`airtrack_collision`, the determination experiments that models solve most often in our T0 evaluation, including
lower-cost models. Both sides therefore score well above zero, and any difference the adapter introduced would show.

Both sides ran Claude Code 2.1.296 with DeepSeek-V4.1-Flash-1017, three runs per side. A run is one trial of each of
the four tasks, on the same dev instance, with the experiment's own wall-clock limit; its score is the success rate
over the four tasks. Claude Code got the same command-line flags on both sides: `--permission-mode=bypassPermissions`,
`--disallowedTools WebSearch,WebFetch,AskUserQuestion,EnterPlanMode,ExitPlanMode`, `--output-format=stream-json`,
`--verbose` and `--print`. Both sides requested the model as `deepseek-v4-flash`, the model id under which the
endpoint serves DeepSeek-V4.1-Flash-1017. Both had Python with NumPy, SciPy, Pillow and OpenCV, at different versions:
NumPy 2.2.6, SciPy 1.18.1, OpenCV 5.0.0 on the original side (`parity/Dockerfile.agent`), NumPy 1.26.4, SciPy 1.15.3,
OpenCV 4.10.0 in the Harbor task image. The agent uses them for its own analysis only; the simulator, the evaluator
and the scoring do not depend on them. On the Harbor side Claude Code 2.1.296 was installed in the task image, and
each trial ran with a compose override that assigned its GPU and network subnet, so that several trials could run on
one host.

The original container used host networking. The Harbor runs used Docker networking on a host that could
not enforce the agent allowlist. The local task copies omitted `network_mode` and `allowed_hosts` for those runs.
The published tasks retain the allowlist. Both agents had WebSearch and WebFetch disabled.

The three repetitions ran concurrently on both sides. Run numbers group trials by start order within each
Harbor task. The four tasks each have three scored attempts per side, including timeouts.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| claude-code@2.1.296 | DeepSeek-V4.1-Flash-1017 | Success rate (%) | 3 | 4 of 35 (11.4%) | 66.67 ± 22.05 | 58.33 ± 8.33 |

Per-run scores: original 75, 100, 25; Harbor 75, 50, 50. Per task (successful trials out of 3):

| Task | Original | Harbor |
|------|----------|--------|
| `rod_expansion` | 1/3 | 1/3 |
| `pendulum_g` | 2/3 | 2/3 |
| `coupled_modes` | 3/3 | 2/3 |
| `airtrack_collision` | 2/3 | 2/3 |

Every Harbor run scores within the range of the original runs, and per task the two sides differ by at most one of
three trials: on these four tasks the Harbor results are consistent with the original benchmark. The subset was
chosen for its success rates, so it does not cover the optimization experiments. Both sides ran on an 8 × RTX 4090
server with local Docker. See the [adapter PR](https://github.com/harbor-index/adapters/pull/36),
[dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/335) and the trial records in
[harborframework/parity-experiments#340](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/340),
files at [Leo-Zheng/embodiedlab-parity-experiments@43f60aa](https://huggingface.co/datasets/Leo-Zheng/embodiedlab-parity-experiments/tree/43f60aae176eaf9384485c393b76002494d2286f/adapters/embodiedlab).

For both commands, start at the adapters repository root and export `ANTHROPIC_BASE_URL` and
`ANTHROPIC_AUTH_TOKEN` for an Anthropic-compatible endpoint serving `deepseek-v4-flash`.

Original side (EmbodiedLab 0.2.1, tag `v0.2.1` = commit `953201a`)

```bash
adapter="$PWD/src/embodiedlab"
git clone --branch v0.2.1 https://github.com/HexaFuture/EmbodiedLab.git
cd EmbodiedLab
./embodiedlab setup && ./embodiedlab build
EMBODIEDLAB_SERVICES=off ./embodiedlab up
docker build -t embodiedlab-parity-agent:2.1.296 -f "$adapter/parity/Dockerfile.agent" "$adapter/parity"
export EMBODIEDLAB_DIR="$PWD"
"$adapter/parity/run_original.sh" pendulum_g 2 1     # experiment, dev seed, run
./embodiedlab trial score
```

The runner starts Docker only after `trial prompt` succeeds and produces nonblank text. A failed prompt or
Docker launch is reported to `trial finish` as a startup error. The script returns the failing command's exit
code, or 1 for a blank prompt. `trial score` excludes the unsubmitted `not_scored` trial and lists it for a rerun.

Harbor side (Harbor 0.26.0 from PyPI, using the published network policy)

```bash
uv run --project src/embodiedlab embodiedlab --split parity --output-dir datasets/embodiedlab-parity
harbor run -p datasets/embodiedlab-parity -e docker -n 1 -a claude-code -m anthropic/deepseek-v4-flash \
  --ak version=2.1.296 --ak disallowed_tools=WebSearch,WebFetch,AskUserQuestion,EnterPlanMode,ExitPlanMode
```

## Notes & Caveats

- **One instance per experiment.** The original benchmark draws a new instance per seed. Each task is the instance of
  its oracle run: for every experiment we took the successful T0 runs of our evaluation in the order of its export,
  not by seed, and used the first one whose replay validates on 0.2.1. This gives seed 0 for 19 experiments and seed
  1 to 4 for the other 16 (`[metadata].seed`). Our evaluation covered several seeds per experiment, and the seeds do
  not differ in difficulty. The instance record is in the verifier, and in the agent's container readable by root
  only, for the simulator.
- **Public dev instances.** The dev instances, hidden values included, follow from the public EmbodiedLab code
  (`benchmark/instances/service.py`). The answers do not leak to the agent: during the agent phase it reaches only
  its model API, the benchmark code in its container is readable by root only, and the evaluator accepts only
  results grounded in the measurements the Bench recorded during the episode.
- **Oracle provenance.** Each oracle replays a successful T0 run of the same instance: for 29 experiments a run an
  agent produced in our T0 evaluation, for `active_filter`, `fiber_coupling`, `vibration_absorber`, `truss_bridge` and
  `lens_focal` a run of the experiment's reference controller through the same T0 interface, and for `optical_relay` a
  scripted T0 run that sets the lens and screen positions from the instance's lens data. Every replay is validated on
  0.2.1. A replay issues the same calls with the same arguments, including the calls the run got refused, and is
  scored by the unchanged evaluator. Where the recording client had timed out on a call that the simulator still
  carried out, the replay waits for the simulated time the recorded run had advanced, and a command refused as based
  on a stale robot state is sent once more with the current state id. In `reaction_yield` one such call, a robot
  motion, is restored into the recording, recomputed with the agent's own deterministic trajectory code from the state
  the previous call returned.
- **T1 not adapted.** T1 adds SAM3 segmentation and cuRobo motion planning, which run as separate GPU services.
- **The image is large** (about 35 GB, Isaac Sim). Cloud sandboxes need enough disk for it.
- **Agent CLI in the image.** The image has Python 3 with NumPy, SciPy, Pillow and OpenCV for the agent (in
  `/opt/agent-python`, first on `PATH`). Harbor installs the agent's own CLI at setup.
- **Process score.** The verifier writes the six-level process score to `/logs/verifier/details.json`. If process
  scoring fails, it records `process_score: null` and `process_error`. This leaves the task reward unchanged.
  `details.json` also records how the episode ended, with the rules of the original trial
  runner: `status` is `submitted`, `not_submitted` (including an agent timeout), `budget_exhausted`,
  `agent_terminated` or `not_scored` (the simulation host failed, or its process record is missing, unreadable or
  incomplete). A normal stop without a submission scores 0. Without a seal, the verifier needs a valid
  `end_reason`, submission flag, timing fields and `bench_logs.json` to classify the episode. A recording error
  or a reported submission without its seal also yields `not_scored`. The verifier records malformed inputs
  in `status_error`. If a seal is present, the evaluator scores it independently of the process record.
  For `not_scored` or an evaluator exception, the verifier exits nonzero without writing a reward.
- **The benchmark is not hidden.** The agent's workspace names EmbodiedLab, as in the original trial runner. The
  hidden values of the instance are readable by root only.
- **Shared loopback.** The agent shares the container's network with the simulator. The Bench's device server
  (`benchmark/core/server.py`), which the environment daemon starts on an ephemeral `127.0.0.1` port, answers tool
  calls without credentials, as in the original benchmark, where it runs in the lab container's own network. Called
  directly, its `get_observation` returns the raw frames, which also carry depth images and the camera calibration
  that T0 does not give. The instance's hidden values, the evaluation and the evidence routes need the Bench's admin
  key, which is readable by root only. None of the 12 Harbor parity trials called the device server.
- **Hidden tools stay hidden.** The gateway forwards tool calls without its own list; the environment daemon checks
  every call against the T0 exposure and refuses the others, as in the original.

## Installation / Prerequisites

- Linux x86_64 with an NVIDIA RTX GPU with 24 GB (tested on RTX 4090), the NVIDIA driver, Docker with the NVIDIA
  Container Toolkit, and about 40 GB of disk for the images.
- Only to build the shared image yourself: the EmbodiedLab lab image `embodiedlab/lab:0.2.1`, built as the EmbodiedLab
  README describes (it needs the Isaac Sim base image `nvcr.io/nvidia/isaac-sim:6.0.1` from NGC).
- Harbor 0.26.0 or later (`uv tool install harbor`; the tasks use the environment healthcheck, `[agent].user` and
  `[[verifier.collect]]`) and `uv` for this adapter.
- For Daytona: GPU sandboxes with an RTX-class GPU (`rtx-4090`, `rtx-5090` or `rtx-pro-6000`).

## Troubleshooting

- **The healthcheck never passes.** Isaac Sim compiles its shaders on the first start, which can take several
  minutes; the start period is 30 minutes. Read `/var/log/el/envd.log` and `/var/log/el/gateway.log` in the container
  (root only).
- **`no such task`** from the healthcheck: the tasks and the image come from different adapter versions. Use the
  published image with this adapter, or rebuild the image from the `<output-dir>-image/` of the run that generated
  the tasks.
- **No reward (a verifier exception) with `status: not_scored`** in `details.json`: the simulation host failed
  during the episode, or its process record is missing, unreadable or incomplete (`status_error`); see `envd.log`.
  With `evaluation_error`, see `/logs/verifier/evaluation_traceback.txt`.
- **Verifier image build is slow:** it installs NumPy and SciPy from PyPI; set `PIP_INDEX_URL` to a mirror.

## Citation

```bibtex
@article{gao2026embodiedlab,
  title   = {{EmbodiedLab}: Beyond Manipulation, Benchmarking Embodied Agents That Act to Know},
  author  = {Gao, Hongcheng and Zheng, Zelin and Zhou, Alex and Zhu, Jay and Ge, Shijia and Wang, Yazhe and Li, Xiping and Zeng, Jianshu and Wu, Di and Shangguan, Xuan and Wan, Yexing and He, Lingyu and Wang, Yongli and Yu, Xiaohan and Jia, Zhiqi and Liu, Yue and Hooi, Bryan and Dong, Yinpeng and Zhang, Wentao and Wu, Sihang and He, Xiao},
  journal = {arXiv preprint arXiv:2610.35385},
  year    = {2026}
}
```

## Authors & Contributions

This adapter is developed and maintained by the EmbodiedLab team (Zelin Zheng, zhengzelin200303@163.com; Hongcheng
Gao, gaohongcheng2000@gmail.com). Issues and pull requests are welcome in the
[adapters repository](https://github.com/harbor-index/adapters).
