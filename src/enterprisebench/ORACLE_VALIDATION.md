# DevRev Enterprise-Bench v1 oracle verification

Harbor 0.27.0 ran one Docker oracle trial for each of the 14 v1 tasks using DevRev’s original GPT-5 verifier. Job `5ddc911f-4db5-4f99-9a89-99f069f04f2b` completed 14 trials with zero exceptions and zero retries. The mean reward was 1.000. [Run screenshot](oracle-v1.png) · [Task descriptions and business services](README.md#task-index)

| Task | Trial directory | Original files preserved | Harbor reward | DevRev judge score |
|---|---|---:|---:|---:|
| `eng-l1-a` | `eng-l1-a__fbadpoh` | 7/7 | 1.0 | 1.0 |
| `eng-l1-b` | `eng-l1-b__XJP8Nh4` | 7/7 | 1.0 | 1.0 |
| `eng-l1-c` | `eng-l1-c__Ss64V6g` | 7/7 | 1.0 | 1.0 |
| `eng-l2-a` | `eng-l2-a__CzgTe5f` | 7/7 | 1.0 | 1.0 |
| `eng-l2-b` | `eng-l2-b__C5FddKf` | 7/7 | 1.0 | 1.0 |
| `sales-l1-a` | `sales-l1-a__C2UYknu` | 7/7 | 1.0 | 1.0 |
| `sales-l2-a` | `sales-l2-a__fyeAW7b` | 7/7 | 1.0 | 1.0 |
| `sales-l2-b` | `sales-l2-b__GxZTixr` | 7/7 | 1.0 | 1.0 |
| `sales-l2-c` | `sales-l2-c__REEG34J` | 7/7 | 1.0 | 1.0 |
| `sales-l2-d` | `sales-l2-d__8aUTxuZ` | 7/7 | 1.0 | 1.0 |
| `support-l1-a` | `support-l1-a__YunmXd8` | 7/7 | 1.0 | 1.0 |
| `support-l1-b` | `support-l1-b__ahYbDpo` | 7/7 | 1.0 | 1.0 |
| `support-l1-c` | `support-l1-c__7mHZfKb` | 7/7 | 1.0 | 1.0 |
| `support-l2-a` | `support-l2-a__f2oXjXe` | 7/7 | 1.0 | 1.0 |

## How to verify the results

- **Task files.** For each task, we compared the v1 Hub export with the generated task, byte for byte. The seven files are `README.md`, `instruction.md`, `task.toml`, `environment/Dockerfile`, `tests/criteria.yaml`, `tests/test.sh` and `tests/trajectory.json`. All 98 matched. The published tasks contained zero `solution/solve.sh` entry points. Each of the 14 generated tasks contains one. [Pinned v1 tasks](https://github.com/devrev/enterprise-bench/tree/6220f818b0cf678471168d2c626a12fcce24ccf6/tasks) · [Generator and published digests](src/enterprisebench/adapter.py)
- **Trial results.** The trial directory identifies the row in the saved Harbor job. For each trial, we checked that `verifier/reward.txt` matched both `verifier_result.rewards.reward` in the trial’s `result.json` and `score` in `verifier/judge_result.json`. The job’s `result.json` also lists all 14 trial names in the 1.0 reward group. To reproduce the evaluation, follow the [run instructions](README.md#run-evaluation--harness). A new run produces new trial directory names.
- **Known grading discrepancy.** On `sales-l1-a`, the CRM and one upstream rubric item identify different account owners. The reference solution reports the CRM value. The original judge awarded 1.0 in this run. [Details and upstream criterion](README.md#notes--caveats)

These scores measure executable reference solutions on the v1 release. [Model-agent parity experiments](README.md#comparison-with-original-benchmark-parity) are pending.
