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

The upstream revision is `eaeac44d0d5dcd8a95feec50726d66fedc73a98f`. The adapter downloads and checks its pinned source files during generation. The later local model parity experiment is complete; formal acceptance remains pending.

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

## December 29 verifier hardening and parity preparation (no model calls)

These local results were produced on the existing macOS ARM64 Docker machine
(Docker 29.10.2, Harbor 0.26.0) from a fresh checkout of reviewed commit
`9b75706189ad7f438a7b75c6a31c67004c2ae5c2` with the December 29 changes.
The 94 verified/100 full definitions and upstream source revision remain unchanged. This section records pre-inference testing; the later completed model parity is documented below.

| Check | Observed result |
|---|---|
| Locked pytest / unittest | 23/23 passed in both entry points |
| Contract validator | 30 checks passed; parity-not-run JSON structure error and resulting metadata mismatch warning remain |
| Four-task Harbor Docker Oracle (1, 35, 50, 52) | 4/4 reward 1; 79 original tests, zero exceptions, 48 s |
| Harbor Docker nop (1, 52) | 2/2 reward 0; zero exceptions, 34 s |
| Docker controller regression | 5/5 cases passed: mode-600 reference = 1; worker exit, direct reward-file write attempt and blank = 0; malformed trusted metadata = no reward/nonzero verifier |
| Original-side Docker reference rescoring | 9/9 of proposed parity tasks; reference-only (52 uses existing Oracle-only offline preparation), no agent generation |
| Independent original/Harbor input preflight | SHA-256 matches for all 9 prompts, starter files, Dockerfiles, and dependency inputs |
| Draft agent-only bridge nop smoke | Independent ClassEval_12 starter artifact obtained with verifier disabled; verified SHA-256 handoff to standalone original Docker scorer, reward 0 |
| Paid/model inference | None |

Hardening uses a root controller that launches the candidate/test process with
ordinary Docker user privileges and validates its result before writing
canonical reward. The contestant and upstream unittest code still share a
worker process; these are targeted regression controls, not a claim of complete
adversarial security. Original scoring is staged directly from pinned upstream
JSON and test pipeline without invoking Harbor task generation. The bridge
only demonstrates independent file-artifact collection and scoring feasibility;
whether it is accepted as the original-side agent launcher and the exact model,
agent settings and task scope remain subject to maintainer approval.

Reproduction from the adapter directory (paths must be distinct/new):

```sh
export CLASSEVAL_UPSTREAM=/path/to/ClassEval
uv run --locked pytest -q
uv run --locked python -m unittest discover -s tests -q
PYTHONPATH=src uv run python scripts/test_controller_docker.py \
  --upstream-dir "$CLASSEVAL_UPSTREAM" --output /path/to/controller-regression
PYTHONPATH=src uv run python scripts/prepare_parity.py \
  --upstream-dir "$CLASSEVAL_UPSTREAM" --output /path/to/parity-preflight
```

Local artifact SHA-256 values:

| Evidence | SHA-256 |
|---|---|
| Four-task Harbor Oracle job result | `b1d51fcfc03b27efddba0d0c49708d3d8e5c1065f1ae12ae329435103ea61d22` |
| Two-task Harbor nop job result | `20d2e7c002c54bb1fb14c5f6c8fa7d8d9f5a22b5e41242d95e3291055e7b95eb` |
| Docker controller five-control summary | `159f29ef9ddb1345394b74e3ae45c9d6ccdc833240a92ee9989f3c3c301d3073` |
| Original-side nine-reference summary | `38716a6408476765f4c0f97f5b5a16f9a109a73e4abb8ebb6f702e584db36f6a` |
| Draft parity bridge input manifest | `4ade9b1740f499833178532001e665a0d0d8c56db0f7f1bb1fe32d396593bd4a` |
| Original bridge nop artifact manifest | `bd62162c97da16b27c3b24e18b2964db8869a7238d08be2f6531cd812f0ca212` |
| Original bridge nop verified-score summary | `3ba092efd360f64ed59d7438d41a89b97082b31dabc6f5adf450f6f7c21901e2` |

These runs were not formal model parity and are not uploaded as parity evidence.

### Full hardened-verifier Oracle, December 29

