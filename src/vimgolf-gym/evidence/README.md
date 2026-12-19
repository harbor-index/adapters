# Evidence

Every number in the adapter README and the pull request maps to a file here. Produced on an
x86_64 Ubuntu 24.04 host, in the same image the tasks use, except `local-checks.log` (macOS).

**Everything below except `tasklist-rebuild.log` and the two negative-control logs comes from one
run of `scripts/oracle-chain.sh` against this commit's tree.** Its first line records the expected
results before it started, and its header records the grader's hash. That tree generates the same
dataset on both hosts: tree hash `a4601ca7…` in `oracle-run-chain.log` and `local-checks.log`.
Later commits do not re-run it, so read the result as pinned to this tree, not to whatever `HEAD`
is.

| File | What it supports |
|---|---|
| `oracle-run-chain.log` | The whole run: regenerate, identity scan, the 313-task oracle run, per-task verification, isolation checks, in-image self-tests. Line 1 is the pre-registration; every value matched. |
| `oracle-run-raw.log` | Harbor's own summary table: 313 trials, 0 exceptions, mean 1.000, all 313 at reward 1.0. |
| `oracle-per-task.json` | One row per trial from its own `verifier/reward.txt` and `grading_report.json`, scoped to that run's job directory. |
| `oracle-per-task-verify.log` | The reconciliation of that file: 313 trials, 313 distinct tasks, 313 at reward 1, 313 `solved`, 313 `isolation: verified`, 313 `replayed`, 313 within budget. `ASSERTIONS_DECLARED 7`, `ASSERTIONS_FAILED 0`. |
| `oracle-job-result.json` | Harbor's unmodified `result.json` for the same job. |
| `leakcheck-full.log` | Benchmark-identity scan over that dataset: 313 tasks, 939 agent-visible files, 0 findings, 0 filenames outside the allowlist. |
| `isolation-checks-manifest.log` | Cases A–D against the real `tests/test.sh`, each asserting both reward and outcome: a **new** file planted in the runtime scores 0, an **altered** runtime file makes the grader refuse and name the file, the workspace read scores 0, the oracle solution scores 1. A and B also assert their own setup took effect. E–G are the guards in the next section. `ASSERTIONS_DECLARED 10`, `ASSERTIONS_FAILED 0`. |
| `selftests-in-task-image.log` | The 19 self-tests run where grading runs: 18 `ok` and 1 skip, which is the inverse test that only applies where `chroot` is unavailable. On a developer machine the seven replay tests skip instead and the run shows `OK (skipped=7)`; that is **not** evidence that the isolation works, which is why this log exists. |
| `local-checks.log` | Task generation (313), the parity split (27), the identity scan, the self-tests and the repo validator on a second host and OS. |
| `tasklist-rebuild.log` | How the 313 tasks were selected out of 612, with a per-challenge line and the exclusion tally: 218 over budget, 52 replay mismatch, 5 timeout, 23 name the benchmark, 1 carries upstream identifiers. |
| `isolation-checks.log` | The same kind of check against the first isolation fix, kept as the record of what that fix did and did not stop. Superseded. |
| `leakcheck-guard-negative-controls.log` | The identity scan throwing on a seeded real corpus id, and *not* throwing on hex-shaped strings that are not ids. |
| `scripts/` | The scripts behind `oracle-run-chain.log`, `isolation-checks-manifest.log` and `oracle-per-task-verify.log`, byte-identical to what ran. They assume the run host's layout (`~/vimgolf-work`, a locally built image tag). |
| `reward-hack-probe.md` | Both exploits this adapter's grading had — the workspace read, and the file planted in the copied runtime that defeated the first fix — how each was measured, why the obvious mitigations fail, and what the fix does and does not cover. |

## Reading the guards

Four checks exist only to fail, and each is shown failing rather than described:

- `isolation-checks-manifest.log` case E — with the locale data patched out, the self-check
  refuses with `encoding differs inside the replay root (encoding=latin1 vs encoding=utf-8)`.
  Without that guard the missing locale showed up only as three unrelated-looking task failures.
- Case F — with the manifest filter replaced by the pre-fix wholesale copy, the planted file is
  readable inside the replay root again. Case A is only evidence because this one fires.
- Case G — with the probe patched to read nothing, the self-check refuses with `the probe editor
  did not read a file inside the root, so it proved nothing` instead of reporting `verified`.
- `leakcheck-guard-negative-controls.log` — a seeded corpus id makes the identity scan throw.

## Not here

Parity. It has not been run, `parity_experiment.json` is absent, and the `parity_costs` figure in
`adapter_metadata.json` is an estimate with its arithmetic recorded in that file's notes, not a
measurement.
