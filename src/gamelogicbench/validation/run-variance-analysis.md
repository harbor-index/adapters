# Why we ran a fourth GameLogicBench round

The original comparison covers three rounds. We chose to run round 4 after seeing the round 3 decline, so we report it separately. The [primary statistics](../parity_experiment.json) still include every result from rounds 1–3.

| Round | Original tasks | Harbor tasks | Original cells | Harbor cells |
| --- | ---: | ---: | ---: | ---: |
| 1 | 3/24 | 4/24 | 278/507 | 275/507 |
| 2 | 5/24 | 4/24 | 303/507 | 296/507 |
| 3 | 3/24 | 1/24 | 272/507 | 225/507 |
| 4 (follow-up) | 3/24 | 3/24 | 263/507 | 266/507 |

A task earns one point only when every scenario and seed passes. One task changes the rate by 4.17 percentage points. Cell counts help explain failures but do not replace the task metric. [All 96 paired scores](supplemental-round-4/scores.csv)

## Questions that prompted the follow-up

The following is a condensed English paraphrase of the adapter author's discussion with the analysis assistant. The discussion took place after the scored runs in rounds 1–3. The agents solving round 4 did not receive this discussion or the diagnostic edits.

**Author:** Why did Harbor solve only one task in round 3?

**Assistant:** Only `atom_root_motion_3d` retained full credit. The three other round 2 successes lost credit for different reasons. We can test those failures on copies of the submissions.

**Author:** Do those bugs really explain the size of the fluctuation?

**Assistant:** They explain how those answers lost points. They cannot tell us why those errors occurred together or establish that sampling alone caused the drop.

**Author:** Run another round.

We repeated the full paired sample to see if the low Harbor score recurred. We included all 24 tasks on both sides, including every previous success and failure.

## What the agent saw in round 3

These are short excerpts from the Harbor agent's own Godot preview output and final responses. The numbers below come from the separate judges. The analysis assistant later changed **copies** of the answers and ran the original judge. Those diagnostic runs had no effect on the scores.

### Dodge timing · `atom_dodge_hold`

**Preview**

> [preview] HELD -- dodged 4/4 (bar 3)

**Agent**

> The preview reported successful dodges and ended with `HELD`, indicating the AI meets the run requirement.

The agent reacted to the start of a wind-up. A feint could spend the dodge early. All five public cells passed, but ten hidden cells failed when the ball hit the player. Waiting for release while still using the thrower's facing made the result worse (0/15). Waiting for release **and** tracking the moving ball gave 15/15. The fresh fourth-round answer independently used the ball's velocity and passed 15/15.

### Production timing · `atom_production_queue`

**Preview**

> [preview] all orders done at t=11.23 -- units delivered: 3, funds: 20

**Agent**

> Behavior matches the rules in `README.md` (capacity, money, cancel semantics, serial build timing, spawn placement, same-frame ordering).

Four slower-tick cases failed because the code used the current frame duration to convert a build time specified at 60 Hz. Changing only `float(build_frames) * dt` to `float(build_frames) / 60.0` raised the score from 13/17 to 17/17. The fresh fourth-round answer independently used the 60 Hz conversion.

### Guard pursuit · `combo_chaser`

**Preview**

> [preview] MISSED INTRUDER: 0 plainly visible, guard idle -- this would FAIL

**Agent**

> However the preview still reports failures on the sample seed:

Here the agent noticed the failure and suggested further work, then ended its run. It stopped chasing when the guard got close to a visible target. Disabling that early break-off improved the copied answer from 0/21 to 16/21. Five wall collisions remained. The fourth-round answer passed 20/21 but lost full credit because the guard followed too far behind in one case.

## What the fourth round establishes

Both sides scored 3/24 (12.50%). Only one success was shared, `atom_root_motion_3d`. The original side alone solved `atom_dice_read` and `combo_sweep_collision`. Harbor alone solved `atom_dodge_hold` and `atom_production_queue`. Each of the eight answers in those four disagreements produced the same cell verdicts when graded in the opposite evaluator (146/146). [Cross-grading records](supplemental-round-4/crossgrade.json)

The low score did not recur in this follow-up. Independent implementations and the all-cells rule explain the observed score changes. Four rounds cannot isolate sampling variation from execution conditions or backend changes. The provider exposed only the alias `gpt-5-mini`.

## Execution and provenance

- The [round 4 lock](supplemental-round-4/start.json) matches the [round 3 lock](paired-evidence/results_collection/round-3-lock.json) for the task trees, runtime image, execution driver, Codex 0.144.1, high effort and 3,600-second budget. We reduced concurrent pairs from seven to three during round 4 because of host resource pressure. All 24 paired session checks passed.
- **Nine original-side status records had an empty task revision.** We reproduced a Git status timeout in the VM. The strict check stopped dispatch. We retained the original records and resumed only unstarted pairs. The [audit](supplemental-round-4/checked.json) therefore reports `standard_check_passed: false`.
- We checked the pinned source files and prompt hashes separately and regraded the nine saved answers against that checkout. All 170 cell verdicts agreed. This provides corroborating evidence but cannot recover a missing execution-time revision. These checks are separate from the 146 cross-grading verdicts.
- The extra round contains 48 new solves. We retained the first three rounds unchanged. We did not include full conversations, credentials, private paths or hidden test inputs in these excerpts.
