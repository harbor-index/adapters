## Parity plan

The contributor has selected **full-corpus parity: all 62 tasks, three independent runs per side**, using **Codex with an OpenAI model, preferably GPT-6 Astra**. The earlier reviewer discussion proposed DeepSeek Flash v4.1 through the 2077 gateway, 10 tasks and a $50 API allocation because of budget constraints. That allocation is background for the earlier subset proposal, not a technical limit on task coverage. This revision uses the contributor's own Codex access where supported; it does not claim reviewer approval of the revised configuration or completed formal parity results.

The purpose is to check whether the Harbor adaptation preserves evaluation behavior under matched conditions, not to reproduce published scores from a different model.

### Proposed configuration

- **Benchmark:** all 62 upgrade-v2 tasks at `5dcfc2b81b13dcf58cff49e192e97f1ae05f8dbc`, on both sides (100% of the adapted corpus).
- **Agent:** Codex, with one version and installation method pinned identically on both sides before trials. Upstream previously pinned 0.146.1; the contributor's local CLI reports 0.163.0. Local availability alone does not select the experimental version. Validate Astra compatibility and document any symmetric version update in the original-side fork and Harbor configuration.
- **Model/provider:** prefer `gpt-6-astra` through the contributor's OpenAI access. Another available OpenAI model may be selected during preflight if required for compatibility or resources. Freeze the exact model ID, route and reasoning effort before sanity runs; never silently substitute models or mix models across sides or repetitions. Record a dated/immutable revision if exposed; otherwise disclose the alias and its reproducibility limitation. A model change after sanity starts creates a new experiment revision and requires paired sanity checks again.
- **Authentication/resources:** the local CLI reports ChatGPT login. Verify that the same supported authentication route works in both isolated runners and that usage can be monitored. Desktop/chat availability does not establish container access or sufficient quota. Do not silently switch to separately billed API usage.
- **Repetitions:** 62 tasks × 3 runs × 2 sides = **372 formal task executions**, plus **10 sanity executions** (382 total before preflight probes and infrastructure retries).
- **Metric:** retain upstream binary task pass/fail and report pass@1 as each formal round's fraction of all 62 tasks passed. Report the three round scores per side and their mean ± sample SEM.
- **Concurrency:** start with one active trial total, alternating sides. Freeze any later concurrency choice before formal runs and record it on both sides.

### Full task manifest and sanity subset

Generate with the existing `--split full`. Before trials, save the sorted 62 upstream IDs, corresponding Harbor task names, source revision and generated-input hashes in an experiment manifest. Assert exact ID-set equality across both sides and every round. No separate `--split parity` implementation is needed for full-corpus runs. Do not replace or exclude tasks based on model success or failure.

Use these five fixed tasks for the paired sanity phase only; they do not replace the full formal corpus:

| Task ID | Coverage motivating selection |
|---|---|
| `task-upgrade-v2-a1b2c3` | Deprecated imports/context variables and preservation of task IDs |
| `task-upgrade-v2-23f2a0` | Bundle-safe imports, sibling packages and trigger placement |
| `task-upgrade-v2-2c5f8a` | Provider compatibility |
| `task-upgrade-v2-cosme01` | Cosmos configuration/API and dependency migration |
| `task-upgrade-v2-dgfh01` | DAG Factory YAML, loader, provider and callback migration |

### Preflight and alignment gates

