# Proposed parity experiment for Human Behavior Bench V1

**For review by the Harbor-Index team · Hefan Zhang · 2026-11-29**

I propose adapting all 239 released cases across Finance (60), Health (40), Recreation (84), and Values (55). Each task predicts a cohort’s survey response distribution. The original notebooks provide the prompts, labels and deterministic scorer. The tracker currently lists this benchmark as “Not adaptable right now”. Could you approve the public239 scope for this contribution? [Benchmark](https://www.runrehearsals.com/human-behavior-bench) · [Tracker entry](https://docs.google.com/spreadsheets/d/1mJbiASPm32DDNzEnV6eDGwpEf3FlMUe5dhkZmFjjSoo/edit#gid=621022018&range=A45:O45)

## Oracle result for review

The same oracle submitted the published proportions for every case in two complete Harbor Docker runs. Each run finished all 239 trials with zero exceptions and zero retries.

| Verifier | Cases at exactly 1.0 | Other rewards | Mean reward |
|---|---:|---|---:|
| Published Kaggle scoring (default) | 148 | 88 × 0.99995, 3 × 0.99990 | 0.999980334728 |
| Normalize single-choice reference (`--normalize-reference`) | 239 | — | 1.0 |

Kaggle normalizes the prediction and compares it with the rounded published reference. For example, the reference mass for `hbb-finance-0015` is 0.9999, so the best reward any unit-sum prediction can attain is 0.99995. The optional verifier divides each single-choice reference by its own sum before scoring. This also changes scores for some model predictions. The default verifier reached the published ceiling on every case. [Paired trial results](evidence/oracle-public239.csv) · [Normalized-run terminal output](evidence/oracle-normalized239.png)

I propose using the published Kaggle metric on both sides for parity. If you prefer normalized references for parity, I will apply that convention to the original-side runner as well before starting.

## Proposed comparison

| Decision | Proposal |
|---|---|
| Scope and sampling | Freeze 50 distinct survey questions (20.92% of public cases) before inference. Allocate category quotas in proportion to the public split using the largest-remainder method. Sample 13 Finance, 8 Health, 18 Recreation and 11 Values cases. In that category order, use one Python RNG seeded with 20261129 to shuffle each category in notebook order and take the first cases with distinct question IDs until its quota is filled. All released cases are unordered single choice. The adapter regenerates the subset with `--split parity`. [Frozen case IDs](src/human_behavior_bench/parity_ids.json) |
| Original side | Execute the pinned Kaggle notebook’s original case function and category aggregation. Replace the Kaggle chat context and proxy with a stateless OpenAI-compatible endpoint. The local bridge omits Kaggle’s platform cache, scheduler and outer infrastructure retries. |
| Harbor side | Run `human-behavior-direct@0.1.0` through Harbor 0.23.0 in Docker. The host-side agent submits the upstream prompt, writes raw output to the task container and lets the verifier normalize and grade it once. Both sides share the transport. A local fixture exercised a malformed response followed by a valid response. |
| Model and settings | Request `gpt-5.4-mini-2026-03-17` on the same 2077AI Chat Completions route for both runners. Use the upstream prompt and strict JSON schema with `reasoning_effort="low"` and `max_completion_tokens=2048` (reasoning and visible output combined). The shared transport omits the notebook’s temperature and generation seed for this snapshot. The case-selection seed remains 20261129. Record the returned model ID and token usage. |
| Run sequence | First run cases 28, 42, 305, 583 and 952 once per side (10 task-runs), then inspect the requests and per-case scores. Run all 50 cases once on each side before proceeding to rounds two and three. The formal comparison has 150 task-runs per side, 300 in total. Including sanity, budget for 310 predictions, up to 620 API calls if every prediction needs its second format attempt. Report the formal rounds separately. |
| Reporting | Report the four original category rewards and a separately labeled case-weighted mean over the 50 tasks. For each metric provide each side’s three raw run scores, mean ± sample SEM, overlap of run-score ranges and MSE between corresponding run scores. Log exact model, request parameters, raw responses, retries, per-case scores and cost. Investigate missing cases or non-overlapping ranges before interpreting results. |

## Cost and API key request

I request **one team-issued 2077AI inference key with a $8 model budget** for both runners. The proposed setup uses local CPU Docker and a deterministic scorer. It needs no Daytona, Kaggle, or separate judge key. The runner reads `HBB_BASE_URL` and `HBB_API_KEY` on the host.

| Budget assumption | Estimated inference cost (USD) |
|---|---:|
| 310 calls × 300 input and 316 billed output tokens (60 visible + 256 reasoning allowance) | $0.51 |
| 620 calls × 300 input and the full 2,048 billed output tokens (one format retry on every task-run) | $5.85 |

OpenAI lists uncached input at $0.75 and output at $4.50 per million tokens for this snapshot. Offline counts for the 50 cases give 157–207 tokens per prompt and 18–59 per JSON-formatted oracle answer. The 300-input estimate includes the schema and chat framing. The 256 reasoning tokens per call are a budgeting assumption. After approval, use the five paired sanity cases to check actual billed completion tokens and the gateway rate before the three formal rounds. The $8 request includes headroom over the $5.85 retry scenario at list prices. [Model pricing](https://developers.openai.com/api/docs/models/gpt-5.4-mini) · [Completion-token accounting](https://developers.openai.com/api/docs/guides/token-counting)

Could you confirm the public239 scope, published Kaggle scoring, local notebook bridge, and availability of this snapshot on the parity endpoint? If approved, please share the endpoint and key privately. Model parity is awaiting review. [Harbor-Index contribution guide](https://www.harbor-index.org/contribute#parity)
