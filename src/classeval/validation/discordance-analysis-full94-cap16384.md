# Exploratory discordance analysis — full94, 16,384-cap cohort

This is a **post-hoc saved-file analysis**, not a new model experiment. The
[frozen 564 scores](parity-full94-cap16384-derived-scores.json) and
[aggregate](parity-results-full94-cap16384.json) are unchanged. The 282 matched
task-repeat pairs contain 257 agreements (147 both pass, 110 both fail) and
25 discordances (13 original-only pass, 12 Harbor-only pass), across 14/94
tasks. By repeat the discordance counts are 6, 9 and 10. Neither run-range
overlap nor this analysis establishes formal equivalence; repeat-level pairs
within a task are not independent.

## What differed

The private exact-byte comparison found 17/282 pairs with byte-identical
submissions; all 17 agreed. All 25 discordant pairs submitted different file
bytes. Among the 14 discordant tasks, all 14 varied between repeated
generations on at least one side, nine on both sides. This is consistent with
candidate variation, not proof of its cause.

| Task | Original passes | Harbor passes | Discordant repeat: original/Harbor | Prior caveat stratum |
|---|---:|---:|---|---|
| ClassEval_2 | 2/3 | 2/3 | 2: 1/0, 3: 0/1 | not previously flagged |
| ClassEval_15 | 2/3 | 1/3 | 3: 1/0 | not previously flagged |
| ClassEval_18 | 2/3 | 1/3 | 1: 1/0 | documented under specification |
| ClassEval_33 | 1/3 | 1/3 | 1: 1/0, 3: 0/1 | not previously flagged |
| ClassEval_35 | 1/3 | 1/3 | 1: 0/1, 3: 1/0 | other starter example cpu caveat |
| ClassEval_40 | 1/3 | 2/3 | 2: 0/1 | other starter example cpu caveat |
| ClassEval_50 | 3/3 | 1/3 | 2: 1/0, 3: 1/0 | not previously flagged |
| ClassEval_56 | 2/3 | 1/3 | 1: 0/1, 2: 1/0, 3: 1/0 | not previously flagged |
| ClassEval_71 | 2/3 | 3/3 | 2: 0/1 | not previously flagged |
| ClassEval_75 | 0/3 | 2/3 | 1: 0/1, 2: 0/1 | documented under specification |
| ClassEval_77 | 3/3 | 1/3 | 2: 1/0, 3: 1/0 | documented contradiction |
| ClassEval_78 | 2/3 | 2/3 | 1: 0/1, 3: 1/0 | not previously flagged |
| ClassEval_82 | 1/3 | 1/3 | 2: 1/0, 3: 0/1 | documented under specification |
| ClassEval_93 | 0/3 | 2/3 | 2: 0/1, 3: 0/1 | not previously flagged |

Using the original [predeclared caveat strata](supplement-plan.json),
discordances were 5/39 task-repeat pairs with documented under-specification,
2/39 with documented contradiction, 3/12 in other starter/example/CPU
caveats, and 15/192 previously unflagged. The strata are descriptive, not an
independently powered comparison. These caveats are plausible contributors
for some tasks, not a causal diagnosis of each failure.

Two discordant losses were unchanged starters with a terminal length finish
at the 16,384 response cap: Original ClassEval_40 repeat 2 and Harbor
ClassEval_77 repeat 2. The other 23 discordant losses changed the starter,
terminated with stop, and had no recorded length or scored agent exception.
ClassEval_77 Harbor repeat 3 is the latter type, not another cap event. All 25
failed verdicts were graded, with no verifier timeout. The unchanged/length
cases remain valid zeros in the fixed full cohort, as specified by the
benchmark; no results are removed or redefined.

## Same-file reciprocal offline replays

We replayed all 50 existing artifacts in the 25 discordant pairs against
the opposite grading payload. **50/50 replayed binary verdicts matched the
original recorded score** (25/25 Harbor-generated candidates under the
pinned original scoring payload and 25/25 original-generated candidates under
the generated Harbor verifier payload; no errors). All 50 tests-run counts,
candidate-status fields and verifier timeout-class counts also matched.

Method: verify the saved candidate and trial checksums from the completed
ledger; use the exact cached standalone Docker verifier image recorded by
the original-side score summary for the matching task/repeat. For the
Harbor-generated file, stage `task_data.json` and `test_code.txt` directly
from the checksum-pinned upstream JSON, exactly as
[`score_original.py`](../scripts/score_original.py) does. For the original
file, mount the generated Harbor `tests/` package read-only after comparing
its grader scripts, pinned upstream pipeline and metadata to source. Run the
same [`tests/test.sh`](../src/classeval/task-template/tests/test.sh) root
controller and [`grade.py`](../src/classeval/task-template/tests/grade.py)
unprivileged worker. The model and original generation are unchanged:
Harbor 0.26.0, OpenCode 1.19.6, served DeepSeek V4.1 Flash 1214.

The replay uses Docker offline isolation with `--network none --cpus 1
--memory 2g`, read-only candidate/test mounts, and a 180-second subprocess
timeout, matching the scoring CPU/memory and configured verifier timeout.
Unlike the real Harbor separate-verifier orchestration, the generated tests
package is mounted into the same pinned cached standalone image (instead of
building a task-specific image), with no agent environment, job orchestration,
or explicit 10,240 MB storage cap. No model was invoked. This isolates the
file grading payload; it is **not a rerun of the end-to-end Harbor harness**.

The 25 discordances persist when the same two files are replayed against
the opposite scoring payloads. This supports the interpretation that the
observed differences reflect different submitted solutions; we observed no
reproducible opposite verifier-payload discrepancy on these 50 files. This
does not prove why different solutions were generated, exclude effects from
agent tools, timing, prompts or orchestration, or establish equivalence on
untested files.

## Reproduce the public arithmetic

The [derived replay verdicts and aggregate](discordance-crossgrade-full94-cap16384.json)
contain only task IDs, repeat/side, binary scores and comparison flags.
Raw submitted files, hidden tests, trajectories and private candidate
checksums are not published. Authorized local holders of the exact saved
artifacts can replay the method above; the public checker validates the
derived arithmetic and replay-record consistency, not the private bytes.

From the adapter directory (no Docker or model calls):

```sh
python scripts/analyze_discordance.py \
  --scores validation/parity-full94-cap16384-derived-scores.json \
  --plan validation/supplement-plan.json \
  --replay validation/discordance-crossgrade-full94-cap16384.json
```

Derived replay JSON SHA-256: `9196e77bc7d2db9cd65d4793c87d4fbbad82100cffe053de5c43a02bf350589d`.
