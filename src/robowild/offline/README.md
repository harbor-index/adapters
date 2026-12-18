# Offline Dexmate planners

Run these commands from the adapter directory. Keep pose snapshots and planning code outside all agent and verifier containers.

## Keychain

The keychain example targets task 01-01 with joint positions and seed 0. Use the pinned asset snapshot `08624522da28a063eb13335112a7d7ec2e1cf993`. The robot description has SHA-256 `ee6d0d2e7eb4509d580c5b9a5debc09f7590d0b1d0981a19c8e58db8e2287a0e`.

```bash
URDF="$ASSETS_DIR/robots/dexmate/vega_1_gripper/v0.8.4/urdf/robots/humanoid/vega_1/vega_1_gripper.urdf"
uv run --no-project --python 3.10 --with numpy==1.24.4 --with scipy==1.15.3 python offline/plan.py "$URDF" /tmp/candidate.json
```

The calibration file stores the public hold command and three simulator snapshots from a separate development episode. The snapshots contain world positions in meters and XYZW quaternions for the base, gripper and ring. The first fixes the grasp location. Two later snapshots give the measured ring offset during lifting and transport. The tag dimensions come from the keychain mesh. The target is the outer hook closest to the robot's right side, using the holder placement and hole geometry from the pinned scene and evaluator.

The planner solves bounded inverse kinematics for the torso and right arm, moves the left arm clear, closes the fingers on the tag, then rotates the wrist during transport. It emits a single batch of 25-column actions. The offline process never writes object poses, changes physics or overrides scoring. Keep the calibration outside the generated task and any evaluated agent workspace.

Run the [independent replay check](../README.md#modal) and inspect the score before using the result as an oracle. Physics, solver versions and hardware can affect contact and retention. An offline observation alone cannot establish a successful replay. This experiment is separate from model parity tests.

## Batch development

Build the inventory from the pinned source checkout. This updates the adapter’s public instruction index and writes the separate planning inventory to the selected location. The family classification is heuristic. Each cross-embodiment setup has its own starting pose and action layout.

```bash
uv run --no-project --with pyyaml python offline/catalog.py \
  --source "$ROBOWILD_CHECKOUT/source/robowild/robowild/tasks/robowild" \
  --cross-embodiment "$ROBOWILD_CHECKOUT/cross_embodiment_tasks.csv" \
  --output /tmp/catalog.json
```

For a new Dexmate episode, inspect joint and object transforms only in a separate development simulation. Use the simulator Python in the activated upstream checkout. The calibration helper assumes an initially stationary base and open grippers. Check other initial postures before relying on its hold vector. Only the standard harness replay can confirm a solution.

```bash
python offline/calibration.py 27-05 /tmp/lamp-poses.json model_desk_lamp_006 --isaaclab-root "$ISAACLAB_ROOT"
```

The 27-05 planner uses a saved seed-zero reset. It approaches with the left arm, follows two tangents to rotate the knob, then lifts clear. Use the same URDF as for 01-01. The Modal command incurs charges.

```bash
uv run --no-project --python 3.10 --with numpy==1.24.4 --with scipy==1.15.3 python offline/lamp.py "$URDF" /tmp/27-05-dexmate.json
modal run modal_pilot.py::main --task 27-05 --robot Dexmate --trajectory /tmp/27-05-dexmate.json --out /tmp/lamp-replay
python3 offline/coverage_report.py /tmp/catalog.json /tmp/coverage.csv /tmp/keychain-replay /tmp/lamp-replay
```

Supply one selected run directory per task and robot. The audit checks assignment, revision, seed, action count, trial status, native success and final score. Unverified entries have no matching evidence in the supplied runs. A diagnostic result, generated task or successful IK solve cannot count toward verified coverage.

## Reusing work

The calendar planner for 27-02 pries the page loose, changes wrist orientation, follows the page around its hinge and backs away. It shares the arm model and bounded IK solver with the keychain and lamp planners. Rebuild the three calibrated candidates locally in a new directory. For incremental runs, select only changed tasks with `--tasks 27-02 27-05`.

```bash
uv run --no-project --python 3.10 --with numpy==1.24.4 --with scipy==1.15.3 python offline/generate.py "$URDF" /tmp/candidates --workers 3
uv run --no-project --with pyyaml python offline/groups.py /tmp/catalog.json "$ROBOWILD_CHECKOUT/source/robowild/robowild/tasks/robowild" "$SCENES" /tmp/groups.csv
```

Set `SCENES` to the directory of pinned scene YAMLs named 01.yaml through 38.yaml. Check related tasks for shared grasp geometry before designing a new movement. Confirm the object's pose, reachability, clearance and target separately. Batch IDs group potential replays by scene, simulation configuration, robot, control mode and call limit. Upstream scheduling and actual contact behavior still need testing.

To try shared simulation, put only recordings from one batch in a clean directory. This Modal command incurs charges. Compare the result for each lane with independent replay, particularly when their action counts differ.

```bash
modal run modal_pilot.py::shared --recordings /tmp/same-batch --lanes 2 --out /tmp/vector-results
```
