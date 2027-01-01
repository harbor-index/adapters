# Mind2Act World adapter for Harbor

## Overview

This adapter generates 90 public training instances from [Mind2Act World](https://github.com/Mind2Act-Benchmark/Mind2Act_World), one for each combination of 30 task types and three difficulty levels. Held-out data is excluded. The agent interacts with a dual-arm robot through the HTTP device SDK. A separate verifier converts the official 0–100 score to a Harbor reward in [0, 1]. The pinned instance map contains 1,800 training and 900 validation records. This release leaves out the other 1,710 training records and all 900 validation records.

[Adapter PR](https://github.com/harbor-index/adapters/pull/95) · [Task dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/379) · [Oracle actions](https://huggingface.co/datasets/walawalagoose/mind2act-harbor-oracles/tree/fe10b9ecf1eb4be5be437b4039a6a523b2d585db) · [Parity evidence](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/374) · [Comparison runner](https://github.com/walawalagoose/Mind2Act_World/tree/1dd9f0a48d97f537c13d70e3363530eee56001c6/harbor-reference)

## What is Mind2Act World?

[Mind2Act World](https://mind2act-world.com) evaluates perception, memory, reasoning and manipulation with a simulated ARX X5 robot. Tasks range from adjusting a slider to planning an action from visual and temporal cues. The [v1.0.7 evaluator](https://github.com/Mind2Act-Benchmark/Mind2Act_World/releases/tag/v1.0.7) loads the scene, runs the physics, decides when the episode ends and computes the score.

## Adapter Features

- **Device interface.** The bundled [server and SDK](src/mind2act/runtime/) expose instructions, camera calibration, three RGB cameras, measured robot state and device tools. `POST /robot/trajectory` accepts 1–300 rows per request. Physics runs at 120 Hz and control at 30 Hz. Reading observations does not advance physics.
- **Isolation.** A dedicated simulator service receives one GPU and mounts the public data read-only. The client has no GPU, evaluator, solution mount or live score. A per-run bearer token authorizes device requests and the first authenticated client address claims the session. The simulator exposes no reset or grading endpoint. Only readiness is public.
- **Oracle.** The [pinned bundle](https://huggingface.co/datasets/walawalagoose/mind2act-harbor-oracles/tree/fe10b9ecf1eb4be5be437b4039a6a523b2d585db) contains 76 unchanged public demonstration sequences and 14 sequences adapted offline with simulator feedback. Replay uses fixed actions. An explicit oracle overlay enables `POST /robot/joints`. The default task disables this route and ignores host exports for the joint switch and tick override.
- **Scoring.** Harbor runs `finalize.sh` in the simulator, collects the outcome, then grades it in a separate no-network verifier. The simulator records the effective budget, override, joint switch and IP binding in `outcome.json`. The verifier compares the recorded joint switch with its independent job authorization, checks the other settings and preserves fractional reward. Missing telemetry or a mode mismatch produces no reward file.
- **Scenario 2 agent.** The [standalone fork](https://github.com/walawalagoose/Mind2Act_World/tree/1dd9f0a48d97f537c13d70e3363530eee56001c6/harbor-reference) runs Claude Code on the same device interface outside Harbor. The two paths share a client image, the instruction, allowed tools, decoding configuration, model gateway and [clock hooks](src/mind2act/parity-settings.json). The upstream evaluator supplies both scores.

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

Task names follow `mind2act/<task>-<difficulty>-<instance>`. The task [Compose file](src/mind2act/task-template/environment/docker-compose.yaml) reserves one NVIDIA device and mounts the prepared public volume read-only at `/data` in the simulator. It also sets the internal network and 4 GiB shared memory. The agent image contains only the client tools and their dependencies.

## Run Evaluation / Harness

**Local and registry prerequisite.** On a Linux RTX host, complete [Installation / Prerequisites](#installation--prerequisites) to build both r4 images and prepare the public data. Local paths also require [task generation](#usage-create-task-directories). Run from `src/mind2act/`. The registry distributes task definitions only. Neither `-p` nor `-d` provisions a GPU host, data package or local images.

```bash
uv run mind2act-prepare host --gpu 0 --package "$DATA" --create-volume --output-file "$HOST/host.sh"
. "$HOST/host.sh"
for mode in oracle nop; do
  uv run mind2act-prepare job --dataset "$TASKS" --agent "$mode" --output-file "$HOST/$mode.yaml"
  M2A_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(24))')" \
    harbor run --yes -c "$HOST/$mode.yaml"
done
```

Run the host command on the Docker daemon host. It creates or validates a local Docker volume backed by the prepared public directory (read-only recursive bind, no asset copy). The task references that external volume by name with read-only access and volume copying disabled. The host file exports `M2A_DATA_VOLUME` and `M2A_GPU_ID` (default 0). Use the same volume on that host for subsequent jobs. To select an existing volume name add `--volume NAME`. Replace older host overlays with these exports. Generate a fresh token for every job. The task maps it to `ROBOT_DEVICE_TOKEN` for the SDK. For the oracle only, the generated job adds [a replay overlay](src/mind2act/oracle-compose.yaml) and sets `verifier.env.ROBOT_EXPECT_JOINTS` to `"1"`. The [example job](run_mind2act.yaml) uses relative paths. Nop and model trials keep both replay and verifier authorization off. Never change the agent in an oracle job file.

**After registry publication**, with the same images and host exports, run the following for the full set. Replace `@v1.0` with `@parity` for the five tasks. Use the second command to check the ordinary path.

```bash
M2A_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(24))')" \
  harbor run --yes -d mind2act/mind2act@v1.0 -a oracle -n 1 \
    --extra-docker-compose "$PWD/src/mind2act/oracle-compose.yaml" \
    --verifier-env ROBOT_EXPECT_JOINTS=1
M2A_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(24))')" \
  harbor run --yes -d mind2act/mind2act@v1.0 -a nop -n 1
```

The requested registry tags are `mind2act/mind2act@v1.0` and `mind2act/mind2act@parity`. Until Harbor publishes them, use task paths. Publication requires agreement on the prepared-host workflow and successful registry oracle checks. Update the registered size to 90 once publication is confirmed. The dataset author field credits the adapter contributor. Each task credits all 43 benchmark authors. The requested names, tags and credits are subject to registry review.

## Usage: Create Task Directories

```bash
uv run mind2act --package "$DATA" --oracle-dir "$HOST/release/oracles" --output-dir "$TASKS"
uv run mind2act --split parity --package "$DATA" --oracle-dir "$HOST/release/oracles" \
  --output-dir "$HOST/parity"
uv run mind2act --package "$DATA" --oracle-dir "$HOST/release/oracles" \
  --task-ids PR1/easy --limit 1 --output-dir "$HOST/single"
```

With no output path, the full split defaults to `datasets/mind2act` and the parity split to `datasets/mind2act-parity`. The default generates all 90 tasks. `--task-ids` accepts cells or complete task names. For `--split parity`, use a fresh folder or pass `--overwrite` to refresh only previously generated parity tasks. The command checks each task directory, manifest and versioned ownership marker before it replaces any task. It rejects symlinks, foreign directories and a mixed or full dataset. Keep `.mind2act-generated.json` in each generated directory. Harbor omits the hidden marker from its task payload. The five parity copies have the same content digests as their full-set counterparts.

To download the public actions without scenes, run `uv run mind2act-prepare fetch --oracles-only --output-dir release`. To recover the same bundle from a complete export, use `uv run mind2act-prepare oracles --dataset "$TASKS" --output-dir "$HOST/recovered"`.

## Comparison with Original Benchmark (Parity)

**Run prerequisite.** Live comparisons require the [prepared GPU host](#run-evaluation--harness) on both sides, including for `harbor run -d mind2act/mind2act@parity` after publication. Use the matching [reference runner](https://github.com/walawalagoose/Mind2Act_World/tree/1dd9f0a48d97f537c13d70e3363530eee56001c6/harbor-reference) with the r4 deployment manifest for model jobs. It passes the GPU index, prepared volume name and fresh token to Harbor and configures the model gateway. Leave both oracle switches off. Offline evidence checks require no GPU.

The [five public training instances](src/mind2act/parity-selection.json) cover 5 of 90 tasks. We replaced M1/medium, DR4/hard and CP05/medium to include tasks with intermediate credit. We later revised the sample after observing scores and runner gaps. The five current instances were fixed before this new run. The comparison is specific to these tasks and does not estimate performance on the full benchmark.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| claude-code@2.1.332 | deepseek-v4.1-flash | Mean official score (0–100) | 3 | 5/90 | 48.96433 ± 6.97368 | 50.71179 ± 4.76765 |

| Task and difficulty | Upstream instance ID | Physics tick limit | Standalone mean | Harbor mean |
| --- | --- | ---: | ---: | ---: |
| PR1/easy | `PR1_easy_episode_0001` | 3,008 | 70.41667 | 75.89229 |
| DR2/easy | `FR2_easy_04b22660b7bed93b` | 9,184 | 100.00000 | 73.66667 |
| DR2/hard | `FR2_hard_1165832d61465a51` | 9,248 | 5.00000 | 70.66667 |
| E2/easy | `e2-arithmetic-easy-2003-d7bbc2e33a13` | 7,808 | 66.66667 | 33.33333 |
| PR2/medium | `PR2_medium_episode_0006` | 3,616 | 2.73831 | 0.00001 |

The benchmark keeps the task label and the scene identifier in separate fields. For example, the [public DR2/easy demonstration](https://huggingface.co/datasets/Mind2Act-World/mind2act-train/tree/b3e406ebfd39ef8fca781101f2e5cd80503f9211/data/DR2/easy/FR2_easy_04b22660b7bed93b) uses an `FR2_` prefix. The [generator](src/mind2act/adapter.py) checks the full task, difficulty and instance ID against the pinned scene and checks the replay's instance ID. Both fields appear in each generated `task.toml`.

**[Preregistered comparison](https://github.com/harbor-index/adapters/pull/95#issuecomment-8186356534).** All initial pairs started after 11 a.m. PST on December 29, 2026. We ran one pair at a time in three rounds. The first pass yielded 48.96433 ± 6.97368 standalone and 44.04513 ± 9.25658 on Harbor. One standalone model request timed out on E2/easy in round 1. After completing all 15 initial pairs, we repeated that pair once. Both repeat scores (0 and 100) replace the initial scores (0 and 0). The standalone repeat had three HTTP 500 responses. No other pair was repeated.

| Round | Standalone | Harbor |
| ---: | ---: | ---: |
| 1 | 40.00000 | 47.93538 |
| 2 | 62.70000 | 60.00000 |
| 3 | 44.19298 | 44.20000 |

Each round weights the five official task scores equally. We report the mean and sample SEM over three round means. The observed ranges overlap from 44.20 to 60.00. Harbor averaged 1.74746 points higher overall. The gap varies by task, including +65.67 for DR2/hard and −33.33 for E2/easy. The robot executed at least one control step in 14/15 standalone and 15/15 Harbor sessions in the primary comparison.

**Execution.** Both sides used Claude Code 2.1.332, the same 2077 endpoint, adaptive thinking with high effort, 8,192 maximum output tokens, 150 turns and 1,800 seconds. All 32 scored sessions returned `deepseek-v4-1-flash-261214`. In round 2 the standalone DR2/hard launch failed before a model request or valid outcome. The allowed retry started 997.7 seconds after its Harbor counterpart. The initial launches were paired. This timing difference limits the comparison for this pair.

**Earlier evidence.** The earlier six-run comparison scored 20.80 standalone and 18.00 on Harbor. On December 23, the five-task r4 comparison scored 2.25 vs 2.25 with concurrent pairs and 23.03 vs 39.39 in the lower-concurrency run referenced in `PROTOCOL.md`. The December 24 continuous study (2.45 vs 2.25) is supporting evidence. The retrospective grouped study is exploratory. None of these scores enter the fresh run.

**Parity cost.** Reported 2077 usage for the two published comparisons totals **$5.43** at reference rates. This includes $4.00674 for the earlier six-run comparison (including checks and two unsuccessful attempts) and $1.42182 for all 32 fresh sessions, including the replaced pair and its repeat. We used $0.15 per million uncached input tokens, $0.003 per million cached input tokens and $0.60 per million output tokens. The provider invoice was unavailable. The estimate excludes unreported usage, including 28 fresh requests without token counts.

**Reproduction.** See the [reference runner](https://github.com/walawalagoose/Mind2Act_World/tree/1dd9f0a48d97f537c13d70e3363530eee56001c6/harbor-reference), the [registration](https://github.com/harbor-index/adapters/pull/95#issuecomment-8186356534) and the [parity-experiments discussion](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/374). The review archive contains per-session timing, scoring receipts and an offline check. Extract `mind2act-fresh-run.zip` from the evidence PR and run the verifier from the extracted directory with Python 3.11 or later.

```bash
python -B verify.py
```

## Notes & Caveats

- **Scope.** The upstream Agent track uses a cuRobo planner and a different interface and wall limit. These scores are specific to the public device SDK and are not comparable with the upstream leaderboard. The sample omits CP.
- **Version alignment.** Both paths ran the r4 build from `260a0f6` with the same six SDK files. Visible changes include the `ROBOT_DEVICE_TOKEN` variable, the `robot-device/1.0` identifier in `get_spec()`, neutral server labels, revised README.txt and CLI text, and SDK formatting. Both paths used the same tool configuration, instruction and time hooks. All 32 outcomes include execution telemetry. The verifier requires authorization to match the recorded replay setting.
- **Scoring.** The current grader reproduced the official proportion on all 32 simulator outcomes with replay disabled. Reversing the expected setting withheld the reward on all 32. [GPU controls](https://huggingface.co/datasets/walawalagoose/mind2act-parity-experiments/tree/3254f908083b4daffd55bfb8d523c67280d6c33e/adapters/mind2act/r4) cover 90/90 oracle successes, 90/90 valid no-action results, isolation, timeout and deliberate replay mismatch checks.
- **Budgets.** `task_policy_limits(spec, "agent")` supplies the limit for each task. The [evidence](https://huggingface.co/datasets/walawalagoose/mind2act-parity-experiments/tree/d45e3bcd93a8e6544a54fa5e93501401845c07ba/adapters/mind2act/oracle) lists every effective limit and the ticks consumed. F2/hard finished after 20,842 of 201,840 ticks. All 90 replays reached reward 1.0 without a tick override, including the three updated P2 instances.
- **Stopping.** A valid early stop or turn limit keeps its official score. Without any action the simulator holds the current state for four ticks so that the scorer receives a post-physics sample. The 90 no-action trials produced valid outcomes, including 4 nonzero scores. The smallest (PR2/medium) is approximately 0.00001449 and rounds to 0.00. A forced PR1/easy timeout produced `policy_stop`, `valid=true`, score 11.25 and reward 0.1125.
- **Startup retries.** The first DR3/hard oracle and CP04/easy no-action launches failed readiness before agent execution. Each later passed with unchanged settings. The only repeat of scored sessions followed the paired timeout rule above.
- Harbor 0.28.0+36 (`956fcb5`) [collects the simulator output before starting verification](https://github.com/harbor-framework/harbor/blob/956fcb575dcc0cc21810c18445f68f38a4efb22a/src/harbor/trial/single_step.py#L37-L53). The [collect command](https://github.com/harbor-framework/harbor/blob/956fcb575dcc0cc21810c18445f68f38a4efb22a/src/harbor/trial/trial.py#L1637-L1652) has its own 330-second timeout, allowing 30 seconds beyond the default 300-second polling window in [finalize.sh](src/mind2act/runtime/docker/sim/finalize.sh). The verifier then gets a [separate 300 seconds](https://github.com/harbor-framework/harbor/blob/956fcb575dcc0cc21810c18445f68f38a4efb22a/src/harbor/trial/single_step.py#L96-L107) for grading. If collection leaves no valid outcome, grading fails without a reward.
- **Invalid outcomes.** The official contract classifies `wall_timeout`, `error`, `killed` and `resource_limit` as infrastructure failures. A missing or invalid outcome produces no reward. Keep the failure ledger separate from valid zeros. A Harbor agent timeout can coexist with a valid verifier reward. The verifier clears stale diagnostics and rewards first. It rejects malformed or nonfinite outcomes and noninteger tick counts. Optional scoring details can be omitted with a warning when unreadable.
- **Source compatibility.** The PR4–PR6 compatibility step changes only the scoring-version label required by v1.0.7. The original scene files and hashes are preserved. See [provenance](PROVENANCE.md).
- **Network compatibility.** The task overrides `harbor-docker-egress-control-sidecar` and mounts [gost.yaml](src/mind2act/task-template/environment/gost.yaml) at `/opt/egress-sidecar/gost.yaml`. It retains `so_mark: 114514` and `/opt/egress-sidecar/allowlist.txt`, with `readTimeout: 1800s` for long replays. Recheck the service name, routing mark, allowlist and egress isolation when changing Harbor versions.

## Installation / Prerequisites

Use the tested Harbor revision 0.28.0+36 (`956fcb5`), Linux, Python 3.12, uv, Git, curl, zstd, Docker Compose v2 with BuildKit, NVIDIA Container Toolkit and one RTX-capable GPU per active simulator. Use Isaac Sim 5.1 under NVIDIA's terms. Run these commands in `src/mind2act/` from the [adapter PR](https://github.com/harbor-index/adapters/pull/95) on the GPU host. The commands build local images. They do not require a separate server source repository. The standard Docker build needs a working Docker network and access to public package registries. The [source record](PROVENANCE.md) describes the independent offline check.

```bash
uv sync --locked
uv tool install --python 3.12 'git+https://github.com/harbor-framework/harbor.git@956fcb575dcc0cc21810c18445f68f38a4efb22a'
export HOST="$HOME/mind2act-public"
mkdir -p "$HOST"
export DATA="$HOST/data" TASKS="$HOST/tasks" RUNTIME="$HOST/runtime"
export WHEEL="$HOST/mind2act_dev-1.0.7-py3-none-any.whl"
curl --fail --location --output "$WHEEL" \
  https://github.com/Mind2Act-Benchmark/Mind2Act_World/releases/download/v1.0.7/mind2act_dev-1.0.7-py3-none-any.whl
uv run mind2act-prepare fetch --output-dir "$HOST/release" --archives
uv run mind2act-prepare data --release-dir "$HOST/release" --wheel "$WHEEL" --output-dir "$DATA"
uv run mind2act-prepare runtime --output-dir "$RUNTIME"
(
  cd "$RUNTIME"
  bash docker/build.sh base m2a-base:isaac51-v107-final-20261211
  BASE_IMAGE=m2a-base:isaac51-v107-final-20261211 bash docker/build.sh sim m2a-sim:isaac51-v107-harbor-r4
  bash docker/build.sh client m2a-client:e259d15-v107-harbor-r4
)
```

`fetch --archives` downloads the selected public scene archives and fixed oracle actions. No training videos or HDF5 demonstrations are needed. The data and runtime commands expect new output directories. The data command makes the newly exported public files readable by simulator UID 1234. The simulator mounts only that directory, read-only. Custom `--client-image` and `--simulator-image` values change the task digests. Generated task directories and exported runtime directories use mode 0755 on Linux. Public files use 0644 and executable shell scripts use 0755. Existing parent permissions are preserved. The download cache replaces a file only after its staged digest matches.

## Troubleshooting

- **Download errors.** Rerun fetch to reuse verified archives. On networks requiring a mirror, add `--hf-endpoint https://hf-mirror.com`. All downloads are anonymous and checked against the same pins. A mirror can lag a newly published revision.
- **Digest mismatch.** Check the [source lock](src/mind2act/sources.lock.json), the release and the layout identifier. Ensure Git preserves the original robot description bytes.
- **Readiness failure.** Check GPU availability, memory, renderer support and read-only scene mounts. Retry only after verifying that the simulator never produced a valid outcome. Reduce concurrency if the host is saturated. If a DR3 health check fails before an outcome, stagger simulator startups or run the instance alone. The default generated job uses one concurrent trial.
- **Missing reward.** Check the collected simulator outcome and `grade.json`. Verify that the default tick limit is active, the client IP is bound and only the oracle has joint replay enabled. Check `grade.json` for `expected_joints` and compare it with `execution.allow_joints`. The simulator overlay alone cannot authorize scoring.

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
- **HTTP runtime and device tools** — Mind2Act World infrastructure contributors.

See [NOTICE.md](NOTICE.md) for attribution and component terms.