1. Record upstream, adapter and Harbor revisions, agent version, exact model route, package manifests, installation commands and effective launch settings. Verify the Harbor version against current upstream before freezing the experiment.
2. Fix the upstream model resolver's fallback behavior for this experiment: an unrecognized model must not silently become a default model. Preserve the benchmark prompts and scorer; keep any runner/provider changes reproducible in the original-side parity fork.
3. Align prompt text, message-role placement and separators; agent tools, permissions, working directory, reasoning settings, token/turn limits where supported and task timeouts. Use upstream task limits on both sides unless a symmetric change is documented before runs. Publish the effective settings rather than assuming defaults match.
4. Use the full `upstream-runtime` environment, not `scoring-smoke`. Apply the same 331-package runtime lock on both sides and compare installed packages/tools. The existing Docker oracle results do not establish identity with the cached Modal image.
5. Both sides use local Docker, explicitly selected by the contributor. Run the pinned original `_run_trial` and `_score_trial` function bodies through the local transport and Harbor through its standard Docker harness. Use the same locked runtime image and 2 CPU / 4 GiB limits on both sides. Validate all 62 oracles on both sides first. This tests parity under a symmetric runtime adaptation; it does not validate the original Modal platform or cached image.
6. Start each task, repetition and side in a fresh agent session and workspace. Do not inherit this planning chat, prior solutions, personal instructions, memories, or unrelated plugins/tools. Keep oracle files and verifier-only materials inaccessible to the solving agent; expose only the benchmark-authorized inputs. Record effective instructions and tools on both sides.
7. Store credentials only in runtime secret/environment configuration. Exclude credentials and authorization headers from PR content, tracked files and uploaded artifacts.

### Execution order and budget controls

1. Run the fixed five-task sanity subset **once on each side** (10 additional task executions). Inspect actual model routing, agent trajectories, verifier outcomes, usage, limits and any billed cost. Keep these results separate from the formal three-round arrays.
2. Estimate remaining token usage, wall time and compute from sanity measurements. Check subscription quota/reset behavior or, for an explicitly selected API route, verified pricing and an agreed spending cap. Record output directories, stop conditions and the resource estimate before scaling.
3. Complete formal **round 1 on both sides** using all 62 tasks. Inspect failures and asymmetries before continuing.
4. Complete rounds 2 and 3 symmetrically. Do not finish all three rounds on one side before checking the other.

The earlier $50 gateway allocation does not fund or cap the contributor's separate OpenAI access. Track subscription usage, API charges (if any), and Modal/container compute separately. Subscription access is not unlimited capacity; do not report its token consumption as zero or invent a per-run dollar cost when billing does not expose one. Record the billing basis and unavailable cost measurements explicitly.

For the own-access route, pause on quota exhaustion or rate limits and resume the same frozen experiment when capacity returns; do not change models, omit tasks, or convert missing trials into failures. If the backend/model revision changes while waiting, document the discontinuity and assess whether paired reruns are required. Separately billed API or cloud compute requires an explicit spending limit before launch; this plan is not authorization for unlimited charges. Preserve partial results if resources prove insufficient rather than silently reducing the corpus or repetitions.

Keep genuine agent failures in the scores. Record infrastructure failures separately, preserve all attempts, and explain any retry; never retry to select a better score. Configuration fixes create a new experiment revision, with both sides rerun as needed. Investigate the smallest divergent case before spending on larger reruns.

### Reporting and acceptance

- Preserve per-task/per-round submissions, trajectories, check outcomes, rewards, usage, costs, configuration and infrastructure errors under separate original/Harbor experiment directories.
- Populate `parity_experiment.json` only after real results exist, with `adapted_benchmark_size: 62`, `parity_benchmark_size: 62`, `number_of_runs: 3`, exact agent/model details, and raw three-element run-score arrays.
- Calculate mean and sample SEM from those arrays in consistent units. Apply the repository's run-range criterion: `max(original_runs) >= min(harbor_runs)` and `max(harbor_runs) >= min(original_runs)`. Overlapping SEM intervals alone do not satisfy the criterion. Report that coverage is the complete pinned 62-task corpus, but only three rounds and one agent/model configuration were measured. Inspect per-task disagreements and legitimate solution trajectories even when aggregate ranges overlap; near-ceiling scores can hide harness differences.
- If ranges do not overlap, inspect per-task asymmetries and trajectories and diagnose configuration/environment differences before rerunning. Do not alter checks, select easier tasks or discard genuine failures to obtain a match.
- Update the README parity table, metadata, reproducible commands and actual costs; upload sanitized oracle/parity artifacts and link the result PR. Complete dataset registration as a separate remaining acceptance step.

