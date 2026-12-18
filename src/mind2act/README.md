# Mind2Act World adapter for Harbor

## Overview

This adapter generates 90 public training instances from [Mind2Act World](https://github.com/Mind2Act-Benchmark/Mind2Act_World), one for each combination of 30 task types and three difficulty levels. Held-out data is excluded. The agent interacts with a dual-arm robot through the HTTP device SDK. A separate verifier converts the official 0–100 score to a Harbor reward in [0, 1].

[Adapter PR](https://github.com/harbor-index/adapters/pull/95) · [Task dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/379) · [Oracle actions](https://huggingface.co/datasets/walawalagoose/mind2act-harbor-oracles/tree/fe10b9ecf1eb4be5be437b4039a6a523b2d585db) · [Parity and control evidence](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/374) · [Reference runner](https://github.com/walawalagoose/Mind2Act_World/tree/a616263ca7fe6113fe2a31f80e3ec44aab9e729b/harbor-reference)

## What is Mind2Act World?

[Mind2Act World](https://mind2act-world.com) evaluates perception, memory, reasoning and manipulation with a simulated ARX X5 robot. Tasks range from adjusting a slider to planning an action from visual and temporal cues. The [v1.0.7 evaluator](https://github.com/Mind2Act-Benchmark/Mind2Act_World/releases/tag/v1.0.7) loads the scene, runs the physics, decides when the episode ends and computes the score.

## Adapter Features

- **Device interface.** The bundled [server and SDK](src/mind2act/runtime/) expose instructions, camera calibration, three RGB cameras, measured robot state and device tools. `POST /robot/trajectory` accepts 1–300 rows per request. Physics runs at 120 Hz and control at 30 Hz. Reading observations does not advance physics.
- **Isolation.** A dedicated simulator service receives one GPU and mounts the public data read-only. The client has no GPU, evaluator, solution mount or live score. A per-run bearer token authorizes device requests and the first authenticated client address claims the session. The simulator exposes no reset or grading endpoint. Only readiness is public.
- **Oracle.** The [pinned bundle](https://huggingface.co/datasets/walawalagoose/mind2act-harbor-oracles/tree/fe10b9ecf1eb4be5be437b4039a6a523b2d585db) contains 76 unchanged public demonstration sequences and 14 sequences adapted offline with simulator feedback. Replay uses fixed actions. An explicit oracle overlay enables `POST /robot/joints`. The default task disables this route and ignores host exports for the joint switch and tick override.
- **Scoring.** Harbor runs `finalize.sh` in the simulator, collects the outcome, then grades it in a separate no-network verifier. The simulator records the effective budget, override, joint switch and IP binding in `outcome.json`. The verifier copies them into `grade.json`, checks their consistency and preserves fractional reward.
- **Scenario 2 agent.** The [standalone fork](https://github.com/walawalagoose/Mind2Act_World/tree/a616263ca7fe6113fe2a31f80e3ec44aab9e729b/harbor-reference) runs Claude Code on the same device interface outside Harbor. The two paths share a client image, the instruction, allowed tools, decoding configuration, model gateway and [clock hooks](src/mind2act/parity-settings.json). The upstream evaluator supplies both scores.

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

Task names follow `mind2act/<task>-<difficulty>-<instance>`. The host overlay selects a GPU and binds the prepared data at `/data` inside the simulator. The agent image contains only the client tools and their dependencies.

## Run Evaluation / Harness

Start in `src/mind2act/` on a Linux GPU host. Follow [Installation / Prerequisites](#installation--prerequisites) and [Usage](#usage-create-task-directories) first. The example uses GPU 0 and runs one trial at a time.

```bash
uv run mind2act-prepare host --gpu 0 --package "$DATA" --oracle --output-file "$HOST/host-oracle.yaml"
uv run mind2act-prepare host --gpu 0 --package "$DATA" --output-file "$HOST/host-agent.yaml"
uv run mind2act-prepare job --dataset "$TASKS" --agent oracle \
  --host-config "$HOST/host-oracle.yaml" --output-file "$HOST/oracle.yaml"
uv run mind2act-prepare job --dataset "$TASKS" --agent nop \
  --host-config "$HOST/host-agent.yaml" --output-file "$HOST/nop.yaml"
for mode in oracle nop; do
  M2A_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(24))')" \
    harbor run --yes -c "$HOST/$mode.yaml"
done
```

Use a fresh token for each job. The [example YAML](run_mind2act.yaml) assumes local paths `datasets/mind2act` and `host-oracle.yaml`. Use the generated job files for absolute host paths. For model trials, use the [paired runner](https://github.com/walawalagoose/Mind2Act_World/tree/a616263ca7fe6113fe2a31f80e3ec44aab9e729b/harbor-reference) with its dedicated model gateway. Keep the oracle overlay out of model runs.

The requested registry tags are `mind2act/mind2act@v1.0` and `mind2act/mind2act@parity`. Until Harbor publishes them, use task paths. After publication the same images, host mounts and token are required with registry references.

## Usage: Create Task Directories

```bash
uv run mind2act --package "$DATA" --oracle-dir "$HOST/release/oracles" --output-dir "$TASKS"
uv run mind2act --split parity --package "$DATA" --oracle-dir "$HOST/release/oracles" \
  --output-dir "$HOST/parity"
uv run mind2act --package "$DATA" --oracle-dir "$HOST/release/oracles" \
  --task-ids PR1/easy --limit 1 --output-dir "$HOST/single"
```

The default generates all 90 tasks. `--task-ids` accepts cells or complete task names. `--overwrite` checks the adapter's ownership marker. The five parity tasks have identical content digests in both sets. To check only the public action bundle without downloading scene archives, run `uv run mind2act-prepare fetch --oracles-only --output-dir release`. To recover the same bundle from a complete export, use `uv run mind2act-prepare oracles --dataset "$TASKS" --output-dir "$HOST/recovered"`.

## Comparison with Original Benchmark (Parity)

The [five public instances](src/mind2act/parity-selection.json) cover slider control, timed button sequences at two difficulties, visual arithmetic and knob adjustment. The sample covers 5/90 instances (5.56%). Before the first paired run we replaced M1/medium, DR4/hard and CP05/medium because prior experience suggested that both sides could score zero even with different behavior. We later revised the sample after reviewing results to balance observable progress and the gap between runners. This retrospective choice limits what the comparison can establish about the full benchmark.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| claude-code@2.1.332 | deepseek-v4.1-flash | Mean official score (0–100) | 6 | 5/90 | 20.80307 ± 9.05314 | 18.00485 ± 4.52210 |

| Task and difficulty | Upstream instance ID | Physics tick limit | Standalone mean | Harbor mean |
| --- | --- | ---: | ---: | ---: |
| PR1/easy | `PR1_easy_episode_0001` | 3,008 | 59.14 | 46.02 |
| DR2/easy | `FR2_easy_04b22660b7bed93b` | 9,184 | 25.17 | 3.50 |
| DR2/hard | `FR2_hard_1165832d61465a51` | 9,248 | 0.00 | 21.17 |
| E2/easy | `e2-arithmetic-easy-2003-d7bbc2e33a13` | 7,808 | 16.67 | 16.67 |
| PR2/medium | `PR2_medium_episode_0006` | 3,616 | 3.05 | 2.67 |

The benchmark keeps the task label and the scene identifier in separate fields. For example, the [public DR2/easy demonstration](https://huggingface.co/datasets/Mind2Act-World/mind2act-train/tree/b3e406ebfd39ef8fca781101f2e5cd80503f9211/data/DR2/easy/FR2_easy_04b22660b7bed93b) uses an `FR2_` prefix. The [generator](src/mind2act/adapter.py) checks the full task, difficulty and instance ID against the pinned scene and checks the replay's instance ID. Both fields appear in each generated `task.toml`.

We use the first six eligible pairs per instance in chronological order across five source batches. Each pair shares the instance, source round, agent settings and served model ID. We keep the first valid outcome in each scheduled slot, including zeros and valid early stops. Checks are separate. Each of the six groups averages the five official scores with equal weight. Sample SEM is the sample standard deviation of the six group means divided by √6. The evidence contains 10 check sessions and 60 scored sessions. The reported model is the requested service alias. The receipts give the ID returned for each session.

The standalone group means were 24.20000, 25.40000, 61.14484, 2.85000, 2.89255 and 8.33105. The Harbor means were 27.05941, 30.64724, 9.27139, 1.05105, 20.00000 and 20.00000. The ranges overlap from 2.85 to 30.65. The standalone mean is 2.80 points higher. The difference on DR2/easy runs in the opposite direction to DR2/hard. These aggregate results do not establish equivalence for individual tasks or the full benchmark.

**Same-action check.** On each of the five instances, both paths received the same public targets through `DualArm.execute_joint_trajectory` with joint replay disabled. Each pair used the same GPU and fresh simulators. Scores were 100 on both sides and termination and physics ticks matched in all five pairs. The largest absolute discrepancy in measured joint or gripper values after a command block was below 0.00000008. Initial camera frames varied slightly. The largest mean absolute RGB difference after resizing to 32 × 24 was 0.72 on a 0–255 scale. These controls exercise the ordinary motion and scoring paths independently of the model. See the [paired SDK records](https://huggingface.co/datasets/walawalagoose/mind2act-parity-experiments/blob/8456896bbdbc854c01d29700eb00c12ef97f3996/adapters/mind2act/oracle/sdk.json). The agent runs followed different action sequences. For example, in the first scored PR1/easy pair the standalone client made four motion requests and finished in 792 ticks. The Harbor client made 35 requests and exhausted all 3,008 ticks. The controls support consistent execution of identical commands. They cannot identify every source of variation in separately sampled model sessions.

The [reference runner](https://github.com/walawalagoose/Mind2Act_World/tree/a616263ca7fe6113fe2a31f80e3ec44aab9e729b/harbor-reference) provides the standalone and Harbor commands, the matched configuration and an offline score verifier. Both paths used [Harbor 0.28.0 tooling](https://github.com/harbor-framework/harbor/tree/956fcb575dcc0cc21810c18445f68f38a4efb22a) for the comparison environment. The standalone path invokes the simulator and device client directly. All 70 valid sessions requested `deepseek-v4.1-flash` through 2077 AI. Claude Code used 150 turns, 1,800 seconds, an 8,192-token output cap and adaptive thinking with high effort. The same per-trial settings file sends reminders from 900 seconds, requests a final answer at 1,350 seconds and denies new tool calls from 1,500 seconds. The evidence records a reminder in all 35 Harbor sessions.

See [structured results](parity_experiment.json) and the [evidence PR](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/374). Estimated cost is **$3.96** including checks and one infrastructure attempt without a recoverable outcome. This uses reference token rates. Actual provider billing was unavailable.

To check the reported comparison offline, download the [evidence directory](https://huggingface.co/datasets/walawalagoose/mind2act-parity-experiments/tree/8456896bbdbc854c01d29700eb00c12ef97f3996/adapters/mind2act) and the [reference scripts](https://github.com/walawalagoose/Mind2Act_World/tree/a616263ca7fe6113fe2a31f80e3ec44aab9e729b/harbor-reference). From the reference directory, run `python3 -I -B verify_results.py "$EVIDENCE" --datasets "$DATASETS"`. Set `EVIDENCE` to `adapters/mind2act` in the evidence and `DATASETS` to `datasets` in the task repository. The dataset argument is optional.

For a new paired check, set the paths from the installation example, set `OUT` to a private result directory, and run the following from the reference directory with Python 3.12 and PyYAML 6.0.3. The first command validates inputs offline. The loop makes two billable agent runs. The runner prompts for the gateway credential.

```bash
python3 -B run_comparison.py --data "$DATA" --tasks "$TASKS" --runtime "$RUNTIME" --check
for side in original harbor; do
  python3 -B run_comparison.py --data "$DATA" --tasks "$TASKS" --runtime "$RUNTIME" \
    --cell PR1/easy --gpu 0 --side "$side" --out "$OUT/check/pr1-easy/$side"
done
```

Repeat for the other four instances. Then run six scored repetitions with fresh output directories on both sides. See the [matched protocol](https://github.com/walawalagoose/Mind2Act_World/tree/a616263ca7fe6113fe2a31f80e3ec44aab9e729b/harbor-reference#matched-protocol) for details.

## Notes & Caveats

- **Scope.** The upstream Agent track uses a cuRobo planner and a different interface and wall limit. These scores are **not comparable with the upstream Agent leaderboard**. The sample omits the CP family. The six summaries combine existing repetitions from matched batches. No provider seed was guaranteed.
- **Version alignment.** Both sides of each model comparison ran the same simulator and client. The current server additionally records the effective execution switches. Historical model receipts report the runner settings and the measured budget. The [control results](https://huggingface.co/datasets/walawalagoose/mind2act-parity-experiments/tree/8456896bbdbc854c01d29700eb00c12ef97f3996/adapters/mind2act/oracle) include the new simulator-side fields. The release-v1.0.2 camera update affects P2 only. All five comparison scene hashes are unchanged.
- **Budgets.** `task_policy_limits(spec, "agent")` supplies the limit for each task. The [evidence](https://huggingface.co/datasets/walawalagoose/mind2act-parity-experiments/tree/8456896bbdbc854c01d29700eb00c12ef97f3996/adapters/mind2act/oracle) lists every effective limit and the ticks consumed. F2/hard finished after 20,842 of 201,840 ticks. All 90 replays reached reward 1.0 without a tick override, including the three updated P2 instances.
- **Stopping.** An early stop or a turn limit still receives the valid final score. If the agent sends no action, the simulator holds its current state for one 30 Hz row (four ticks) so the scorer has a post-physics sample. 90 nop trials produced valid outcomes, including 4 nonzero scores. The forced Harbor timeout on PR1/easy returned `policy_stop`, `valid=true`, score 11.25 and reward 0.1125.
- Harbor 0.28.0 [collects the simulator output before starting verification](https://github.com/harbor-framework/harbor/blob/956fcb575dcc0cc21810c18445f68f38a4efb22a/src/harbor/trial/single_step.py#L37-L53). The [collect command](https://github.com/harbor-framework/harbor/blob/956fcb575dcc0cc21810c18445f68f38a4efb22a/src/harbor/trial/trial.py#L1637-L1652) has its own 330-second timeout, allowing 30 seconds beyond the default 300-second polling window in [finalize.sh](src/mind2act/runtime/docker/sim/finalize.sh). The verifier then gets a [separate 300 seconds](https://github.com/harbor-framework/harbor/blob/956fcb575dcc0cc21810c18445f68f38a4efb22a/src/harbor/trial/single_step.py#L96-L107) for grading. If collection leaves no valid outcome, grading fails without a reward.
- **Invalid outcomes.** The official contract classifies `wall_timeout`, `error`, `killed` and `resource_limit` as infrastructure failures. A missing or invalid outcome produces no reward. Keep the failure ledger separate from valid zeros. A Harbor agent timeout can coexist with a valid verifier reward.
- **Source compatibility.** The PR4–PR6 compatibility step changes only the scoring-version label required by v1.0.7. The original scene files and hashes are preserved. See [provenance](PROVENANCE.md).

## Installation / Prerequisites

Use Linux, Python 3.12, uv, Git, curl, zstd, Docker Compose v2 with BuildKit, NVIDIA Container Toolkit and one RTX-capable GPU per active simulator. Use Isaac Sim 5.1 under NVIDIA's terms. Run these commands in `src/mind2act/` from the [adapter PR](https://github.com/harbor-index/adapters/pull/95) on the GPU host. The commands build local images. They do not require a separate server source repository.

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
  BASE_IMAGE=m2a-base:isaac51-v107-final-20261211 bash docker/build.sh sim m2a-sim:isaac51-v107-harbor-r2
  bash docker/build.sh client m2a-client:e259d15-v107-final-20261211
)
```

`fetch --archives` downloads the selected public scene archives and fixed oracle actions. No training videos or HDF5 demonstrations are needed. The data and runtime commands expect new output directories. The data command makes the newly exported public files readable by simulator UID 1234. The simulator mounts only that directory, read-only. Custom `--client-image` and `--simulator-image` values change the task digests.

## Troubleshooting

- **Download errors.** Rerun fetch to reuse verified archives. On networks requiring a mirror, add `--hf-endpoint https://hf-mirror.com`. All downloads are anonymous and checked against the same pins. A mirror can lag a newly published revision.
- **Digest mismatch.** Check the [source lock](src/mind2act/sources.lock.json), the release and the layout identifier. Ensure Git preserves the original robot description bytes.
- **Readiness failure.** Check GPU availability, memory, renderer support and read-only scene mounts. Retry only after verifying that the simulator never produced a valid outcome. Reduce concurrency if the host is saturated.
- **Missing reward.** Check the collected simulator outcome and `grade.json`. Verify that the default tick limit is active, the client IP is bound and only the oracle has joint replay enabled. Pair each job with its matching overlay.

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
