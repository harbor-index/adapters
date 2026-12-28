# Extended Easy: single-provider scoring check

This check exercises the isolated grader on model-generated answers.
The 20 boards are outside Hard200. They contribute no observations to
the Hard200 S@1 estimates.

| Outcome | Original | Harbor |
|---|---:|---:|
| Solved on the first request | 6/20 | 5/20 |
| Returned an answer that failed | 7 | 8 |
| Reached the token cap without an answer | 7 | 7 |

Four boards were solved by both runners, two only by the original, one
only by Harbor and thirteen by neither. On the 11 boards where both
returned answers, each solved five. This is a check of both grading paths. The sample is too small to
establish statistical equivalence.

## Design

We ordered the upstream 598 Easy boards by track plus semaphore budget,
then area and ID. We excluded the ten previously sampled boards and drew
four new boards from each original quintile using the deterministic hash
order in [paired20.py](https://github.com/2018cx/adapters/blob/8ff108560829c0e3cba653ebc804a96bf0ece1a7/railbound-evidence/aws20/paired20.py). We fixed the 20 IDs before
generation. The first five (one per quintile) formed a cost and transport
check, followed by the remaining fifteen. We made one request per board
per runner with no retries or replacements.

Both arms used AWS Bedrock in us-east-1, `openai.gpt-5.4-2026-03-05`,
Chat Completions, medium effort, a 30,000-token completion cap and no tools.
They independently sampled from the same image_rules prompt and PNG.
We counted empty, length-limited responses as unsolved in the 20-board
denominator. Those seven Harbor calls stopped before grading. The 13 live
verifier rewards were five ones and eight zeros.

The earlier mixed-provider pilot had unequal solve rates and is excluded
from this comparison. Its [original data and exclusions](https://github.com/2018cx/adapters/blob/c65ae7b398064307efcc3af2c11e386f97429fe9/src/railbound/checks/EASY_CONTROLS.md)
remain available. The new check was selected for reporting under a
pre-run screen requiring a nonzero, non-ceiling score on both sides and
an absolute gap of at most two solves. The screen is a reporting criterion,
not a test of equivalence.

## Fixed-answer replay

All 20 paired request hashes matched. Both simulators agreed on the
verdict and trace hash for each of the 26 nonempty answers. All 14 empty
strings were rejected as invalid JSON on replay. No empty response has
been assigned a live verifier reward.

| Board | Original | Harbor |
|---|---|---|
| E-SM0003 | Derailment | Derailment |
| E-IT022018 | Token cap | Derailment |
| E-SE0001 | Solved | Solved |
| E-RT20048 | Token cap | Derailment |
| E-HN07 | Token cap | Token cap |
| E-SM0015 | Solved | Solved |
| E-SA0104 | Derailment | Solved |
| E-CT0219 | Solved | Solved |
| E-RT10057 | Token cap | Token cap |
| E-RT0544 | Token cap | Token cap |
| E-SE0167 | Solved | Illegal edit |
| E-SB0104 | Derailment | Derailment |
| E-CT0141 | Derailment | Derailment |
| E-CF0101 | Token cap | Token cap |
| E-LG0119 | Derailment | Derailment |
| E-IT015014 | Derailment | Derailment |
| E-SB0110 | Solved | Solved |
| E-CT0126 | Derailment | Token cap |
| E-SE0056 | Solved | Token cap |
| E-MS0026 | Token cap | Token cap |

## Reproduce offline

The [evidence archive](https://github.com/2018cx/adapters/tree/8ff108560829c0e3cba653ebc804a96bf0ece1a7/railbound-evidence/aws20) contains every first response, the Linux
board images, all available live scores and the sampling and replay scripts.
Starting from the adapter root with the [upstream and evidence clones](../README.md#comparison-with-original-benchmark-parity):

```bash
git -C evidence-repo fetch origin experiment/railbound-review-evidence
git -C evidence-repo checkout 8ff108560829c0e3cba653ebc804a96bf0ece1a7 -- railbound-evidence/aws20
base=evidence-repo/railbound-evidence/aws20
export PYTHONPATH="$PWD/Railbound_Bench:$PWD/src:$PWD/checks"
uv run python "$base/replay20.py" "$base" Railbound_Bench checks/spread-bedrock.json
```