**Current status:** all three full-corpus rounds and cross-scoring checkpoints are complete.
Original passes are 42/62, 41/62, 40/62; Harbor passes are 41/62 in every round.
Run-score ranges overlap. All 186 formal pairs were revalidated from native
sessions and scored results before submission. See `parity_experiment.json` and
`validation/parity-results.json`. Dataset registration PR #348 is submitted; sanitized experiment artifacts are
published via GitHub LFS and linked from HF discussion #347. Registry publication
and reviewer acceptance, including alternate artifact storage, remain pending.

### Local execution revision

Preflight selected Codex 0.163.0 (including its companion code-mode host),
`gpt-6-astra`, medium reasoning, and the contributor's ChatGPT authentication.
The container connectivity probe's native turn context confirms the requested
model and effort. Harbor is pinned to upstream commit
`88861296dea0a2271f063ccf2fb219b94c2fe284`.

`scripts/run_local_parity.py` implements explicit `prepare`, `oracle`, `sanity`,
`round-1`, `round-2`, and `round-3` phases. Outputs live under the ignored
repository directory `parity-experiments/de-bench-astra/`. `manifest.json` records
all 62 task IDs, generated-file hashes, runtime image ID and source revisions.
The original-side controller extracts the exact pinned function bodies, removes
only Modal decorators, and substitutes the transport plus explicit Codex
provider/version configuration. It bypasses the legacy model resolver, uses the
same unified-exec feature as Harbor, and discards obsolete gateway cost estimates.
Scoring executes separately without credentials or network access.

The adapter now emits the exact prompt constructed by upstream Codex, including
its separator and whitespace; an upstream-function comparison tests every task.
Actual model trial results remain separate from this execution configuration.

Execution commands (from the repository root, after installing the recorded Harbor
revision in `tmp/de-bench-parity/harbor-venv`):

```bash
tmp/de-bench-parity/harbor-venv/bin/python src/de-bench-upgrade/scripts/run_local_parity.py prepare
tmp/de-bench-parity/harbor-venv/bin/python src/de-bench-upgrade/scripts/run_local_parity.py oracle
tmp/de-bench-parity/harbor-venv/bin/python src/de-bench-upgrade/scripts/run_local_parity.py sanity
# Inspect paired trajectories, actual model/effort, resources and failures first.
tmp/de-bench-parity/harbor-venv/bin/python src/de-bench-upgrade/scripts/run_full_local_parity.py
```

The full controller runs the offline sanity crosscheck before round 1 and
checks both submissions after each round. On resume it verifies the task IDs
and saved per-check decisions before reusing a report. A partial replay needs
manual inspection. Each session must keep the same model, effort, working
directory, approval policy and sandbox policy across turns.

The controller refuses to overwrite attempts or regenerate inputs after execution
has started. A failed launch remains evidence and requires an explicitly recorded
retry rather than rerunning the same output directory. It checks generated-file
hashes and the frozen image ID before each phase, and verifies actual Codex version,
model and reasoning effort from native session traces. Without a valid usage measurement or at 90% usage in either
reported subscription window, it stops before launching another model trial.
Opaque provider credit units are recorded as returned and are not interpreted as
US dollars. This is a capacity stop rule, not a guarantee that all 382 executions
fit within one quota window.

Preflight results for this execution revision: all 62 Harbor oracle tasks pass;
the original scorer passes all 62 reference submissions and rejects all 62
baseline submissions. The common runtime lacks the upstream `af` executable;
this is an explicit shared runtime limitation, not a claim of Modal-image
identity. Both sides expose the same available Airflow/Python tools. Upstream's
per-task `PYTHONPATH` extension is passed explicitly to the Harbor agent; the
original provider hook retains the common image/login-shell PATH on both sides.

