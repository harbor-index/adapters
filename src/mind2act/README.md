# Mind2Act World adapter for Harbor

## Overview

This adapter generates 90 public training instances from [Mind2Act World](https://github.com/Mind2Act-Benchmark/Mind2Act_World), one for each combination of 30 task types and three difficulty levels. Held-out data is excluded. The agent interacts with a dual-arm robot through the HTTP device SDK. A separate verifier converts the official 0–100 score to a Harbor reward in [0, 1]. The pinned instance map contains 1,800 training and 900 validation records. This release leaves out the other 1,710 training records and all 900 validation records.

[Adapter PR](https://github.com/harbor-index/adapters/pull/95) · [Task dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/379) · [Oracle actions](https://huggingface.co/datasets/walawalagoose/mind2act-harbor-oracles/tree/fe10b9ecf1eb4be5be437b4039a6a523b2d585db) · [Parity and control evidence](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/374) · [Archived comparison runner](https://github.com/walawalagoose/Mind2Act_World/tree/6f6fe0f797790730842ee04d79b7120ae9721148/harbor-reference)

## What is Mind2Act World?

[Mind2Act World](https://mind2act-world.com) evaluates perception, memory, reasoning and manipulation with a simulated ARX X5 robot. Tasks range from adjusting a slider to planning an action from visual and temporal cues. The [v1.0.7 evaluator](https://github.com/Mind2Act-Benchmark/Mind2Act_World/releases/tag/v1.0.7) loads the scene, runs the physics, decides when the episode ends and computes the score.

## Adapter Features

- **Device interface.** The bundled [server and SDK](src/mind2act/runtime/) expose instructions, camera calibration, three RGB cameras, measured robot state and device tools. `POST /robot/trajectory` accepts 1–300 rows per request. Physics runs at 120 Hz and control at 30 Hz. Reading observations does not advance physics.
- **Isolation.** A dedicated simulator service receives one GPU and mounts the public data read-only. The client has no GPU, evaluator, solution mount or live score. A per-run bearer token authorizes device requests and the first authenticated client address claims the session. The simulator exposes no reset or grading endpoint. Only readiness is public.
- **Oracle.** The [pinned bundle](https://huggingface.co/datasets/walawalagoose/mind2act-harbor-oracles/tree/fe10b9ecf1eb4be5be437b4039a6a523b2d585db) contains 76 unchanged public demonstration sequences and 14 sequences adapted offline with simulator feedback. Replay uses fixed actions. An explicit oracle overlay enables `POST /robot/joints`. The default task disables this route and ignores host exports for the joint switch and tick override.
- **Scoring.** Harbor runs `finalize.sh` in the simulator, collects the outcome, then grades it in a separate no-network verifier. The simulator records the effective budget, override, joint switch and IP binding in `outcome.json`. The verifier compares the recorded joint switch with its independent job authorization, checks the other settings and preserves fractional reward. Missing telemetry or a mode mismatch produces no reward file.
- **Scenario 2 agent.** The [standalone fork](https://github.com/walawalagoose/Mind2Act_World/tree/6f6fe0f797790730842ee04d79b7120ae9721148/harbor-reference) runs Claude Code on the same device interface outside Harbor. The two paths share a client image, the instruction, allowed tools, decoding configuration, model gateway and [clock hooks](src/mind2act/parity-settings.json). The upstream evaluator supplies both scores.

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

The pairing rule uses the requested `deepseek-v4.1-flash` model, instance, batch, source round, agent and settings. We keep the first valid result for each side, including zeros and early stops. For each instance we take the first six pairs in source order from the five comparison batches. Separate diagnostic sessions do not enter the comparison. E2/easy uses rounds 1–3 of batch 3 and rounds 1–3 of batch 4. The first standalone attempt in batch 4 round 1 timed out without an outcome. Its replacement and the first Harbor attempt both scored zero and count in repetition 4. Every instance contributes source rounds 1–3 from each of two batches. The [source coordinates](https://huggingface.co/datasets/walawalagoose/mind2act-parity-experiments/blob/d45e3bcd93a8e6544a54fa5e93501401845c07ba/adapters/mind2act/results_collection/summary.json) list every slot.

The ten check sessions are separate from the 60 scored sessions. Each repetition averages five equally weighted scores. We compute sample SEM as the sample standard deviation of those six means divided by √6.

The standalone repetition means were 24.20000, 25.40000, 61.14484, 2.85000, 2.89255 and 8.33105. Harbor returned 27.05941, 30.64724, 9.27139, 1.05105, 20.00000 and 20.00000. The [Harbor criterion](https://github.com/harbor-index/adapters/blob/197a6d264e1a0fa4fd5cb321142d96bd7d0685a2/docs/adapters.mdx#matching-criterion) uses the intersection of the **observed run ranges**. The SEM intervals below are descriptive.

| Repetitions | Standalone mean ± SEM | Harbor mean ± SEM | Run range overlap | Mean ± SEM overlap |
| --- | ---: | ---: | ---: | ---: |
| All six | 20.80 ± 9.05 | 18.00 ± 4.52 | 2.85–30.65 | 13.48–22.53 |
| 1–3 | 36.91 ± 12.12 | 22.33 ± 6.61 | 24.20–30.65 | 24.795–28.935 |
| 4–6 | 4.69 ± 1.82 | 13.68 ± 6.32 | 2.85–8.33 | None |

Across 30 individual pairs the standalone minus Harbor difference averaged +2.80 points (sample SD 49.15, SEM 8.97, range −100 to +100). DR2/easy and DR2/hard differ in opposite directions. PR1/easy went from 100 on all three standalone trials in batch 1 to 11.25, 14.46 and 29.10 in batch 2. Harbor went from 21.80, 25.19 and 29.15 to 0, 100 and 100. This small retrospective sample cannot establish task-level or benchmark-wide equivalence.

<details>
<summary>Receipt audit for the same six repetitions</summary>

Both sides requested the same 2077 AI alias, `deepseek-v4.1-flash`. This comparison does not establish parity on a single dated snapshot. Harbor approval of this limitation is pending. For traceability, the response suffixes `261017`, `260910` and `261214` occurred in 22, 5 and 3 scored standalone sessions and 23, 4 and 3 scored Harbor sessions, respectively. All five checks per side returned `261017`. The returned model suffixes matched in 29 of 30 scored pairs. In E2/easy repetition 4 (batch 4, round 1), the standalone retry started 20,158.578 seconds (about 5 h 36 min) after the Harbor run and returned `deepseek-v4-1-flash-260910`, while Harbor returned `deepseek-v4-1-flash-261017`. Both scored zero, leaving the aggregate means and SEMs unchanged. Counts and conditional means are in `results_collection/summary.json`. Pairing uses the requested configuration throughout. The two three-run windows above are sensitivity checks on the same data.

</details>

**Same-action check (r3 controls).** On each of the five instances, both paths received the same public targets through `DualArm.execute_joint_trajectory` with joint replay disabled. Each pair used the same GPU and fresh simulators. Scores were 100 on both sides and termination and physics ticks matched in all five pairs. The largest absolute discrepancy in measured joint or gripper values after a command block was below 0.00000008. Initial camera frames varied slightly. The largest mean absolute RGB difference after resizing to 32 × 24 was 0.59 on a 0–255 scale. These controls exercise the ordinary motion and scoring paths independently of the model. See the [paired SDK records](https://huggingface.co/datasets/walawalagoose/mind2act-parity-experiments/blob/d45e3bcd93a8e6544a54fa5e93501401845c07ba/adapters/mind2act/oracle/sdk.json). The agent runs followed different action sequences. For example, in the first scored PR1/easy pair the standalone client made four motion requests and finished in 792 ticks. The Harbor client made 35 requests and exhausted all 3,008 ticks. The controls support consistent execution of identical commands. They cannot identify every source of variation in separately sampled model sessions.

**Cross-build check.** The same five motion sequences also ran on the measured Harbor build. For each task the measured and r3 builds used the same GPU. They matched on the initial robot state, score (100), termination and physics ticks. Maximum absolute joint or gripper error was below 0.00000008 after each command block. The image comparison is less uniform. The first E2/easy wrist images differed by 38.29 and 41.04 in mean absolute RGB error on a 0–255 scale after BOX resizing to 32 × 24. The other four cases stayed below 0.59. Across 14 additional cold starts (seven pairs), the initial robot state matched and only the `devices` field (SDK archive manifest) differed in the public task specification. The largest camera error across each of the three new E2/easy pairs was 0.05, 0.67 and 0.73 respectively. The maximum over all seven pairs was 1.14. Repeating the capture three seconds later in the same session gave zero difference at this resolution. This check supports equivalent execution for these targets. The observations need not be pixel-identical, and the check cannot establish equal model behavior.

The [reference runner](https://github.com/walawalagoose/Mind2Act_World/tree/6f6fe0f797790730842ee04d79b7120ae9721148/harbor-reference) provides the standalone and Harbor commands, the matched configuration and an offline score verifier. Both paths used [Harbor 0.28.0 tooling](https://github.com/harbor-framework/harbor/tree/956fcb575dcc0cc21810c18445f68f38a4efb22a) for the comparison environment. The standalone path invokes the simulator and device client directly. All 70 valid sessions requested `deepseek-v4.1-flash` through 2077 AI. Claude Code used 150 turns, 1,800 seconds, an 8,192-token output cap and adaptive thinking with high effort. The same per-trial settings file sends reminders from 900 seconds, requests a final answer at 1,350 seconds and denies new tool calls from 1,500 seconds. The evidence records a reminder in all 35 Harbor sessions.

The CLI passed `MAX_THINKING_TOKENS=1024` on both paths. Recorded API requests used adaptive high effort. Treat 1,024 as a CLI setting, with no verified fixed limit on reasoning tokens. Harbor [appends `WebSearch,WebFetch`](https://github.com/harbor-framework/harbor/blob/956fcb575dcc0cc21810c18445f68f38a4efb22a/src/harbor/agents/installed/claude_code.py#L98-L100) to `Agent,Task` when `disable_web_search` is true. The standalone CLI supplies all four explicitly. An offline Harbor 0.28.0 check loaded this YAML through `JobConfig` and `AgentFactory` and verified the generated settings upload, three hooks, appended prompt and CLI options with command execution disabled. Initial system and tool fingerprints match across all sessions. Four sessions changed their tool schema following `ToolSearch`. The request counters report these transitions.

See [structured results](parity_experiment.json) and the [evidence PR](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/374). Reported usage totals **$4.01** at reference rates, including checks and two standalone attempts without an outcome. A PR2/medium check failed while collecting results and the E2/easy attempt above timed out. Charges for unreported usage are unknown.

Six scored sessions each had one request without a completed response. All six produced valid simulator outcomes. The DR2/hard standalone job took 1,822.758 s between the published timestamps. The CLI reported 1,753.634 s, within the 1,800 s limit. The job timer also covers setup and collection.

| Session ID | Completed / requested | Request error |
| --- | ---: | --- |
| `batch-1-r2-dr2-easy-original-a01` | 54 / 55 | RemoteDisconnected |
| `batch-4-m4r1-dr2-hard-original-a01` | 15 / 16 | TimeoutError |
| `batch-4-m4r1-dr2-hard-harbor-a01` | 16 / 17 | TimeoutError |
| `batch-4-m4r1-e2-easy-harbor-a01` | 13 / 14 | TimeoutError |
| `batch-5-m5r1-dr2-easy-harbor-a01` | 17 / 18 | TimeoutError |
| `batch-5-m5r3-dr2-easy-harbor-a01` | 17 / 18 | TimeoutError |

To check the reported comparison offline, download the [evidence directory](https://huggingface.co/datasets/walawalagoose/mind2act-parity-experiments/tree/d45e3bcd93a8e6544a54fa5e93501401845c07ba/adapters/mind2act) and the [reference scripts](https://github.com/walawalagoose/Mind2Act_World/tree/6f6fe0f797790730842ee04d79b7120ae9721148/harbor-reference). From the reference directory, run `python3 -I -B verify_results.py "$EVIDENCE" --datasets "$DATASETS"`. Set `EVIDENCE` to `adapters/mind2act` in the evidence and `DATASETS` to the [archived r3 task export](https://github.com/walawalagoose/harbor-datasets/tree/a4c9d309729d51b53c16c889c73d5d9e47968480/datasets). The dataset argument is optional. Add `--adapter "$ADAPTER"` with `ADAPTER` set to the [r3 source](https://github.com/walawalagoose/adapters/tree/e3bb75fe9453bcf9d8dc8a1ff05930382d278a9c/src/mind2act) to check the runtime inventory. Download all three `receipts.zip` files with the JSON records and keep them compressed. The verifier checks the original outcomes, Harbor job summaries, grades and rewards, selected trial fields and per-request counts. With the dataset argument it also recomputes all 95 Harbor payload digests and checks the ownership markers separately. The public files omit host configuration, dialogue, reasoning and tool arguments.

To inspect the official evaluator and action files without downloading scenes, put the public wheel and oracle ZIP in the same directory. Set `INPUTS` to that directory and append `--inputs "$INPUTS"` to the command with `--adapter`.

For a new paired check, set the paths from the installation example, set `OUT` to a private result directory, and run the following from the r4 reference directory (the live runner uses `deployment.json` with r4 image tags and task checksums) with Python 3.12 and PyYAML 6.0.3. The first command validates inputs offline. The loop makes two billable agent runs. The runner prompts for the gateway credential.

```bash
python3 -B run_comparison.py --data "$DATA" --tasks "$TASKS" --runtime "$RUNTIME" --check
for side in original harbor; do
  python3 -B run_comparison.py --data "$DATA" --tasks "$TASKS" --runtime "$RUNTIME" \
    --cell PR1/easy --gpu 0 --side "$side" --out "$OUT/check/pr1-easy/$side"
done
```

Repeat for the other four instances. Then run six scored repetitions with fresh output directories on both sides. See the [matched protocol](https://github.com/walawalagoose/Mind2Act_World/tree/6f6fe0f797790730842ee04d79b7120ae9721148/harbor-reference#matched-protocol) for details.

## Notes & Caveats

- **Scope.** The upstream Agent track uses a cuRobo planner and a different interface and wall limit. These scores are **not comparable with the upstream Agent leaderboard**. The sample omits the CP family. The six summaries combine existing repetitions from matched batches. No provider seed was guaranteed.
- **Version alignment.** Both model paths used the measured simulator `b5017c0b` and client `003e7395`. All 35 Harbor job locks match their original task digests. The simulator at `5fa864ff` added an `execution` record. The `r3` control build also hardens startup, synchronizes logging and includes source formatting and SDK maintenance. The five runtime scene hashes and all 544 evaluator files match. The [compatibility record](https://huggingface.co/datasets/walawalagoose/mind2act-parity-experiments/blob/d45e3bcd93a8e6544a54fa5e93501401845c07ba/adapters/mind2act/results_collection/compatibility.json) compares the image inventories and all five task definitions. The historical outcomes lack simulator-side switch telemetry. They are preserved as measured and cannot pass the current verifier without that telemetry. Only the control experiments ran on `r3`. No new model scores are claimed.
- **Scoring history.** The published model rewards were assigned by the pre-telemetry grader. All versions convert a valid official score to `score / 100`. The r4 offline check reproduced the 182 archived controls with their intended authorization and withheld rewards for all 182 reversed settings and 35 pre-telemetry outcomes. On [r4](https://huggingface.co/datasets/walawalagoose/mind2act-parity-experiments/tree/undefined/adapters/mind2act/r4), 90 fresh GPU oracle trials scored 100/100 and all 90 no-action controls returned valid rewards. PR1/easy also passed the client-isolation and timeout checks. A deliberate replay-mode mismatch produced no verifier reward. The GPU checks used Harbor 0.28.0, Isaac Sim 5.1 and local RTX PRO 5000 GPUs. They used the pinned simulator base and a network-disabled client rebuild from the verified CLI and package cache. No model sessions were rerun.
- **Grader comparison.** As an independent check on reward conversion, we ran the [original grader](https://github.com/walawalagoose/adapters/blob/a560656ca8ee869df024a79744856a231cfdaf0f/src/mind2act/src/mind2act/task-template/tests/grade.py) and the r3 grader on each archived Harbor `outcome.json` in a fresh directory. We supplied no extra fields. The original grader reproduced 35/35 historical model rewards. The r3 grader withheld all 35 for lack of execution settings. Both reproduced the recorded rewards on all 182 r3 controls (90 replays, 90 no-action runs, timeout and isolation). This compares conversion of an existing simulator score, independently of simulator behavior.
- **Budgets.** `task_policy_limits(spec, "agent")` supplies the limit for each task. The [evidence](https://huggingface.co/datasets/walawalagoose/mind2act-parity-experiments/tree/d45e3bcd93a8e6544a54fa5e93501401845c07ba/adapters/mind2act/oracle) lists every effective limit and the ticks consumed. F2/hard finished after 20,842 of 201,840 ticks. All 90 replays reached reward 1.0 without a tick override, including the three updated P2 instances.
- **Stopping.** A valid early stop or turn limit keeps its official score. Without any action the simulator holds the current state for four ticks so that the scorer receives a post-physics sample. The 90 no-action trials produced valid outcomes, including 4 nonzero scores. The smallest (PR2/medium) is approximately 0.00001449 and rounds to 0.00. A forced PR1/easy timeout produced `policy_stop`, `valid=true`, score 11.25 and reward 0.1125.
- **Startup retries.** On `r2`, two DR3/medium no-action attempts and one DR3/hard oracle attempt failed health checks before producing outcomes. They were retried and never assigned scores. On `r3`, one DR3/easy replay and two no-action starts (DR3/easy and DR3/hard) failed the health check without collected outcomes. The retries used staggered starts and each yielded one valid result. The r2 and r3 records are in `oracle/infrastructure.json`. On r4, the first DR3/hard oracle and CP04/easy no-action launches failed readiness before agent execution and produced no outcomes. Each passed on one separate retry with unchanged settings.
- Harbor 0.28.0 [collects the simulator output before starting verification](https://github.com/harbor-framework/harbor/blob/956fcb575dcc0cc21810c18445f68f38a4efb22a/src/harbor/trial/single_step.py#L37-L53). The [collect command](https://github.com/harbor-framework/harbor/blob/956fcb575dcc0cc21810c18445f68f38a4efb22a/src/harbor/trial/trial.py#L1637-L1652) has its own 330-second timeout, allowing 30 seconds beyond the default 300-second polling window in [finalize.sh](src/mind2act/runtime/docker/sim/finalize.sh). The verifier then gets a [separate 300 seconds](https://github.com/harbor-framework/harbor/blob/956fcb575dcc0cc21810c18445f68f38a4efb22a/src/harbor/trial/single_step.py#L96-L107) for grading. If collection leaves no valid outcome, grading fails without a reward.
- **Invalid outcomes.** The official contract classifies `wall_timeout`, `error`, `killed` and `resource_limit` as infrastructure failures. A missing or invalid outcome produces no reward. Keep the failure ledger separate from valid zeros. A Harbor agent timeout can coexist with a valid verifier reward. The verifier clears stale diagnostics and rewards first. It rejects malformed or nonfinite outcomes and noninteger tick counts. Optional scoring details can be omitted with a warning when unreadable.
- **Source compatibility.** The PR4–PR6 compatibility step changes only the scoring-version label required by v1.0.7. The original scene files and hashes are preserved. See [provenance](PROVENANCE.md).
- **Network compatibility.** The task overrides `harbor-docker-egress-control-sidecar` and mounts [gost.yaml](src/mind2act/task-template/environment/gost.yaml) at `/opt/egress-sidecar/gost.yaml`. It retains `so_mark: 114514` and `/opt/egress-sidecar/allowlist.txt`, with `readTimeout: 1800s` for long replays. Recheck the service name, routing mark, allowlist and egress isolation when changing Harbor versions.

## Installation / Prerequisites

Use Linux, Python 3.12, uv, Git, curl, zstd, Docker Compose v2 with BuildKit, NVIDIA Container Toolkit and one RTX-capable GPU per active simulator. Use Isaac Sim 5.1 under NVIDIA's terms. Run these commands in `src/mind2act/` from the [adapter PR](https://github.com/harbor-index/adapters/pull/95) on the GPU host. The commands build local images. They do not require a separate server source repository. The standard Docker build needs a working Docker network and access to public package registries. The [source record](PROVENANCE.md) describes the independent offline check.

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
