# ClassEval validation

The historical pre-isolation Harbor 0.26.0 Docker Oracle job, `verified-94-nonroot`, ran on November 18, 2026. All 94 tasks in the proposed `verified` split received reward 1.0. The run executed 2,102 original unit tests with zero runtime exceptions and zero retries in 8m 42s. Both unchanged starters in a separate `nop` job scored zero. The six exclusions from the 100-task upstream benchmark are listed in [exclusions.json](../src/classeval/exclusions.json).

The initial Docker Oracle run passed 93 of 94 tasks. Running the verifier as root bypassed the read-only file permissions tested by `classeval-50`. The final run reran all 94 tasks with an unprivileged verifier and preserved upstream assertions and reference implementations.

## December 20 separate-verifier Docker regression

The revised adapter at commit
`d3a8fafd17da456a16f2d32ed548d5ff4f6ae98a` was run on macOS ARM64 using
Docker and Harbor 0.26.0. The full job used the 94-task verified split and
two concurrent trials. Aggregates were checked against the job result and
all 94 individual verifier details.

| Check | Result |
|---|---|
| Start / finish (UTC+08:00) | 2026-12-20 22:03:28 / 22:22:15 |
| Oracle tasks completed | **94/94** |
| Reward distribution | 94 × 1.0 (mean 1.0) |
| Upstream tests executed | 2,102 |
| Runtime exceptions / retries | 0 / 0 |
| Elapsed | 18m 47s |
| Separate smoke controls | ClassEval_1 Oracle 1.0, nop 0.0; ClassEval_35 Oracle 1.0 |
| Model inference | None |

Job result SHA-256:
`20e450b6a4d49478bf88eb97447a3c2a50c0bfdd6457a3b7a29449f822162a5c`.
Smoke controls each completed without runtime exceptions. The Oracle was
executed using the separate offline verifier and submitted solution artifact;
no claims are made about adversarial isolation or live-model parity. This
job predates `ff42637` (prompt and local helper script changes).
The later changes passed 12 local tests. On December 22 the development
dependency group was extended with pytest; both test entry points passed
all 12 tests with the updated lock file.

## Reproduction

Use Harbor 0.26.0 and a working Docker daemon. From the adapter repository root:

```sh
uv run --project src/classeval classeval --split verified --output-dir datasets/classeval
harbor run -c src/classeval/run_classeval.yaml
```

The upstream revision is `eaeac44d0d5dcd8a95feec50726d66fedc73a98f`. The adapter downloads and checks its pinned source files during generation. Model Parity is pending.

## Historical November Oracle evidence

[oracle-output.txt](oracle-output.txt) contains the progress line, summary tables and elapsed time copied verbatim from the saved Harbor CLI log. It omits repeated notices, local paths and follow-up commands.

![Terminal screenshot of the saved ClassEval Oracle run showing 94 out of 94 tasks at reward 1.0 and zero exceptions](oracle-terminal-capture.png)

User-captured terminal screenshot of the saved Harbor CLI output. The capture excludes the shell prompt. Screenshot SHA-256 is `a8385273d9abf4cc6107ab83940cff82714c07f560183543cce401210ddc127a`.

For the historical November run and its initial publication only, the 23 adapter files in the locally validated source commit `0809ba5c9041a149c64636061214705e4a35ddbe` match the preserved Oracle source manifest byte for byte. The initial published branch was based on upstream main. The only changes to those 23 files for that initial publication were the contributor contact in README.md and adapter_metadata.json; the 21 remaining source/configuration files are unchanged. The validation directory was added after the Oracle run.

| Preserved local evidence | SHA-256 |
|---|---|
| `harbor-oracle-nonroot.log` | `e34a6af9e2b8b8154077b1d03ffe1c584ce998ff91dab530d363e39952cbf971` |
| `verified-94-nonroot/result.json` | `f64fa3c58ffb28b94766a64e144c98028cb8c4b4dbda082f0ab77e150ceebdac` |
| `starter-2-nonroot/result.json` | `432e86b6f039910815152e90797fdb11bbe6b9b9977fc21bbc2fb1b9d0467d44` |
| `adapter-source-manifest.json` | `fdb18d245358d60547a8991724e2dda4e91fcd280144e68859a136d034dd39f1` |