The full 94-task verified split subsequently completed under Harbor 0.26.0
with two concurrent Docker trials. All generated grader, test entrypoint and
verifier Dockerfile sources were compared byte for byte against the current
template.

| Check | Result |
|---|---|
| Start / finish (UTC+08:00) | 2026-12-29 10:44:51 / 10:59:14 |
| Completed / reward 1.0 | **94/94 (mean 1.000)** |
| Original unit tests executed | 2,102 |
| Runtime exceptions / retries | 0 / 0 |
| Recorded timeout classes | None |
| Elapsed | 14m 23s |
| Model inference | None |

All 94 individual verifier details were checked. Job result SHA-256:
`3e11cc5679ceaafc30bc35c19c73cc798f0a58251a2551e6ef2e631ae5f16d1c`.
The executed `grade.py` source SHA-256 is
`519f47b32c1134c1afa029a38c83ee236740550fc81f54cac57efe0f599db89e`.

This is new Oracle/reference evidence after the controller hardening. It
does not demonstrate live model parity. The later local live experiment is complete (below); formal maintainer acceptance of the original-side launcher and evidence remains pending.

### Completed independent model parity, December 29

The model experiment used source commit `a5f9dbcd429d0d2d2fb2406a2a9d7d195dbf6d07`,
OpenCode 1.19.6 and served DeepSeek V4.1 Flash 1214. The original-side
agent-only bridge independently generated 27 artifacts with the verifier
disabled; all 27 artifacts were collected by SHA-256 and separately rescored
from pinned upstream JSON in offline Docker. Harbor produced 27 completed
binary rewards. No completed valid slot was rerun. The 3 historical
infrastructure cancellations were documented and replaced; the final
denominator is exactly 54 valid slots.

| Repeat | Original | Harbor |
|---|---:|---:|
| 1 | 5/9 | 4/9 |
| 2 | 4/9 | 4/9 |
| 3 | 5/9 | 5/9 |
| Mean ± sample SEM | 51.85% ± 3.70% | 48.15% ± 3.70% |

Both run ranges are 44.44–55.56%; paired-run MSE is 0.004115 (fraction
scale); paired task agreement is 26/27. This is a numerical overlap result
on the predeclared nine-task subset, not formal reviewer acceptance or
equivalence on all 94 tasks. The manifest contains only task IDs, scores,
trial IDs, hashes, and aggregate accounting; raw trajectories and credentials
are not distributed here. Actual provider charge is unavailable.

- [Model parity per-trial evidence](parity-results-2026-12-29.json)
- [Hardened Oracle 94/94 result summary](oracle-94-2026-12-29.json)

Local raw artifacts are retained separately. Dataset and parity upload links
and final maintainer acceptance remain pending.