Harbor 0.28.0 can record a startup warning as `agent_info.version` when
`CODEX_HOME` does not yet exist during its version probe. Native session metadata
is authoritative for this experiment: the controller requires `cli_version`
0.163.0 and `gpt-6-astra` / medium on every captured turn. Raw Harbor metadata is
preserved, not silently rewritten. The original runner's console still prints
its legacy gateway price estimate; that estimate is not subscription billing and
is discarded (`cost_usd: null`) in the original trial result.

Sanity execution completed with original 2/5 and Harbor 3/5. Four task outcomes
match; `task-upgrade-v2-dgfh01` differs because the original submission retained
legacy SLA fields while the Harbor submission removed them. All five pairs have
matching actual prompts, base instructions and execution context. Replaying all
10 submissions through the opposite scorer reproduces every recorded check
verdict. These are sanity results, excluded from formal run arrays.

For unattended execution after that inspection, run
`scripts/run_full_local_parity.py` with the same Harbor Python environment. It
runs rounds 1–3 in order, with paired execution within each round and a full
networkless cross-scoring checkpoint between rounds. It stops on configuration,
quota, infrastructure, or scorer discrepancies; ordinary model failures remain
in the scores. It records differing independently generated submissions for final
trajectory review. `pipeline-status.json` reports progress; `formal-summary.json`
is written only after all three paired rounds finish. Neither file constitutes
published acceptance. Create `parity-experiments/de-bench-astra/STOP` to stop
before the next model trial. Frozen execution-code hashes prevent silently
changing the controller or runner during the experiment.

The shared image build recipe is `scripts/parity-runtime.Dockerfile`; its build
context contains the matching `codex` and `codex-code-mode-host` executables from
the pinned 0.163.0 distribution, never authentication files. Its base is the
previously validated locked full-runtime image, reconstructed from the adapter's
runtime Dockerfile and package lock. Image IDs, binary hashes, package inventory,
source snapshots and trial logs are retained in the experiment directory.


### Recovery revision v2: pinned base instructions (2026-12-05)

Round 1 stopped after 25 validated pairs because the original session for
`task-upgrade-v2-9a2fed` received different model-provided base instructions.
The task prompt and selected runtime context matched; 61 of 62 captured sessions
used the same base text, with this original attempt the sole exception.
Both attempts of the affected pair are preserved under
`revisions/pinned-instructions-v2/excluded-attempts/`, excluded because of
configuration mismatch, independently of rewards. Both sides are rerun once.

Both runners now use `model_instructions_file` pointing to the same read-only
file, containing the exact text from the first sanity session. The file hash,
old/new execution source and revision rationale are archived. Effective text
must match the pin; provenance metadata is allowed to change from model-supplied
to custom. Model, effort, benchmark prompts, runtime image and scorers are unchanged.
The original 25 formal pairs and five sanity pairs were revalidated against the
pin and retained. This is a disclosed configuration-delivery revision; the model
alias still cannot prove backend-weight immutability.

Resume with `run_full_local_parity.py --resume` in the recorded Harbor Python
environment. Existing pairs are reused only after native-session alignment,
version/model/effort and score validation; partial attempts stop for review.
Historical quota observations do not replace the latest capacity measurement.
Round cross-scoring checkpoints remain mandatory. No final results are claimed
until all three rounds complete.

Loader validation: Codex removes the terminal newline from custom instruction files. The pin check permits exactly that removal; within each pair effective text must still be byte-identical. The recovered pair passed this check and is retained without another retry.

### Artifact publication

Complete sanitized evidence: [GitHub LFS archive](https://github.com/Billy1900/de-bench-upgrade-parity/blob/7f4397c36e0f84eba6460e32fd297fb6f56a27da/de-bench-upgrade-parity-complete.tar.gz).
SHA-256: `21a9dcfc68768c8fe61fd2f3000999c95682d40f1c52e40b962c9a9956c3191d`. The official [HF discussion #347](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/347)
records that both folder and single-file uploads were rejected because the
repository has 1,347,979 files, above the 1,000,000 limit. The GitHub archive
is an alternate publication location, not a claim of HF merge or acceptance.
