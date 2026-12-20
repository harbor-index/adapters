## Overview

**Early development draft.** Six setups have passed independent replay in the original RoboWild harness. Full Harbor oracle coverage, model trials and parity experiments are pending.

The catalog covers 239 instructions across 38 scenes. All 239 have a Dexmate setup. Another 34 instructions each support Aloha, mobile Franka and G1Dex3, for 341 setups in total. The default export includes all 341 setups, equivalent to `--split full`. Use `--task-ids 01-01-dexmate` for the single pilot. The six bundled recordings passed independent native replay.

**Required Harbor flags** — Run from this adapter directory with `export PYTHONPATH="$PWD:$PWD/src"`. Model runs require `-a live_agent:LiveCodex` or `-a live_agent:LiveClaudeCode` with a configured Modal account. Stock agents lack the robot connection. Use `--verifier live_agent:DockerReplay` for the default GPU export or `--verifier live_agent:ModalReplay` for `--modal-verifier`. Wrapper-only support still needs maintainer approval.

## What is RoboWild?

[XLANG's RoboWild](https://robowild.xlang.ai/) evaluates robot use in Isaac Lab. For this task the [original evaluator](https://github.com/xlang-ai/RoboWild/blob/46ecbc348ae44e5399480493577f460fafdc24a8/source/robowild/robowild/tasks/robowild/01-01/evaluator.py) tests whether a hook passes through the keychain ring.

## Adapter Features

This adapter targets RoboWild’s [coding-agent evaluation](https://github.com/xlang-ai/RoboWild/blob/46ecbc348ae44e5399480493577f460fafdc24a8/docs/agent_evaluation.md). Codex or Claude Code writes Python against the robot client with the upstream `full` tool profile. RoboWild’s main ReAct evaluation uses a different agent interface. Compare results only within the coding-agent setting.

Each setup uses one attempt, seed 0 and the task’s native API budget of 100 calls for short tasks or 200 for long tasks. The wrapper consumes one call for the initial scene. For a matched upstream run, use `--tool-profile full --rounds 1 --seed 0` and set `call_limit` in the assignment options to the generated `metadata.robot_api_call_limit`.

The pilot records completed native joint-position batches through the public robot API. It replays them in order with the full tool profile, seed 0 and each task’s authored call budget. The harness controls the simulator and computes success. The Harbor oracle only submits trajectory data. A separate GPU verifier starts the harness and reads the new report.

### Live agent integration

During Harbor agent setup the wrapper starts an isolated session for the selected setup. The simulator has 1,200 seconds to become ready within the 1,800-second setup budget. A readiness failure is an infrastructure error. Environment builds allow 3,600 seconds. The wrapper gives the coding agent a Python client, the public API guide, an initial observation and local camera files. The initial observation consumes a native call. The client supports scene and robot state, camera deprojection, collision-world construction, IK, motion planning, stepping and completion through the public robot interface. Initial RGB frames are saved separately from the camera files that change after each step.

The simulator exports the [pinned harness’s coding-agent prompts](https://github.com/xlang-ai/RoboWild-Harness/blob/aaf3ec0594c9ebcb7f3e07d078e8b63b3938080a/src/robowild_harness/runtime/batch.py#L1057-L1110) for attempt 1 of 1. The task text and guidance come from the generated `TASK.md`. The wrapper transfers that file, `API.md` and `AGENTS.md` unchanged. Codex gets developer instructions through its configuration and receives the initial RGB images as attachments in camera order. Claude Code gets the same core instructions through `--system-prompt` with the [upstream working-directory guidance](https://github.com/xlang-ai/RoboWild-Harness/blob/aaf3ec0594c9ebcb7f3e07d078e8b63b3938080a/src/robowild_harness/agents/claude.py#L293-L297). Both agents receive the upstream attempt prompt with local paths to those images.

Call robot.done() to finish. A normal exit without it triggers upstream finalization. An evaluated missing_done failure scores zero. Empty live attempts receive their native score and skip diagnostic replay. Simulator failures remain errors. The recorder waits up to five minutes between commands. The host retains actions and a receipt in the private trial directory. The live harness determines the reward. The host checks the report, assignment and outcome under robowild-episode/. The verifier records independent replay agreement or a replay error in verifier/comparison.json. For the stock oracle the independent replay alone determines the reward. A passing replay leaves evidence under the trial's `verifier/native/` directory. Review the trajectory before importing it with `offline/import_native.py`. Model runs never update the bundled solutions automatically.

## Generated Task Structure

`task.toml` records the upstream commits. `instruction.md` preserves the instruction. The lightweight agent image is under `environment/`. The oracle uses `solution/trajectory.json` when provided. The simulator image and runner are under `tests/`.

## Run Evaluation / Harness

### Offline trajectory generation

The optional [offline planner](offline/README.md) uses simulator poses from a separate development run to plan a grasp and insertion. The generator validates the task, robot, mode, seed, call budget, numeric values and action widths before copying each trajectory into the solution directory. The planner and calibration are excluded from the task template. Use the same replay check for hand-recorded and generated trajectories.

### NVIDIA license

Review the [Isaac Sim installation terms](https://docs.isaacsim.omniverse.nvidia.com/6.0.1/installation/install_python.html) before simulation. Only after accepting them, run `export OMNI_KIT_ACCEPT_EULA=YES` in the launching shell. Native, Docker and Modal simulation require this explicit setting. Task generation and lint work without it.

### Modal

From `adapters/src/robowild`, use the Modal CLI installed with Harbor's Modal extra. These commands incur cloud charges. The first populates the shared asset volume on CPU. Skip it once the pinned upload has completed. The second runs a bounded, one-step L4 check and saves RGB frames and the native report locally. A hold command should usually score zero.

```bash
modal run modal_assets.py
# Set only after accepting the NVIDIA Omniverse license
export OMNI_KIT_ACCEPT_EULA=YES
modal run modal_pilot.py::main --out /tmp/keychain-check
```

For an independent replay, use a new output directory. The Modal command returns the original harness report and score. A completed run can still score zero.

```bash
modal run modal_pilot.py::main --trajectory /tmp/candidate.json --out /tmp/keychain-replay
```

To test the manual console connection without operating the robot interactively, use `modal run modal_pilot.py::record --check --out /tmp/keychain-record-check`. It sends one hold command and ends the session. Its trajectory is a diagnostic, not a solution.

Start a live session only when ready to operate the robot. This reserves a GPU for up to one hour and waits up to five minutes between commands.

```bash
modal run modal_pilot.py::record --out /tmp/keychain-manual-001
```

Inspect the local camera files, API.md and initial `scene` in the Python console. Use `call("get_scene_state")` to refresh it, `call("plan_motion", goals=goals)` with goals from the API specification, and `call("step", actions=proposal["actions"])` to execute a reviewed plan. The console saves the latest trajectory after each completed movement. Finish with `call("done")` and exit the console. Check reward.txt before treating a recording as a candidate solution. This runs the native harness outside Harbor.

### Harbor with Docker and a Modal L4

This development route requires local Docker, Harbor 0.25.0 with Modal installed in the same Python environment, a configured Modal account and the asset volume below. Run from the adapter directory. Set `OMNI_KIT_ACCEPT_EULA=YES` on the host only after accepting NVIDIA's license. Each live session and independent replay uses a separate paid GPU allocation. A normal model trial uses both.

```bash
export PYTHONPATH="$PWD:$PWD/src"
out=$(mktemp -d)
uv run --locked --no-editable robowild --modal-verifier --task-ids 01-01-dexmate --output-dir "$out"
task="$out/01-01-dexmate"
harbor lint "$task" --select ALL
# Run the supplied trajectory with Harbor's oracle and a fresh native replay.
harbor run -p "$task" -n 1 -a oracle --verifier live_agent:ModalReplay
# Test observation, one hold action, updated cameras and artifact transfer.
# This diagnostic skips grading and makes no model requests.
harbor run -p "$task" -n 1 -a live_agent:LiveHold --disable-verification
```

The `--modal-verifier` option replaces the GPU Docker verifier image with a clean CPU container for artifact transfer. Always pair that export with `--verifier live_agent:ModalReplay` when grading. Only the stock oracle may submit an artifact, which must match the packaged solution byte for byte. Live runs use the host trial directory outside all sandbox mounts. The host validates the task, seed, mode, shape and batch count, starts the pinned simulator on Modal, and checks the resulting assignment, step count and score. The ordinary export keeps its own GPU Docker verifier.

For a model trial, configure the chosen installed Harbor agent's credentials on the host, then run **one** of these commands with a provider-qualified model name. Keep Modal credentials on the host.

```bash
harbor run -p "$task" -n 1 -a live_agent:LiveCodex -m "$CODEX_MODEL" --verifier live_agent:ModalReplay
harbor run -p "$task" -n 1 -a live_agent:LiveClaudeCode -m "$CLAUDE_MODEL" --verifier live_agent:ModalReplay
```

A scripted Docker fixture exercised the client with saved observations. Fresh GPU trials stopped before completion, so neither a live model result nor a Harbor oracle pass has been established.

To run the offline integration tests, use the Python environment with Harbor installed. The tests use a simulated worker and require no Modal credentials.

```bash
PYTHONPATH="$PWD:$PWD/src" LITELLM_LOCAL_MODEL_COST_MAP=True "$(uv tool dir)/harbor/bin/python" -m unittest discover -s tests
```

### Native Linux

Start in `adapters/src/robowild`. On the Linux GPU host, activate the upstream simulator environment and set ROBOWILD_CHECKOUT as described below. Use the simulator's Python for recording and replay. Keep unreviewed recordings outside Git.

```bash
export PILOT="$PWD/src/robowild/task-template/tests/pilot.py"
export RUN="$HOME/robowild-runs/keychain-001"
python "$PILOT" record "$RUN"
```

Wait for `scene.json`. In another terminal on the same host, from this adapter directory, run:

```bash
python3 manual.py "$HOME/robowild-runs/keychain-001"
```

The console exposes the public workspace, camera paths and scene data. Inspect them before moving. Use the generated API.md for planning parameters. This is a Python console for manual control, without a joystick or GUI.

```python
print(s.workspace)
print(s.scene)
print((s.workspace / "API.md").read_text())
# Set goals based on the observed pose and the API specification.
proposal = s.call("plan_motion", goals=goals)
# Review the proposal first. Only run a successful plan.
result = s.call("step", actions=proposal["actions"])
print(s.scene)
# Repeat until the ring is on the hook, then finish.
s.call("done")
```

Check the recording's score. Preserve the original directory. Use a new directory for every attempt. Reproduce the solution on a fresh simulator before importing it.

```bash
python "$PILOT" replay "$RUN-replay" --trajectory "$RUN/trajectory.json"
cat "$RUN/score.txt" "$RUN-replay/score.txt"
```

Both values should be 1. After generation with the trajectory, run the Harbor oracle from this directory on the GPU host.

```bash
harbor run -p ../../datasets/robowild -a oracle --verifier live_agent:DockerReplay
```

## Usage: Create Task Directories

```bash
uv run --locked robowild --output-dir ../../datasets/robowild
uv run --locked python -m unittest discover -s tests
# After a successful native replay
uv run --locked robowild --output-dir ../../datasets/robowild --task-ids 01-01-dexmate --overwrite --trajectory "$RUN/trajectory.json"
```

For a clean full export, omit `--trajectory`. The generator sets `metadata.oracle_trajectory_available` in each `task.toml` according to whether the package includes a recording. This flag indicates presence only. For the 335 setups without recordings, `solution/solve.sh` exits with an explicit error before writing artifacts. Use `--split native` for replay testing while coverage is incomplete.

If you explicitly supply `--trajectory` for multiple tasks, provide a directory containing one `<task>-<robot>.json` trajectory per selected setup. Missing or invalid overrides abort generation before any tasks are written. The supported suffixes are `dexmate`, `aloha`, `franka-mobile` and `g1dex3`. Bare task IDs select Dexmate. The public row widths are 25, 17, 12 and 115 respectively. G1 uses BFM with the default synergy and finger controls. The included native passes cover Dexmate and mobile Franka. Aloha and G1Dex3 have no verified recordings in this package.

```bash
uv run --locked robowild --task-ids 01-01-dexmate 27-05-dexmate --trajectory /tmp/recordings --output-dir /tmp/robowild
```

To generate just the included native replays, run the following in a clean output directory. These are development results. The bundled setups are `01-01-dexmate`, `01-01-franka-mobile`, `05-07-dexmate`, `10-05-dexmate`, `27-02-dexmate` and `27-05-dexmate`. The calendar passed independently but failed a shared simulation run and needs a repeatability check. No end-to-end Harbor reward is implied.

```bash
uv run --locked --no-editable robowild --split native --output-dir /tmp/robowild-native
harbor lint /tmp/robowild-native/* --select ALL
```

The authoring command `python offline/import_native.py /path/to/completed-run` validates the original reports, requested setup, step counts, score and recording before copying any actions. Only the numeric commands and identity metadata go into the task solution.

Refreshing an individual task without a new trajectory preserves any existing recording. Generate a candidate with the offline planner or supply a recording with `--trajectory`.

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|---|---|---|---|---|---|---|

No parity experiments have run. The live wrappers are experimental. The oracle pilot cannot be used to compare model performance.

Use Modal for development only. The planned parity environment is Daytona with the same team-provided 2077ai endpoint and exact model on both sides. Before spending on model runs, verify GPU allocation, Vulkan rendering, asset access, sandbox isolation, and transfer of artifacts to the separate verifier on Daytona. Supply credentials through the runner's secret store and exclude them from images, agent workspaces, logs and result bundles.

The proposed parity manifest ranks setups within each scene by the SHA-256 digest of the UTF-8 string `robowild:0:<setup-name>` (seed 0). Take the first two distinct instruction IDs in ascending digest order, retaining the selected robot for each. This selects 76 setups without consulting oracle success or model outcomes. Confirm the manifest before launching parity.

```bash
uv run --locked --no-editable robowild --split full --output-dir /tmp/robowild-full
uv run --locked --no-editable robowild --split parity --output-dir /tmp/robowild-parity
harbor lint /tmp/robowild-parity/* --select ALL
```

Retain the exact task and embodiment manifest. Limit conclusions to that subset. Match network access, actual launcher commands, model and agent versions, tools, observations, seeds and timeouts on both sides. Record every attempt, including interrupted trials, infrastructure failures, exclusions and reruns. Report the oracle numerator and denominator with replay checksums, distribution instructions and logs.

## Notes & Caveats

Local parser and lint checks used Harbor 0.25.0. The separate verifier requires support for artifact transfer. Pilot results and static validation alone do not establish parity. A missing recording prevents oracle execution. Live simulation requires the host wrappers above. Before publication, confirm the destination repository and replace the empty parity array with measured results.

The native harness completed a Modal L40S hold test on 2026-12-13. It returned three RGB views before and after one hold action and an expected zero reward. The planner subsequently produced a successful native replay of 95 actions and 10 settling steps. The ring stayed on the hook after release. The default all-Docker GPU verifier remains untested. The image checks out the pinned assets before running the upstream installer. The native command backend is intended for trusted local sessions. Oracle replay requires numeric action data, complete motion and an evaluated report. Live attempts follow the native finalization rules described above.

### Workspace differences before parity

Harbor runs the agent in a separate CPU container so it cannot inspect simulator or evaluator state. The wrapper transfers the public directories prepared by the [pinned workspace provisioner](https://github.com/xlang-ai/RoboWild-Harness/blob/aaf3ec0594c9ebcb7f3e07d078e8b63b3938080a/src/robowild_harness/runtime/workspace.py#L165-L283). It installs the SDK offline in a fresh Python 3.12 environment. Use `.venv/bin/python` to import `robot_sdk`. Edits under `sdk/` take effect in new Python processes. The published robot description, meshes and dependency sources are read-only. The sandbox uses the SDK’s FIFO protocol and forwards public requests to the live worker.

Codex starts at `/workspace`. Claude starts at `/workspace/scratch`, sources a script to start Bash commands at `/workspace`, and resolves relative Read, Write and Edit paths from that root. The agent phase uses Harbor’s `no-network` policy. Harbor 0.25 adds the installed agent’s inference host when it can resolve one. For a custom provider, use `--allow-agent-host HOSTNAME` for the exact endpoint. This replaces automatic inference host selection. Use a backend supporting dynamic network policies. Setup retains network access for agent installation.

The Docker fixture used the real SDK, sample public assets, saved observations and a simulated worker. Verify real asset transfers, client versions, provider access, network enforcement and both model launches before reporting parity. The initial observation still consumes one native call on the Harbor side. Match that accounting on the original side before comparing scores.

### PR verification

Run the report from the adapter directory using the Python environment that ran Harbor. Pass the dataset directory followed by completed Harbor oracle job directories, with exactly one trial per setup across the jobs. The optional native replay directories come last. They must contain the original trajectory and native reports.

```bash
"$(uv tool dir)/harbor/bin/python" offline/pr_check.py ../../datasets/robowild jobs/robowild-* --native /tmp/native-replays/*
```

The report counts generated tasks and packaged recordings separately. It checks trial completion, oracle identity, current task checksum and reward. It runs `harbor lint --select ALL` on the generated directories. It rejects repeated trials and incomplete jobs. With native evidence supplied, the replay scores and trajectory hashes must also match for every setup. Running without job directories gives a progress report and exits nonzero.

For the PR, save a screenshot of the terminal command and complete PASS summary for all 341 setups. Retain the underlying job directories. Run lint separately on the exact parity subset and save that output too. The smaller parity experiment cannot establish full oracle coverage.

## Installation / Prerequisites

The generator uses uv and Python 3.13. Simulation needs Linux x86-64, an Isaac Sim compatible NVIDIA GPU and driver, CUDA 12.8, Git LFS, uv, CMake and a C++ toolchain. Review the [upstream installation instructions](https://github.com/xlang-ai/RoboWild/tree/46ecbc348ae44e5399480493577f460fafdc24a8) and Isaac Sim terms first. Start from the adapter directory on that host and use a fresh workspace for the simulator.

```bash
pin=$(cat src/robowild/task-template/tests/asset-revision)
mkdir -p "$HOME/robowild-sim" && cd "$HOME/robowild-sim"
git clone https://github.com/xlang-ai/RoboWild.git robowild
git -C robowild checkout 46ecbc348ae44e5399480493577f460fafdc24a8
export ASSETS_DIR="$PWD/robowild_assets"
GIT_LFS_SKIP_SMUDGE=1 git clone --no-checkout https://huggingface.co/datasets/xlangai/RoboWild "$ASSETS_DIR"
git -C "$ASSETS_DIR" lfs install --local
GIT_LFS_SKIP_SMUDGE=1 git -C "$ASSETS_DIR" checkout --detach "$pin"
git -C "$ASSETS_DIR" lfs pull
bash robowild/scripts/install_simulator.sh .
source activate_robowild.sh
export ROBOWILD_CHECKOUT="$PWD/robowild"
# Only after accepting the NVIDIA terms
export OMNI_KIT_ACCEPT_EULA=YES
python robowild/test.py --enable_cameras
```

The default local verifier additionally needs Docker with NVIDIA GPU support. After accepting the NVIDIA license, set `OMNI_KIT_ACCEPT_EULA=YES` on the Harbor host. DockerReplay forwards that setting to the verifier. The verifier build downloads the simulator dependencies separately.

## Troubleshooting

Check the command logs and evaluation/report.json inside the run directory. Use a new directory after a failed or timed-out session. A live safety stop returns feedback and records only executed rows. Rejected arguments raise RobotError with details so the agent can retry. Independent replay still requires complete execution. Keep the original data for diagnosis.

## Citation

[XLANG LAB et al., RoboWild (2026)](https://huggingface.co/datasets/xlangai/RoboWild/blob/main/RoboWild.pdf). See the [asset notices](https://huggingface.co/datasets/xlangai/RoboWild/blob/main/NOTICE) for third-party terms.

```bibtex
@misc{xlanglab2026robowild,
      title={RoboWild: Can Frontier Models Generalize to Robot Use in the Wild?},
      author={{XLANG LAB} and Yimo Cai and Delin Chen and Junhao Chen and Kaiqian Cui and Zicheng Gong and Zhewei Kang and Yitao Liu and Jiamin Song and Haoyuan Wu and Weiming Wu and Yingming Zheng and Zilong Zhou and Yitong Li and Haikong Lu and Taiye Lu and Zhao Pu and Yuxiang Wan and Tao Yu},
      year={2026},
      url={https://huggingface.co/datasets/xlangai/RoboWild/blob/main/RoboWild.pdf},
}
```

## Authors & Contributions

Adapter by [Mikael Nida](https://github.com/mnida). Benchmark by XLANG LAB and collaborators.
