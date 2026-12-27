# Proposed parity plan — awaiting team confirmation

No model parity has run. Oracle replay and native grading comparisons are working
offline checks. The live Harbor model bridge and exact-request transport checks
still need implementation. Please approve the proposed parity setup before any
API-backed run; the oracle decision below is a separate unresolved gate.
This proposal follows [Agent Guide Steps 4–6](https://www.harbor-index.org/tutorial/agent-guide#step-4-discuss-parity-plans-and-implement-agents)
and the [contribution process](https://www.harbor-index.org/contribute). These are
approval requests, not claims that implementation, oracle acceptance, or parity
requirements have already been completed.

## Oracle decision requested

The existing oracle evidence was produced by adapter commit
`6470d9469359107f817b60b33754a3a15eb77372`: all 150 tasks ran, 147 earned 1.0,
two earned 0.8, and one earned 0.0, with no missing tasks or exceptions. See the
[per-task results](oracle-results.json) and [source reproductions](source-issues.json).
The subset selector and plan update do not change prompts, task templates, oracles,
or grading. This is not a new oracle run or a 150/150 passing result.

Keep all 150 public Level 5 tasks in the adapter. Two scatter-chart references
(`Backward_EnronFuse.2183`, `.2284`) score 0.8 against themselves under the pinned
native grader. Task `.1419` has seven input employees but an unrelated 1,505-record
reference pivot cache. These prevent the requested unmodified 150/150 oracle gate.
Task `.1322` has a prompt/reference grouping mismatch, and `.1682` omits a numeric
input parameter supplied by its reference. **Does the team prefer upstream fixes
for `.2183`, `.2284`, and `.1419`, or an explicitly documented change in scope?**
The two additional caveats remain visible for that decision. No grader patch,
target correction, or task exclusion has been applied.

## Proposed fixed sample

Fifteen tasks, three per artifact stratum, selected by ascending numeric upstream
ID within each stratum after setting aside the five source-issue IDs above for this
proposed sample only. The full adapter excludes none. Artifact types include both
single-type and combined chart/pivot workbooks; this is a coverage sample, not a
random estimate of the full split. The team can revise the sample before freezing it.
**Separate sample decision:** is this 15-task sample acceptable with all five
documented source-issue IDs (`.1419`, `.2183`, `.2284`, `.1322`, `.1682`) set aside?
This decision does not resolve the three full-suite oracle blockers or exclude
those tasks from the full adapter.

The existing [parity-subset.json](../src/wtm_bench/parity-subset.json) is the single
source of truth for the CLI. Its contents are unchanged; it now lives inside the
Python package so an installed wheel can find it outside the source checkout.

| Stratum | Upstream IDs (all prefixed `Backward_EnronFuse.`) |
|---|---|
| Cell edits | 131, 187, 192 |
| Charts | 1329, 1334, 1335 |
| Conditional formatting | 1230, 1933, 2035 |
| Pivot tables | 1321, 1328, 1330 |
| Charts and pivot tables | 2171, 2172, 2938 |

With the pinned source/data and the adapter installed, use a clean output path:

```bash
wtm-bench --split parity \
  --upstream-dir /path/to/pinned/WTM-Bench \
  --bench-parquet /path/to/pinned/enronfuse_bench.parquet \
  --output-dir /tmp/wtm-parity
```

Omitting `--split` (or using `--split bench`) still generates all 150 tasks.
`--task-ids` and `--limit` retain their existing behavior on the default bench
selection, including filtering IDs before applying the limit. `--split parity`
rejects either selector, so it always selects the recorded 15 tasks. This command
generates task directories only; it does not run an oracle or call a model.

## Runs and fixed sanity checks

Use three independent, uncached repeats per side: 15 × 3 × 2 = **90 formal task runs**.
Do not substitute the published WTM scores or these oracle results for either side.
Before formal runs, run these five fixed sanity tasks once on each side after
approval. They are the smallest numeric ID in each recorded artifact stratum:

| Stratum | Sanity task ID |
|---|---|
| Cell edits | `Backward_EnronFuse.131` |
| Charts | `Backward_EnronFuse.1329` |
| Conditional formatting | `Backward_EnronFuse.1230` |
| Pivot tables | `Backward_EnronFuse.1321` |
| Charts and pivot tables | `Backward_EnronFuse.2171` |

Five tasks × one run × two sides = **10 sanity runs**, followed by **90 formal
runs**, for **100 native-loop task runs** before retries. Sanity outputs are
diagnostics only: exclude them from formal repeat means, SEM, and matching tests.
No sanity or formal parity run has been performed.

## Agent, requests, and execution

Use the upstream WTM Python tool loop at commit
`83d45ae601f3241ac7246613c67b765e48f93c06` on both sides. This is **Scenario 3:
custom agents**. The adapter currently preserves its executor and has an executable replay
path; the live Harbor LLM bridge is **not implemented or validated yet**. After plan
approval, implement that bridge and compare its exact outgoing requests against the
native loop with a scripted transport before spending the team quota.

Match the original structured system/user messages from `prompt.json`, including
the original sheet context, rather than sending the concatenated generic Harbor
instruction as an additional system prompt. Match `EXCEL_TOOL`, tool-call parsing,
the native behavior of processing the first tool call in an assistant turn, executor
preprocessing, returned sheet state, and 60-second tool timeout. Keep the physical
working file `workbook.xlsx` and the user-facing `sheet.xlsx` alias consistent on
both sides. Both executors use the same pinned libraries and container base.

Proposed settings on both sides: 10 assistant turns, temperature 1.0,
`tool_choice="auto"`, `no_think=false`, and a 4,096-token maximum per completion.
As in the native loop, omit `top_p`, seed, and penalty arguments on both sides;
freeze the endpoint's reasoning settings and defaults with the exact model ID.
Use 60 seconds per Python tool call, a proposed 120-second model-request timeout,
and a 900-second task deadline on both sides. The 60-second executor timeout and
Harbor's 900-second agent cap work today. The explicit request timeout and native
task deadline must be implemented symmetrically with the live bridge. The token
limit and timeout overrides are proposals, not published baseline settings.
Use the model proposal below only after the team confirms the exact provider ID,
snapshot mapping, reasoning settings, and API quota. Freeze them before the first call.
Use the same retry policy, output limit, concurrency, and network policy on both
sides; log failed/retried requests and include their usage in the cost accounting.

## Proposed model and budget — awaiting approval

Propose **DeepSeek-V4.1-Flash-1017 through the team's 2077ai endpoint**. Please
confirm the exact provider model ID and API base URL, that it resolves to the same
snapshot on both sides, and the applicable input/output rates, including cache and
reasoning-token billing. Use identical tool-calling and reasoning settings on both
sides. The direct provider's `deepseek-flash` alias is not assumed to be the correct
2077ai ID or a guarantee that an alias will remain on this snapshot.

Request a **USD 15 hard cap across all model API usage for the native-loop plan**:
the 10 sanity runs, 90 formal runs, failed/billed calls, and all retries combined.
This is not a per-side or per-repeat allowance. Actual spending is pending team
approval; use team credentials only. Daytona compute is accounted for separately
and needs its own approved allowance. The Scenario 3 standard-agent experiment
below also needs a separately approved model budget; it is not authorized by this cap.

The reference estimate uses 100 task runs × 10 model calls = 1,000 calls before
retries, an assumed average of 10,000 input tokens per call, and the 4,096-token
completion cap:

| Component | Token assumption | Direct-provider peak reference rate | Estimated cost |
|---|---|---|---|
| Uncached input | 1,000 × 10,000 = 10.0M tokens | $0.30/M | $3.00 |
| Output cap | 1,000 × 4,096 = 4.096M tokens | $1.20/M | $4.9152 |
| Total before retries | 100 native-loop task runs | — | **$7.9152, about $7.92** |

These are [DeepSeek's published direct-provider peak reference prices](https://api-docs.deepseek.com/quick_start/pricing/),
checked on 2026-11-29, not a quote for 2077ai. The 10,000-token input average is
an assumption, not an input ceiling; growing context, retry usage, or different
provider billing can raise the cost. Confirm how reasoning tokens count against
the output cap and bill before treating this estimate as applicable.

After approval, measure actual input, cached input, output/reasoning tokens, and
retry usage in the paired sanity runs. Project **sanity spending already incurred
plus the remaining formal runs and retry allowance at the team's confirmed rates**.
If that total exceeds $15, pause and ask before starting formal runs. Implement a
shared spend ledger and a remaining-budget check before each call and retry,
including reservations for in-flight requests; stop before exceeding the cap.
Use a provider-enforced cap if available. These controls still need implementation
before inference; neither the reference estimate nor an approval permits overruns.

Can you approve DeepSeek-V4.1-Flash-1017 via 2077ai and a $15 model API cap for the 10 sanity runs and 90 formal runs, and confirm the provider model ID and rates?

## Scenario 3 standard-agent experiment — separate approval

Propose a supplemental experiment with Harbor's standard `codex` agent and
**Codex CLI 0.118.0**, installed as `@openai/codex@0.118.0`
([pinned release](https://github.com/openai/codex/releases/tag/rust-v0.118.0)).
Proposed scope: the same 15 fixed tasks, three independent Harbor-side repeats,
**45 supplemental task runs**, reported separately to demonstrate standard-agent
support. Ask the team to confirm this scope, any additional Codex launch/sanity
checks, the exact model/endpoint, and a separate hard API budget before running it.
Validate the pinned CLI with Harbor and the provider's Responses/tool interface
first; compatibility with the team's endpoint has not been demonstrated. Propose
the same DeepSeek snapshot only if the team confirms that compatibility; otherwise
ask for a compatible exact model and revised budget, without an automatic fallback.

These 45 runs and any Codex preflight calls are outside the 100 native-loop runs
and outside the native-loop $15 cap. Report `cell_grade`, completion/error rates,
task results, and token/cost usage in their own experiment. With three repeats,
report their three task-average scores and mean ± sample SEM. Do not merge them
into the native-loop parity arrays or claim native-loop parity from them. Codex's
tool history is not automatically the WTM execution history, so do not invent a
WTM rollout `score` for this experiment. This is a standard-agent demonstration,
not a second paired parity claim.

## Execution environment — team decision

Should the formal native-loop runs use **Daytona** or the **locally validated
Linux Docker Compose setup**? Freeze the selected provider and equivalent pinned
environments on both sides before model inference. Docker Compose is the only
provider currently validated; Daytona compatibility is still pending.

If Daytona is selected, first run an offline preflight verifying private initial
and target fixtures, separate verifier/scorer placement, submitted-workbook artifact
transfer, and agent isolation: target workbooks and private scoring assets must
remain absent from agent-readable mounts and image layers. Compare the known-good,
unchanged, wrong-reference, partial-credit, missing, and invalid-output controls
against the pinned native scores. Resolve fixture, isolation, or scoring differences
before any model inference. Record Daytona provisioning, resource limits, and its
separate compute budget; do not hide compute charges in the model API estimate.

## Trace and metrics

Record structured requests/responses, tool arguments, actual execution success and
error/output, workbook hashes before and after execution, version pins, turn limits,
usage, retries, and elapsed time. Record execution history in the host-controlled
runner; do not trust a model-written success flag. Keep full workbook contexts and
traces private unless separately reviewed for publication.

Report both native metrics:

- `cell_grade`: workbook grade relative to the same initial and reference files,
  using the unchanged `scorer_v2.compute_reward(..., mode="values_only")`.
- `score`: the native rollout formula, including its execution-history gate and
  step reward, computed using the **same real tool statuses**. Harbor's generic
  workbook reward alone does not establish parity for this metric.

### Reporting and matching rule

Apply the following separately to `cell_grade` and the trace-dependent rollout
`score`. For each side and each repeat, compute one mean across all 15 task scores.
Publish those three repeat means as `original_runs` and `harbor_runs`, then report
each side's mean of the three repeat means ± sample SEM (`sample_sd / sqrt(3)`).

The acceptance test compares the observed ranges of those repeat means:

```text
max(original_runs) >= min(harbor_runs) AND
max(harbor_runs) >= min(original_runs)
```

Use the unrounded repeat means for this test. Both metrics must match separately.
SEM is for reporting; overlap of mean ± SEM intervals is not the acceptance test.
Publish task-level results, completion/error rates, and paired differences. If MSE
is included, label it as a diagnostic, not an acceptance threshold. The small
stratified sample is descriptive evidence about this subset.

## Post-approval checklist

1. Record separate team decisions for the full-suite oracle blockers and the
   15-task sample, plus model/snapshot/rates, settings, provider, and budgets.
   Refresh the Harbor/source checkouts, record exact approved revisions, and
   revalidate any runtime upgrade before freezing the run configuration.
2. Implement and validate the live Harbor bridge against the pinned native loop.
   Use scripted transport to compare requests, tools, returned sheet state, real
   execution statuses, and both scores without paid inference. Offline replay
   alone does not complete the live bridge requirement.
3. Match installation and launch commands, flags, environment variables, working
   directories, prompts, tool definitions, model snapshot, reasoning/sampling
   settings, turn/token limits, timeouts, retry rules, concurrency, and network
   policy. Apply any wrapper or prompt change symmetrically. Validate the chosen
   provider's fixture isolation and scoring, including the Daytona preflight if selected.
4. Implement cost accounting and budget guards. Using team credentials only,
   run the five fixed sanity tasks on both sides, then measure usage and project
   total cost at the approved team rates. Pause for approval if it exceeds $15.
5. Keep execution paired: sanity on both sides, then one full 15-task repeat on
   each side, then repeats two and three on each side. Keep sanity results out
   of formal statistics. Investigate errors, request/trace/grading mismatches,
   and non-overlapping run ranges before scaling or rerunning; extra paid runs
   still require available approved budget. Do not finish all repeats on one
   side before the other.
6. Save task-level outputs, actual execution history, usage/retries, and raw
   `original_runs`/`harbor_runs` arrays separately for each metric. Populate
   `parity_experiment.json` with the measured three repeat means, mean ± sample
   SEM, pins, settings, and provenance. Apply the observed-range rule above;
   report any MSE only as a diagnostic. Report Codex experiments separately.
7. After accepted results and the team's publication approval, have the contributor
   personally complete the README and request the **`parity` registry tag** for
   this reproducible subset at publication. Upload/register only in that later
   approved stage. This update does not request final adapter review or a
   Ready for Review transition.

## Parity approval requested

Please decide separately:

- **Full-suite oracle scope:** upstream fixes for the three blockers or an explicitly
  documented scope change, retaining the two additional source caveats in the decision.
- **Parity sample scope:** whether the 15-task sample is acceptable with all five
  source-issue IDs set aside, while the full adapter retains all 150 tasks.
- **Native-loop plan:** five paired sanity tasks plus three 15-task repeats per
  side, both metrics and their matching rule, the proposed model/snapshot/settings,
  confirmed 2077ai rates, and the $15 combined model cap.
- **Scenario 3 supplement:** the pinned Codex experiment's scope, model/provider
  compatibility, preflight allowance, and separate model budget.
- **Infrastructure:** Daytona or local Docker Compose, with separate compute
  approval and provider preflight where needed.

No paid call, sanity run, formal parity run, publication, or final review request
is authorized by this proposal alone.
