# Mind2Act World adapter for Harbor

## Overview

This adapter generates **90 public training instances** from Mind2Act World, one for each of 30 task types at easy, medium and hard difficulty. The selection excludes held-out evaluation data.

**All 90 oracle tasks passed** with the official v1.0.7 evaluator and Isaac Sim 5.1. Each reached a score of 100 on native replay and reward 1.0 in Harbor.

## What is Mind2Act World?

[Mind2Act World](https://mind2act-world.com) evaluates how dual-arm robots combine perception, memory, reasoning and manipulation. A simulated ARX X5 robot receives an instruction and interacts with its environment through cameras and a device SDK. The [official evaluator](https://github.com/Mind2Act-Benchmark/Mind2Act_World/releases/tag/v1.0.7) defines task conditions, termination and scoring.

## Adapter Features

- The agent sees three RGB cameras, measured robot state and public device tools. It cannot reset the scene or read object ground truth, the live score or the oracle files.
- Motion calls submit 1–300 control rows to `/robot/trajectory`. Physics runs at 120 Hz and control at 30 Hz. Reading observations does not advance the simulation.
- The simulator runs on a dedicated GPU service. Only that service mounts the public scene data and evaluator. The agent has no GPU.
- A separate offline verifier reads the official simulator outcome and writes `score / 100`. This preserves partial credit. Missing or invalid simulation results produce no reward.

## Generated Task Structure

```text
<task>-<difficulty>-<instance>/
  task.toml
  instruction.md
  environment/
    Dockerfile
    docker-compose.yaml
    gost.yaml
  solution/
    solve.sh
    rows.json
    provenance.json
  tests/
    Dockerfile
    test.sh
    grade.py
  .mind2act-generated.json
```

Task names use `mind2act/<task>-<difficulty>-<instance>`. The simulator reads the public data under `/data`. A host-only Compose overlay binds the data read-only and selects one GPU.

## Run Evaluation / Harness

The requested registry name is `mind2act/mind2act`. After publication, use `harbor run -d mind2act/mind2act` with the required GPU, images and host configuration. Until then, use generated task paths.

Run the following commands from `src/mind2act/` after preparing the dependencies and generating the tasks. `HOST` is a dedicated directory on the GPU server. Use a fresh token for each run.

```bash
uv run mind2act-prepare host --gpu 0 --package "$DATA" --output-file "$HOST/host.yaml"
uv run mind2act-prepare job --dataset "$TASKS" --host-config "$HOST/host.yaml" \
  --output-file "$HOST/oracle.yaml"
(
  export M2A_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
  export M2A_ALLOW_JOINTS=1 M2A_ORACLE_PHYSICS_TICKS=40000
  harbor run --yes -c "$HOST/oracle.yaml"
)
```

The subshell confines the joint replay endpoint and tick override to the oracle. Normal agent runs require `M2A_ALLOW_JOINTS=0` and an unset `M2A_ORACLE_PHYSICS_TICKS`. See [the reference configuration](run_mind2act.yaml).

## Usage: Create Task Directories

Set `ORACLES` to the fixed action bundle distributed separately from the adapter. Its [manifest hash](src/mind2act/sources.lock.json) binds all 90 action sequences to their layouts. Given the complete exported dataset, reconstruct the same bundle with the first command below. Skip that command if you already have the bundle.

```bash
uv run mind2act-prepare oracles --dataset "$EXPORTED_TASKS" --output-dir "$ORACLES"
uv run mind2act --package "$DATA" --oracle-dir "$ORACLES" --output-dir "$TASKS"
uv run mind2act --package "$DATA" --oracle-dir "$ORACLES" \
  --task-ids PR1/easy --limit 1 --output-dir "$HOST/single"
```

`--task-ids` accepts a cell or a complete task name. `--overwrite` requires a matching adapter ownership marker. The action format is left arm (6), left gripper, right arm (6), right gripper.

## Comparison with Original Benchmark (Parity)

The fixed subset covers slider adjustment (PR1/easy), timed button presses (DR2/easy), visual arithmetic (E2/medium), voltage adjustment (PR2/medium) and learning a control mapping (F1/hard). It includes two easy, two medium and one hard instance, or 5/90 (5.56%). We selected these instances before the paired runs to include tasks with partial credit and observable progress alongside tasks requiring precise final states. The results apply only to this diagnostic subset. See the [selection manifest](src/mind2act/parity-selection.json).

```bash
unset M2A_ORACLE_PHYSICS_TICKS
export M2A_ALLOW_JOINTS=0
uv run mind2act --split parity --package "$DATA" --oracle-dir "$ORACLES" \
  --output-dir "$HOST/parity-tasks"
```

The proposed comparison uses the standalone Mind2Act HTTP simulator outside Harbor and the generated tasks inside Harbor. Both sides use the same images, scenes, agent, prompt, tools, network restrictions and budgets. Each round averages the five official scores on a 0–100 scale. Multiply the Harbor reward by 100 for this comparison.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|---|---|---|---|---|---|---|
| Claude Code 2.1.332 proposed | DeepSeek V4.1 Flash proposed | Official score (0–100) | Pending | 5/90 proposed | Pending | Pending |

## Notes & Caveats

- The oracle uses 76 unchanged public demonstrations and 14 fixed sequences adjusted offline using simulator feedback. Replay requires no privileged feedback. All 90 full sequences fit their standard per-task physics budgets.
- The oracle sends a complete sequence in one request. The simulator may terminate after successful completion before the final control row. The dedicated oracle endpoint supports 8,192 rows. The normal agent limit remains 300 rows.
- For PR4, PR5 and PR6, preparation derives a compatible copy of each layout by updating only `/config/scoring_version`. Original hashes, derived hashes and equality of all other fields are checked. The official evaluator and success conditions are unchanged.
- The HTTP task template sets a 1,800-second outer agent timeout. The standalone policy has a 21,600-second wall limit. Any paired comparison must align the outer timeouts.
- The [HTTP runtime](https://github.com/Mind2Act-Benchmark/mind2act-harbor), oracle bundle and GPU data are separate prerequisites. Their distribution route must be confirmed before registry release.

## Installation / Prerequisites

Use Python 3.11+ with current security updates, uv, Git and zstd. Simulation requires Linux, Docker Compose v2 with BuildKit, NVIDIA Container Toolkit, one RTX-capable GPU per simulator and access to Isaac Sim 5.1 under NVIDIA's terms.

Set `HOST` to an absolute work directory on the GPU server. For an archive build, set `RUNTIME_ZIP` to the pinned LF source archive. Omit `--source-archive` and its value to use a Git checkout when available. See [source identities and hashes](PROVENANCE.md).

```bash
uv sync --locked
uv tool install 'git+https://github.com/harbor-framework/harbor.git@a215bfa03ccc026d22a0f11d5d6c51a8a46f0510'
mkdir -p "$HOST"
export DATA="$HOST/data" TASKS="$HOST/tasks"
export WHEEL="$HOST/mind2act_dev-1.0.7-py3-none-any.whl"
curl --fail --location --output "$WHEEL" \
  https://github.com/Mind2Act-Benchmark/Mind2Act_World/releases/download/v1.0.7/mind2act_dev-1.0.7-py3-none-any.whl
uv run mind2act-prepare fetch --output-dir "$HOST/download" --archives
uv run mind2act-prepare data --release-dir "$HOST/download" --wheel "$WHEEL" --output-dir "$DATA"
uv run mind2act-prepare runtime --source-archive "$RUNTIME_ZIP" --output-dir "$HOST/runtime"
(
  cd "$HOST/runtime"
  bash docker/build.sh base m2a-base:isaac51-v107-final-20261211
  BASE_IMAGE=m2a-base:isaac51-v107-final-20261211 bash docker/build.sh sim m2a-sim:e259d15-v107-final-20261211
  bash docker/build.sh client m2a-client:e259d15-v107-final-20261211
)
```

The image names above refer to local builds. Supply other explicit image references with `--client-image` and `--simulator-image`. Changing image references changes the generated task digests.

## Troubleshooting

- **Asset access** — For a mirror, add `--hf-endpoint https://hf-mirror.com` to the fetch command. The same immutable revision and digests apply.
- **Hash mismatch** — Verify the evaluator, source archive, training layout and oracle manifest against the source lock. Do not substitute layouts with matching names but different hashes.
- **Network access** — Only the simulator is allowed by default. For an external model, attach the Harbor egress sidecar to a separate model network and allow only the provider host. Keep the simulator on the internal network.
- **Missing reward** — Inspect the simulator outcome and verifier output. Keep infrastructure errors separate from valid agent scores.

## Citation

See the [technical report](https://arxiv.org/abs/2611.26444) and the [full author list](https://github.com/Mind2Act-Benchmark/Mind2Act_World#-citation).

```bibtex
@article{huang2026mind2actworld,
  title = {{Mind2Act World}: A Diagnostic Benchmark for Embodied Mind, Physical Action, and Mind-Action Composition in Robotic Manipulation},
  author = {Huang, Yuzhi and others},
  journal = {arXiv preprint arXiv:2611.26444},
  year = {2026},
  url = {https://arxiv.org/abs/2611.26444}
}
```

## Authors & Contributions

- **Adapter** — Jiazhen Huang (huangjiazhen1125@gmail.com).
- **Benchmark** — Mind2Act World team.
- **HTTP runtime and device tools** — Mind2Act-Benchmark/mind2act-harbor contributors.

See [NOTICE.md](NOTICE.md) for attribution and component terms.