- [Temporary public mirror of sanitized evidence, pinned revision](https://huggingface.co/datasets/adeleinwonderland/classeval-parity-experiments/tree/65fc3649c5130e40ffd2e547a95b9d9f1df553a8). All 18 files were independently downloaded and verified against their local SHA-256 hashes. This is not the canonical parity PR or raw trajectory upload. The official target rejected upload because it exceeded the file-count limit.

### December 30 offline review follow-up

[Derived finish-reason diagnostics](parity-log-diagnostics-2026-12-30.json) inspect the original 54 trial logs locally without publishing raw text. All six ClassEval_77 trials retained the starter and ended with a 4,096-output-token length finish, including one Harbor repeat with two length finishes. The other 21 zero-reward trials changed the file and ended with stop, without recorded length or agent-error events. These are actual results under the historical cap, not proof that the other candidates were semantically correct. Only ClassEval_75 varied across trials; the numerical overlap therefore has limited diagnostic sensitivity. At that offline follow-up, the higher-cap rerun and larger sample were still pending; the separate 16,384-cap full94 cohort was subsequently completed, as documented below. No model calls were made during the historical offline review itself. The immutable HF mirror remains unchanged; corrected one-attempt reproduction templates are [Harbor](parity-harbor-config.yaml) and [original](parity-original-config.yaml).

### Historical initial supplemental parity plan (offline preparation)

The [predeclared supplement plan](supplement-plan.json) records all 94 verified tasks and a metadata-only stratified 24-task fallback, the exact 708 potential slot orders and eight-task paired sanity selections. The initial 8,192-cap full94 attempt subsequently stopped after 22 valid slots; the 24-task fallback was not run. The independently amended 16,384-cap full94 cohort completed all 564 slots (see below). The disabled initial configs do not enforce a live cap and are not an executed job.

The [disabled template](supplement-config-template.yaml) and [pure materializer](../scripts/prepare_supplement_configs.py) reproduce 564 full / 144 fallback one-attempt slot configs and six distinct logical-run alternatives per scenario. The [offline preflight summary](supplement-preflight-summary.json) records actual local schema/input checks. These are alternative scenarios, not 708 approved experiments. Historical results remain unchanged. See the [supplement guide](supplement-README.md) for reproduction, budget and approvals.


## December 30 fresh Oracle and full94 independent supplement

### Full94 higher-cap supplement (2026-12-30)

The independent full94 cohort contains **564 valid trials** (94 tasks × 3 repeats × 2 sides), OpenCode 1.19.6, Harbor 0.26.0, requested `ppapi/deepseek-v4.1-flash`, provider-reported `deepseek-v4-1-flash-261214`, and the same 16,384 per-response upper cap on both sides. The relay verified the dated served ID and accepted exact-cap requests. Original answers were generated independently using the verification-disabled bridge and scored from the pinned original JSON with offline Docker; Harbor verified the same kind of file artifact.

| Repeat | Original | Harbor |
|---|---:|---:|
| 1 | 53/94 | 55/94 |
| 2 | 51/94 | 50/94 |
| 3 | 56/94 | 54/94 |
| Mean ± sample SEM | 56.74% ± 1.55% | 56.38% ± 1.63% |

Run-score ranges overlap: original 54.26%–59.57%, Harbor 53.19%–58.51%. Paired-run MSE is 0.00033952 (fraction scale); paired task-repeat agreement is 257/282. This is descriptive numerical evidence, **not a formal equivalence claim or reviewer acceptance**.

ClassEval_53 and ClassEval_77 were first under the amended frozen order; all four pilot slots and all 18 sanity slots passed strict unchanged-starter and finish checks. They count toward the 564, not as extra scored trials. Across the completed cohort, 6 unchanged-starter trials, 4 trials with any length finish, and 0 missing terminal reasons were recorded. Valid post-sanity scores are retained regardless of candidate outcome. ClassEval_53 scored 0/3 on each side, with all six files changed and no length finish. ClassEval_77 scored 3/3 original and 1/3 Harbor; all original files changed with no length finish, while one later Harbor trial retained its starter at a 16,384-token length finish. Thus the initial cap pilot passed on both sides, but the higher cap did not eliminate all later truncation/unchanged outcomes; those valid scores remain included. See per-task diagnostics and the SHA-256-linked derived score table, which contain no raw candidates or trajectories.

There were 14 invalid attempts, including 1 authentication correction and 13 infrastructure replacements. All prior requests remain in conservative accounting and no valid slot was rerun; actual provider charges are unknown. The earlier 4,096-cap experiment (54 valid trials) and stopped 8,192-cap cohort (22 valid trials; one sanity length finish) are separate and not pooled.

Fresh [Oracle evidence](oracle-94-2026-12-30.json) verifies all 94 references (2,102 tests) across 36 retained and 58 missing-reference continuation results, no valid reference repeated or model calls. The scoring/agent-visible input source was unchanged through the documentation/procedure updates.

- [Aggregate, diagnostics and request accounting](parity-results-full94-cap16384.json)
- [Derived score/finish table, 564 rows](parity-full94-cap16384-derived-scores.json)

From the adapter directory, independently recompute the aggregate arithmetic and scored finish counts (no Harbor or model call):

```sh
python scripts/compare_full94_derived.py --scores validation/parity-full94-cap16384-derived-scores.json --aggregate validation/parity-results-full94-cap16384.json
```
- [Frozen revised protocol](supplement-plan-cap16384.json)
- [Reproduction and sanity-gate commands](supplement-README.md)

The canonical Hugging Face parity PR and dataset registration remain pending; the older sanitized personal mirror is not the canonical PR. The official parity target exceeded its file-count limit, and any dataset registration must preserve upstream CC BY-NC 4.0 terms. No raw task/candidate/test/trajectory data is included in this update.

### Additive artifact and replaced-attempt audit (December 31 reviewer follow-up)

The original 564-row derived score table and aggregate remain byte-for-byte
unchanged. [The additive audit](parity-full94-cap16384-artifact-audit.json)
links to the frozen score-table SHA-256 and records the actual 564 unique
opaque UUID trial identifiers plus exact solution and starter SHA-256
digests. Six solution/starter digest equalities match the six unchanged
starter flags, all valid zeros. No submitted files, local paths,
test contents or raw trajectories are included.

The following 14 non-scored, replaced attempts are separately accounted
(58 HTTP requests total). They are **not** part of the 564-score denominator
and did not rerun any valid trial:

| Task | Repeat | Side | Attempt | Reason category |
|---|---:|---|---:|---|
| ClassEval_53 | 1 | harbor | 1 | Provider authentication HTTP 401 |
| ClassEval_30 | 1 | harbor | 1 | Provider-open TLS EOF |
| ClassEval_40 | 1 | harbor | 1 | Provider-read timeout |
| ClassEval_40 | 1 | harbor | 2 | Provider-read timeout |
| ClassEval_95 | 1 | original | 1 | Provider-open TLS EOF |
| ClassEval_90 | 2 | original | 1 | Provider-open TLS EOF |
| ClassEval_82 | 2 | harbor | 1 | Provider-read timeout |
| ClassEval_82 | 2 | harbor | 2 | Provider-open TLS EOF |
| ClassEval_82 | 2 | harbor | 3 | Provider-open TLS EOF |
| ClassEval_91 | 2 | original | 1 | Provider HTTP 500 |
| ClassEval_15 | 3 | original | 1 | Local runner/Docker interruption |
| ClassEval_15 | 3 | original | 2 | Provider-open TLS EOF |
| ClassEval_15 | 3 | original | 3 | Provider-open TLS EOF |
| ClassEval_8 | 3 | original | 1 | Provider-open TLS EOF |

The three **scored** agent timeouts are separate valid Harbor results:
ClassEval_40 repeat 1 (harbor, reward 0); ClassEval_65 repeat 2 (harbor, reward 0); ClassEval_40 repeat 3 (harbor, reward 1). They remain in the 564-score denominator.

Independent arithmetic from the predeclared caveat strata gives 11/156
passes (7.05%) for the 26 contradictory/under-specified tasks, versus 308/408
(75.49%) for the other 68. This is a descriptive association, not a causal
effect or a change to task selection.

From the adapter directory (no model calls):

```sh
python scripts/check_full94_audit.py --scores validation/parity-full94-cap16384-derived-scores.json --aggregate validation/parity-results-full94-cap16384.json --plan validation/supplement-plan.json --audit validation/parity-full94-cap16384-artifact-audit.json
```

The checker verifies linkage, unique IDs/hash shape, six hash equalities,
replaced-attempt totals, scored timeouts and strata. It does not independently
inspect the private candidate bytes.

### Follow-up cache hygiene check (no model calls)

The frozen evaluated full94 Harbor task contexts contained 94 generated host
Python 3.13 bytecode-cache files (one per verifier-only tests directory); the
original agent-only bridge had none. A sampled exact historical standalone
verifier image also contained one cache file and reported Python 3.11.13.
The verifier invokes `grade.py` as a script, and the host cache tag is not
the verifier interpreter's tag. This is a generation/build hygiene issue,
not a change to the grading rule. No claim of complete historical image-byte
identity is made.

The adapter, independent agent-input staging and standalone verifier-context
copy now exclude `__pycache__` and `*.pyc`. Regenerating all 94 tasks with
the pinned OpenCode binary produced zero cache files. Comparing every other
file against the frozen actual inputs, **2,257 Harbor files and 752 original
agent-only bridge files matched byte-for-byte** (no non-cache missing, extra
or changed file). The frozen 564 model scores are unchanged and not rerun.
A synthetic regression checks both a nested cache directory and stray .pyc.
The regenerated cache-free ClassEval_1 and ClassEval_35 Docker Oracle smoke
passed 2/2 (47 upstream tests, zero exceptions/timeouts, no model configured).
Locked pytest passed 29 tests plus 3 subtests; structural validation remained
30 passed, 0 errors, 4 expected missing canonical URL warnings.
