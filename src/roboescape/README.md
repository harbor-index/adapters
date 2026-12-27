# RoboEscape on Harbor

## Overview

Opening the final door alone is not enough to complete a RoboEscape task successfully. The robot must exit the facility in its entirety and use its arm to press the confirmation button outside. This adapter converts the [100 released RoboEscape levels](https://huggingface.co/FudanCVL/RoboEscape/tree/09e972677244e83b437f7c4c903a3b011c831b60/levels) into Harbor tasks on a one-to-one basis, preserving the original English robot instructions, the ordering of camera views, the action budget for each level and the physics-based goal check.

| Split | Levels | Purpose |
|---|---:|---|
| `full` | 100 | All 20 levels in each of Basic, Easy, Medium, Hard and Pro |
| `parity` | 5 | A fixed subset of Basic for a paired comparison of the two harnesses |

The five comparison levels belong to the 100 tasks in `full`. The [live comparison](https://huggingface.co/datasets/Zzz0918/roboescape-parity-experiments/tree/dfed25aab6ac3cb6bcf8a3039706b2909eb9a239/adapters/roboescape/live-6ad901a) ran on the updated verifier and shell interface. All [100 Oracle trials](https://github.com/ZZongzheng0918/adapters/blob/83e1c06297afd2a072719fd5f6cb6cbd3471eff7/harbor-0.28.0/2026-12-23/oracle-verified.csv) passed on adapter `779d907` and the [submitted tasks at a1437cf](https://github.com/harbor-framework/harbor-datasets/tree/a1437cfa5bb55ebe059b4ee6ec763a39e8a1cc4d/datasets/roboescape), including `gen-421-0173`. Each tier passed 20/20. Up to three GPUs completed the run in 24 h 17 min, totaling 69.28 trial hours with cached Isaac Sim assets and no model API charges.

## What is RoboEscape?

[RoboEscape](https://fudancvl.github.io/robotics/roboescape/) benchmarks agents controlling a Panda arm mounted on an Omron mobile base in NVIDIA Isaac Sim. Visual observations come from two scene cameras and one wrist camera. Using these observations, the agent must determine the appropriate course of action, navigate with the mobile base and manipulate objects. For instance, a key may need to be carried in the robot's basket for later use in a different room.

Changes in the physical environment are recorded by the [upstream implementation](https://github.com/FudanCVL/RoboEscape/tree/3dd809206a3cfd6d7e3f17fd32c1028b47d52246). Escape success is determined by the simulator, while progress is estimated separately by a planner based on the final state. Neither relies on a language-model judge.

## Adapter Features

- **Stable inputs.** Each YAML file is validated by the generator against the SHA-256 digest stored in [levels.json](src/roboescape/levels.json). For example, the upstream level `gen-602-0000` maps to `fudancvl/roboescape-gen-602-0000`. The task instruction permits up to 380 robot calls, with the final `finish` included in that budget.
- **Same observation and action interface.** Observations consist of three RGB views arranged in left, right and wrist order. The robot exposes six tools: `observe`, `base`, `arm`, `gripper`, `wait` and `finish`. An isolated offline shell is also made available by the controller for image analysis. The shell receives observations but cannot access simulator files, model credentials or the verifier.
- **Paired agent.** The two harnesses share `roboescape-responses@0.1.0`, which calls `gpt-6.2-sol` through the Responses API with medium reasoning effort, a maximum of 4,096 output tokens per response and a single tool call at a time. When a response reports an input token count above 60,000, the controller keeps the 12 most recent complete tool exchanges. Robot requests and shell calls are tracked separately. Because rejected requests are included in the controller's count, that count may exceed the number of actions accepted by the simulator.
- **Independent grading.** The agent runs as `player`. A separate `simulator` account owns the physics session and its private output directory. The root verifier stops remaining player processes, clears stale outputs, and closes the attempt over a local socket. It checks the level digest, action log and verdict before writing the binary reward to `/logs/verifier/reward.txt` and supplementary metrics to `/logs/verifier/metrics.json`. An idle agent receives zero. Missing or inconsistent evidence for a started session raises an error.
- **Reference solution.** The privileged planner and reference controller operate the robot through its actuators and are not involved in model evaluation runs. The reference check reports only whether the robot escaped.

## Generated Task Structure

```text
datasets/roboescape/
└── roboescape-gen-602-0000/
    ├── task.toml
    ├── instruction.md
    ├── environment/
    │   ├── Dockerfile
    │   ├── docker-compose.yaml
    │   ├── robot.py
    │   ├── server.py
    │   └── level/gen-602-0000.yaml
    ├── solution/
    │   ├── solve.sh
    │   └── controller.sh
    └── tests/
        ├── test.sh
        └── score.py
```

For every level, the generator renders a separate instance of [task-template](src/roboescape/task-template). A root-level `dataset.toml` is also required for the published dataset, but local generation is limited to the individual task directories.

## Run Evaluation / Harness

### Registry

Once the Harbor team has published the dataset, the registry can be used to evaluate the reference solution across the full dataset or on an individual registered task. The proposed namespace is `fudancvl`. Before running the following commands, accept the Isaac Sim license and complete the installation described below.

```bash
harbor run -d fudancvl/roboescape -a oracle -n 1 --max-retries 0
harbor run -t fudancvl/roboescape-gen-602-0000 -a oracle -n 1 --max-retries 0
```

### Standard Harbor agents

Harbor can install dependencies during setup. During execution, the task adds no hosts to Harbor’s inference allowlist. In a separate [installed-agent check](https://huggingface.co/datasets/Zzz0918/roboescape-parity-experiments/blob/dfed25aab6ac3cb6bcf8a3039706b2909eb9a239/adapters/roboescape/live-6ad901a/installed-agent.md), Harbor 0.28.0 ran Codex CLI 0.177.3 with GPT-6.2 Sol on `gen-602-0000`. The short test instruction asked for an observation, image inspection, one small motion and termination. Codex opened the three-view JPEG, moved the base and finished. The physics verifier returned a valid reward of 0 and progress of 0.25. This check used cached CLI files and matching helpers. The first attempt lacked a helper and stayed idle. Neither attempt enters the parity table.

On 22–23 December, Harbor 0.28.0 ran its built-in `claude-code` agent with preinstalled Claude Code 2.1.347 and local Qwen3.5 4B on all five Basic parity levels. The original task instructions and tool budgets were unchanged. All five received valid physics grades. None escaped. Mean progress was 5%, with 25% on `gen-602-0000` and zero on the other four. The simulator recorded 1,327 robot calls. The CLI received 585 image blocks. These trials tested the shell interface and incurred no model API charges. They did not use the hosted Claude model or enter the paired comparison.

Two invalid attempts are recorded separately. A local template error interrupted 602. On 608 the cached Python could not run a cleanup helper as the player. The replacement used the image's Python for verification and kept the original simulator environment. Its 12 successful CLI result events came from scheduled wakeups within one Harbor trial. We checked the original Harbor result and all 330 actions after the launcher's single-event assertion failed. Each level contributes its first valid grade.

[Per-level results](https://github.com/ZZongzheng0918/adapters/blob/83e1c06297afd2a072719fd5f6cb6cbd3471eff7/harbor-0.28.0/2026-12-23/standard-trials.csv) · [Oracle and agent records](https://github.com/ZZongzheng0918/adapters/tree/83e1c06297afd2a072719fd5f6cb6cbd3471eff7/harbor-0.28.0/2026-12-23) · [Hugging Face copy](https://huggingface.co/datasets/Zzz0918/roboescape-parity-experiments/tree/33f45479fac79da3c13650b536a07334e5b9a0d5/adapters/roboescape/audit/harbor-0.28.0/2026-12-23)

Each task starts a local robot service. A shell agent can run `robot start` and poll `robot status` until the phase is `ready`. The first `robot observe` can also start the simulator. Startup can take several minutes. Use `robot help` for the motion arguments and limits. For example, after startup, run the following inside the task container.

```bash
robot observe
robot wait '{"seconds":0.2}'
robot finish
```

Each observation saves a three-view JPEG and state JSON under `observations/`. Keep the final call for `finish`. If the agent exits early, the verifier ends the session. Only an Oracle trial receives the reference controller in `/solution`. The service checks its permissions and SHA-256 before execution, and the verifier checks the controller and the two simulator reports before scoring a reference run.

### Local evaluation

All local evaluation commands should be executed from `src/roboescape` in the adapters repository, after generating the dataset according to the next section. Running one Basic task is a useful way to check the installation before launching the full set of 100 simulations.

```bash
harbor run -p datasets/roboescape/roboescape-gen-602-0000 -a oracle -n 1 --max-retries 0
harbor run -c run_roboescape.yaml
```

By default, the [job configuration](run_roboescape.yaml) runs the reference solution. Before aggregating rewards, check `reward_valid` and `exception_info` in each trial's `result.json`. A successful job process exit does not rule out errors during reference execution; any such errors still need to be investigated.

## Usage: Create Task Directories

```bash
cd src/roboescape
uv sync --locked
uv run roboescape --output-dir datasets/roboescape
```

The five-task comparison subset can be generated separately by specifying `--split parity` and a different output directory. This is handled by the reproduction script later in this README. For offline generation, set `--data-dir` to the release directory that contains `levels/`.

```bash
uv run roboescape --data-dir /path/to/RoboEscape/data \
  --task-ids gen-602-0000 gen-632-0000 --output-dir datasets/two-level-check
```

The `--output-dir` argument must be supplied, whereas `--split` defaults to `full`. Tasks can be specified through `--task-ids` using upstream IDs, local directory names or namespaced task names. The `--limit N` option selects the first N records from the selection. Only pass `--overwrite` when replacement of generated files is intended. Generation is halted if an input digest has changed.

## Comparison with Original Benchmark (Parity)

On 18 December 2026 (UTC), the [tested adapter](https://github.com/harbor-index/adapters/tree/6ad901ac114436f24cc0cdc3890d9e0f32bfddc3/src/roboescape) and [generated tasks](https://github.com/harbor-framework/harbor-datasets/tree/5b6ae7403cfc3076dc75f39b7d0fe7727b151c01/datasets/roboescape) were evaluated in Isaac Sim on the same five Basic levels as the [earlier comparison](https://huggingface.co/datasets/Zzz0918/roboescape-parity-experiments/tree/9d3d49c87e970de09cfaaf403ccfb729f83d7f73/adapters/roboescape). This table uses only the [new live runs](https://huggingface.co/datasets/Zzz0918/roboescape-parity-experiments/tree/dfed25aab6ac3cb6bcf8a3039706b2909eb9a239/adapters/roboescape/live-6ad901a). Both arms use the same robot prompt, tool definitions and controller. The CLI instructions apply to shell agents.

The original harness escaped in 8 of 10 attempts and Harbor in 7 of 10. The two arms agreed on 9 of the 10 paired outcomes. In round 2 on `gen-631-0000`, the [original run](https://huggingface.co/datasets/Zzz0918/roboescape-parity-experiments/tree/dfed25aab6ac3cb6bcf8a3039706b2909eb9a239/adapters/roboescape/live-6ad901a/original_parity/trial2/gen-631-0000) reached the goal in 81 robot calls. The [Harbor run](https://huggingface.co/datasets/Zzz0918/roboescape-parity-experiments/tree/dfed25aab6ac3cb6bcf8a3039706b2909eb9a239/adapters/roboescape/live-6ad901a/harbor_parity/trial2/gen-631-0000) finished after 33 calls without reaching it. Neither robot tipped. Both verdicts count.

Only the 18 December rerun contributes to this table. Two rounds on five Basic levels provide limited evidence. The earlier 90% versus 70% comparison is historical. The eight interruptions, Oracle checks and installed-agent trials are excluded.

| Agent | Model | Metric | Runs per side | Levels per run | Original, mean ± SEM | Harbor, mean ± SEM |
|---|---|---|---:|---:|---:|---:|
| roboescape-responses@0.1.0 | gpt-6.2-sol | Escape rate | 2 | 5 | 80.00% ± 0.00% | 70.00% ± 10.00% |
| roboescape-responses@0.1.0 | gpt-6.2-sol | Mean progress | 2 | 5 | 80.00% ± 0.00% | 70.00% ± 10.00% |

To construct the subset, the UTF-8 release-relative paths of the Basic levels (e.g., `levels/basic/gen-602-0000.yaml`) are sorted in ascending order by their SHA-256 hashes, and the first five are selected. The outcomes of the paired attempts are listed below in **original / Harbor** order.

| Level | Robot budget | Round 1 | Round 2 |
|---|---:|---|---|
| `gen-602-0000` | 380 | pass / pass | pass / pass |
| `gen-631-0000` | 380 | pass / pass | pass / fail |
| `gen-632-0000` | 480 | pass / pass | fail / fail |
| `gen-608-0000` | 380 | pass / pass | pass / pass |
| `gen-605-0000` | 380 | fail / fail | pass / pass |

The original round means were 80% and 80%. Harbor scored 80% and 60%. The observed ranges touch only at 80% for each metric, satisfying the [inclusive range criterion](https://github.com/harbor-index/adapters/blob/main/docs/adapters.mdx#matching-criterion). With two rounds on five Basic levels, this gives limited information about variability and the other four tiers.

Each metric is averaged over the five tasks within a round. The reported value is the mean of the two round scores, with the standard error computed as their sample standard deviation divided by √2. [Upstream progress](https://github.com/FudanCVL/RoboEscape/blob/3dd809206a3cfd6d7e3f17fd32c1028b47d52246/scripts/analyze.py) assigns 1 to a solved task and 0 to an unreachable goal. In other cases, it represents the fraction of the initial shortest plan saved by the final state, clipped at zero. Both metric rows coincide here because all five unsuccessful episodes in the formal runs had zero progress.

### What was excluded

The [eight interrupted traces](https://huggingface.co/datasets/Zzz0918/roboescape-parity-experiments/tree/21e6fddfb7bdcf6c3d30d8dbe0327c55774e5678/adapters/roboescape/live-6ad901a/interrupted) and the [completed trials](https://huggingface.co/datasets/Zzz0918/roboescape-parity-experiments/tree/dfed25aab6ac3cb6bcf8a3039706b2909eb9a239/adapters/roboescape/live-6ad901a) are preserved separately. In Harbor round 1, [rb18p07](https://huggingface.co/datasets/Zzz0918/roboescape-parity-experiments/blob/21e6fddfb7bdcf6c3d30d8dbe0327c55774e5678/adapters/roboescape/live-6ad901a/interrupted/rb18p07/record.json) stopped before the next request with a connection-pool timeout. Its verifier still wrote provisional escape 0 and progress 0.75. The [pre-existing rule](https://github.com/harbor-index/adapters/blob/6ad901ac114436f24cc0cdc3890d9e0f32bfddc3/src/roboescape/README.md#recover-an-interrupted-round) excludes trials with agent exceptions. The completed replacement scored 1 for both metrics. Both values for the other provisional result, `rb18p18`, stayed at zero after replacement.

The overlap depends on this rule. As a sensitivity check, substituting both provisional results for their completed replacements yields Harbor escape rates of 60% and 60% and progress of 75% and 60%. Neither range reaches the original 80%. These figures are outside the formal comparison.

### How simulator failures affect scoring

When the robot stops on contact or cannot reach a requested arm pose, [the simulator](https://github.com/FudanCVL/RoboEscape/blob/3dd809206a3cfd6d7e3f17fd32c1028b47d52246/roboescape/serve.py#L154-L199) returns `control_error` with an observation. The call consumes budget and play can continue. A completed attempt without an escape counts as zero.

Even a valid `observe` call can raise an exception in `execute()` if the action log cannot be flushed. If the [service](src/roboescape/task-template/environment/server.py) enters `failed`, the verifier cannot seal the episode or publish a reward. Archive that attempt as an infrastructure error and investigate the cause. Exclude it from the denominator and count only the first valid completion of that slot. Report any reproducible action-triggered failure before interpreting the comparison.

No such failure appeared in the [10 scored Harbor trials](https://github.com/ZZongzheng0918/adapters/blob/83e1c06297afd2a072719fd5f6cb6cbd3471eff7/harbor-0.28.0/2026-12-23/trials.csv) (1,218 logged calls) or the [five installed-agent trials](https://github.com/ZZongzheng0918/adapters/blob/83e1c06297afd2a072719fd5f6cb6cbd3471eff7/harbor-0.28.0/2026-12-23/standard-trials.csv) (1,327 calls). These totals include `finish`. Both interrupted Harbor parity attempts stopped in the agent. These observations cannot rule out failures for other valid action sequences.

### Reproduce the two arms

Reproduction uses [the pinned source](https://github.com/FudanCVL/RoboEscape/tree/3dd809206a3cfd6d7e3f17fd32c1028b47d52246) together with [the pinned release](https://huggingface.co/FudanCVL/RoboEscape/tree/09e972677244e83b437f7c4c903a3b011c831b60). The generated Dockerfile checks out the specified source commit, while [reproduce.sh](reproduce.sh) builds the offline analysis image and prepares an identical set of five tasks for the two arms. To use locally available data, optionally set `ROBOESCAPE_DATA` to the absolute path of the offline data root before running preparation.

```bash
bash reproduce.sh prepare
```

The [default client](src/roboescape/budget.py) constructs a Responses POST. In the live runs, a [host-side shim](https://github.com/ZZongzheng0918/RoboEscape/blob/7366446692a1a48797d5a3dfcceac7ea259b740a/harbor_parity/transport/private_http18.py) forwarded it over a private SSH socket. After the first two level pairs, the workstation [relay](https://github.com/ZZongzheng0918/RoboEscape/blob/7366446692a1a48797d5a3dfcceac7ea259b740a/harbor_parity/transport/relay.py) called [the WebSocket session](https://github.com/ZZongzheng0918/RoboEscape/blob/7366446692a1a48797d5a3dfcceac7ea259b740a/harbor_parity/transport/ws18.py) to communicate with the provider. Both arms switched together. The [transport notes and offline checks](https://github.com/ZZongzheng0918/RoboEscape/tree/7366446692a1a48797d5a3dfcceac7ea259b740a/harbor_parity/transport) cover request reconstruction, reconnects and failure handling. The default script below runs directly over HTTPS.

The commands below **make paid API requests**. Provide `OPENAI_API_KEY` only on the controller host. Both arms should share a persistent SQLite database at `ROBOESCAPE_LEDGER`, which defaults to `~/.roboescape-sol.sqlite3`. Run one controller at a time. The two pilot commands are optional and excluded from the scores. The live rerun used only r1 and r2.

```bash
bash reproduce.sh original pilot
bash reproduce.sh harbor pilot
bash reproduce.sh original r1
bash reproduce.sh harbor r1
bash reproduce.sh original r2
bash reproduce.sh harbor r2
```

For the original arm, [native.py](src/roboescape/native.py) communicates with the upstream `roboescape.serve` process running in a fresh container and obtains the prompt and action budget from the upstream planner. The Harbor arm uses Harbor to load [agent.py](src/roboescape/agent.py) and execute each task's `tests/test.sh`. The two arms share [controller.py](src/roboescape/controller.py). Outputs are organized under `runs/<round>/<side>/`. For analysis, read the original `result.json` and each Harbor trial's `verifier/metrics.json`, including attempts that failed to escape. Restrict the formal analysis to the complete `r1` and `r2` groups. The round-level arrays are stored in [parity_experiment.json](parity_experiment.json).

### Recover an interrupted round

Stop the controller and confirm that no job is still writing to the round. Keep the same checkout, generated tasks, controller settings and `ROBOESCAPE_LEDGER`. Reconcile any outstanding request against the provider's usage records before restarting. If usage is unknown, leave the reservation in place and stop. Never clear the ledger to enable a retry.

For example, [the usage audit](https://huggingface.co/datasets/Zzz0918/roboescape-parity-experiments/blob/9d3d49c87e970de09cfaaf403ccfb729f83d7f73/adapters/roboescape/audit/usage.csv) lists `invalid-2314` with 69 returned usage records. Its interrupted slot was `r1-original-gen-608-0000`, the fourth level. The following example shows how to preserve the first three results with today's directory layout. Use a fresh archive ID for each interruption. Only move a directory after inspecting it and confirming it has no valid result.

```bash
(
    set -eu
    slot=runs/r1/original/gen-608-0000
    archive=runs/interrupted/invalid-2314
    mkdir -p runs/interrupted
    mkdir "$archive"
    mv "$slot" "$archive/attempt"
    printf '%s\n' "$slot" > "$archive/replacement-path.txt"
    bash reproduce.sh original r1 --plan
)
```

With the fifth level still unstarted, the offline plan prints only `gen-608-0000` and `gen-605-0000`. It checks the whole round first. It skips completed trials, including zero scores, and stops on partial or conflicting results. A Harbor trial needs a valid reward, no exception and matching verifier metrics. Review the plan and the remaining budget before running **the paid command** `bash reproduce.sh original r1 --resume`. The same flags work for `harbor`. A plain two-argument invocation still requires a new directory.

Keep the archive and its pointer with the audit. If a replacement is interrupted too, record the new archive ID against the same slot. Count only the final valid result for that slot in the paired score and retain usage from every attempt in the cost report.

[Adapter PR](https://github.com/harbor-index/adapters/pull/104) · [Dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/367) · [Parity PR](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/364) · [Historical harness](https://github.com/ZZongzheng0918/RoboEscape/tree/5a90b9b26ae3d3a1977f8da676a9152cf2fe70d1/harbor_parity) · [Live-run harness](https://github.com/ZZongzheng0918/RoboEscape/tree/1e6e90a1ca69600d5ff7fc653eb49051ef3928c2/harbor_parity) · [Current harness and transport archive](https://github.com/ZZongzheng0918/RoboEscape/tree/7366446692a1a48797d5a3dfcceac7ea259b740a/harbor_parity)

## Notes & Caveats

- **Revision scope.** The [updated task revision](https://github.com/harbor-framework/harbor-datasets/tree/a1437cfa5bb55ebe059b4ee6ec763a39e8a1cc4d/datasets/roboescape) uses a cleanup helper when Python lacks pidfd support or `pidfd_open` returns `ENOSYS`. A permission denial (`EPERM`) stops verification. The [unit test](tests/test_adapter.py) simulates that denial. The verifier still selects processes by the real player UID. A helper running under that UID signals the selected PIDs, so the kernel enforces permissions again at delivery. The fallback no longer infers identity from the ownership of a procfs entry. All 20 recorded verdicts retained their scores. The live table and the pinned offline rescoring instructions use the earlier tested revision. Eight [cleanup checks](https://github.com/ZZongzheng0918/adapters/tree/83e1c06297afd2a072719fd5f6cb6cbd3471eff7/harbor-0.28.0/2026-12-23) passed on a Rocky Linux 4.18.0-553 guest in QEMU. Four exercised a real ENOSYS response and four used a Python build without pidfd support. Isaac Sim ran on the Linux 6.8 host. A physical RHEL 8 deployment, seccomp EPERM and deliberate interference with the helper remain unverified.
- **Process roles.** A [Docker check](https://huggingface.co/datasets/Zzz0918/roboescape-parity-experiments/blob/33f45479fac79da3c13650b536a07334e5b9a0d5/adapters/roboescape/audit/harbor-0.28.0/2026-12-23/roles.json) passed the health check as configured, ran the agent as `player` in `/workspace` and verified as root. In a normal trial without the reference controller, the player could neither start the reference run nor seal the score. Reference execution relies on the controller file, permissions and digest. It has no additional caller-identity check.
- **Transport.** The [20 completed trials](https://github.com/ZZongzheng0918/adapters/blob/83e1c06297afd2a072719fd5f6cb6cbd3471eff7/harbor-0.28.0/2026-12-23/trials.csv) include transport labels. Sixteen have WebSocket markers. The four HTTPS labels are inferred from the two code paths and the [marker counts](https://github.com/ZZongzheng0918/adapters/blob/83e1c06297afd2a072719fd5f6cb6cbd3471eff7/harbor-0.28.0/2026-12-23/transport-markers.csv).
- **Trace checks.** The [published records](https://huggingface.co/datasets/Zzz0918/roboescape-parity-experiments/tree/dfed25aab6ac3cb6bcf8a3039706b2909eb9a239/adapters/roboescape/live-6ad901a) include the protocol, filtered traces and simulator verdicts. All 2,496 executed robot calls matched the recorded action order and arguments. Six rejected requests were excluded from executed calls. [Both scoring routes](https://huggingface.co/datasets/Zzz0918/roboescape-parity-experiments/blob/dfed25aab6ac3cb6bcf8a3039706b2909eb9a239/adapters/roboescape/live-6ad901a/cross-score-final.csv) agreed on escape and progress for every one of the 20 trajectories. Both use the upstream progress function. From the downloaded snapshot, run `python verify.py` to check digests and round statistics, then `python rescore.py /path/to/RoboEscape /path/to/harbor-datasets/datasets/roboescape` with trusted pinned checkouts to recompute the scores offline.
- **Failed attempts.** Eight [interrupted episodes](https://huggingface.co/datasets/Zzz0918/roboescape-parity-experiments/blob/dfed25aab6ac3cb6bcf8a3039706b2909eb9a239/adapters/roboescape/live-6ad901a/audit/interruptions.json) are outside the means. Six ended during transport or usage collection and two received API server errors. Two had provisional verifier scores after agent exceptions. Each affected slot was restarted separately, preserving all completed scores including zeroes. A separate SSH handshake failed before a task or request started.
- **One reference-controller change.** For the Easy level `gen-421-0173`, the upstream controller dropped the star twice during the final descent. [The level-specific solution](src/roboescape/solutions/gen-421-0173.sh) instead releases the aligned piece above the guide once its horizontal error is below 5 mm and its angular error is below 2°, allowing gravity to seat the piece. This modification leaves the original scene, physics and goal check intact. The affected level is not part of the model comparison subset, and the remaining 99 tasks retain the upstream controller. An unrelated early failure caused by missing DejaVu fonts was fixed by installing the required fonts.
- **Runtime differences.** The rerun used an RTX 3090, Isaac Sim 5.1.0, Python 3.11 in the simulator, Harbor 0.28.0 and read-only mounts for cached dependencies and assets. An SSH relay carried model requests. The relay disabled storage and checked for an exact history prefix before continuation. Image context compression used service defaults and may vary across transports. The reproduction script runs on the Docker host without the relay. A clean build from an empty cache remains unverified.
- **Cost.** [Returned usage](https://huggingface.co/datasets/Zzz0918/roboescape-parity-experiments/blob/dfed25aab6ac3cb6bcf8a3039706b2909eb9a239/adapters/roboescape/live-6ad901a/audit/usage.csv) for the live rerun totals an estimated USD 22.76, including USD 20.67 for the 20 scored episodes, USD 1.99 for interrupted attempts and USD 0.10 for both installed-agent checks. Earlier experiments account for USD 34.09. The cumulative estimate of USD 56.86 uses unrounded amounts and excludes 12 requests with unknown cost across both revisions, seven from this rerun. The reproduction ledger is a local safeguard. It does not limit provider billing.

## Installation / Prerequisites

The host environment requires Linux, an RTX-capable NVIDIA GPU with a compatible driver, NVIDIA Container Toolkit, Vulkan, Docker with Compose, `uv` and Python 3.12 for the host tools. Use Docker's private PID namespace for each task. Per-task resource requests are one GPU, eight CPUs, 32 GiB of memory and 64 GiB of storage. Begin by running a single simulation at a time. Building the image for the first time downloads the pinned upstream source, Isaac Sim packages and external assets.

The cached simulator environment used Python 3.11.15, Isaac Sim 5.1.0.0, jsonschema 4.26.0, PyYAML 6.0.2 and huggingface_hub 0.36.2. The generated Dockerfile uses Python 3.11.16 and pins the three supporting packages to those versions. A fresh build still depends on the availability of the upstream assets.

Consult the [Isaac Sim 5.1 installation and license requirements](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/installation/install_python.html) before proceeding. Set `OMNI_KIT_ACCEPT_EULA=YES` in the launch environment only after accepting the relevant terms. For consistency with the experiment, install the corresponding Harbor version and ensure that its CLI is on your PATH.

```bash
uv tool install --python 3.12 'harbor==0.28.0'
uv sync --locked
uv run python -m unittest discover -s tests
```

No model API key is necessary for generating tasks or running the Oracle. To execute the paired agent, you also need non-root access to Docker, connectivity from the host to the Responses API and authorization to use the specified model.

## Troubleshooting

| Symptom | Check |
|---|---|
| A task fails its checksum | Confirm the pinned release and that the data root contains `levels/`. Restore the original bytes before regenerating. |
| Isaac Sim exits at startup | Check license acceptance, GPU visibility in Docker, Vulkan support, available memory and the simulator logs. |
| Text rendering reports a missing resource | Confirm the DejaVu fonts are installed in the simulator container. |
| A run has no valid reward | Inspect the trial exception and verifier log. Keep it separate from a scored zero. |
| The controller stops with a pending reservation | Reconcile the outstanding request and provider usage before retrying. Keep the ledger and partial attempt for audit. |

## Citation

```bibtex
@article{ying2026roboescape,
  title = {RoboEscape: Generating Verifiable Escape Rooms for Long-Horizon Robot-Use Agents},
  author = {Ying, Kaining and Lin, Lihong and Han, Haonan and Wu, Zhiquan and He, Junyan and Xin, Chen and Wan, Guanglu and Hu, Jie and Ding, Henghui},
  journal = {arXiv preprint arXiv:2612.02012},
  year = {2026},
  url = {https://arxiv.org/abs/2612.02012}
}
```

Refer to the [code and asset terms](https://github.com/FudanCVL/RoboEscape/blob/3dd809206a3cfd6d7e3f17fd32c1028b47d52246/README.md#license) and the [level release](https://huggingface.co/FudanCVL/RoboEscape) for licensing details. Apache-2.0 applies to the upstream code, and CC BY 4.0 applies to the released level data. The simulator and any third-party assets remain subject to their respective terms.

## Authors & Contributions

[Zongzheng Zhang](https://github.com/ZZongzheng0918) contributed the Harbor adapter and the paired evaluation, while the FudanCVL RoboEscape authors developed the environments, controller and evaluation tools. When reporting adapter-related issues in [Harbor Index adapters](https://github.com/harbor-index/adapters/issues), please include the relevant level ID, the Harbor version and a sanitized failure log.
