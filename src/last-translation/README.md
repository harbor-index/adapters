# Last Translation Benchmark → Harbor Adapter

## Overview

| | |
|---|---|
| Source | [zouharvi/last-translation-benchmark](https://github.com/zouharvi/last-translation-benchmark) at `dff5868`, data [zouhar/last-translation-benchmark](https://huggingface.co/datasets/zouhar/last-translation-benchmark) `data/v1.json` at revision `a483825` |
| Tasks | **911**: every item of `LTBv1-eval`, the text-only evaluation subset |
| Task | Translate one hard input; write the translation to `/app/output/translation.txt` |
| Metric | **Pass rate (%)**: an item passes when an LLM judge passes every one of its hand-written verification rules |
| Judge | OpenAI-compatible chat model set by `LTB_JUDGE_MODEL` (required, no default); the parity runs used upstream's leaderboard judge, `google/gemini-3.8-flash` on OpenRouter |
| License | Code MIT, data CC BY 4.0 |
| Parity | Codex CLI on both sides, 70 items, 3 runs per side: original 13.33 ± 1.26, Harbor 12.38 ± 1.26; the run ranges overlap |
| Oracle | 890 of 911 pass; the judge fails the human reference of 21 items (listed under Notes) |

## What is Last Translation Benchmark?

Human-authored examples that break state-of-the-art machine translation, each
with verification rules that say how to check any future translation
objectively (for example: *"Nurse must be translated to its male version
(Krankenpfleger), not Krankenschwester."*). `LTBv1` has 3,456 items;
`LTBv1-eval` is the 911 text-only items meant for evaluation.

| LTBv1-eval | |
|---|---|
| Items | 911 |
| Language pairs | 117 (86 source languages, 21 target languages; 622 items into English) |
| Rules per item | 1 to 10 (median 1; 1,693 in all) |
| References | one human translation per item |

Upstream scores a model with one translation call per item (one user message,
`seed=0`), then one judge call per rule; the reply's last word decides pass or
fail (`scripts/41-score_leaderboard.py`).

## Adapter Features

- **Upstream's prompt, byte for byte.** `instruction.md` is upstream's
  translation prompt for the item, followed by one block saying where to write
  the answer. Copies of upstream's functions live in
  `src/last_translation/upstream.py`; unit tests pin the prompt strings.
- **Upstream's scoring.** `tests/judge.py` sends upstream's verification prompt
  for each rule and reads the reply with upstream's parser. Reward 1 only when
  every rule passes. An empty translation fails every rule with no judge call.
- **Separate verifier.** The judge runs in its own container
  (`environment_mode = "separate"`); the agent's container has no network beyond
  the agent's own model endpoint and never sees the rules, the reference or the
  judge's key.
- **Upstream's reply rules.** A degenerate reply becomes `"teapot"`, one with
  "our " 1,000 or more times becomes `teapot`, and a request the endpoint
  rejects as bad or unprocessable (HTTP 400/422) gets the reply `teapot`, as
  upstream's client does with its server's 418 for such requests. A wrong
  judge setting (an unsupported parameter, an unknown model name) gives the
  same status, and the verifier scores it the same way: a plain run with a
  broken judge setting shows 0%. To tell the two apart, each rule records the
  status and what the error body says (type, code, param, message, and the
  provider's reason from the error metadata; the key is removed), and
  `collect_parity.py` prints them and does not accept a run with
  a rejected request until someone has looked at it. The parity runs have
  none in 666 judge requests; the rejection path has run only against a local
  stub.
- **Outages are rerun.** Timeouts, 408/409/429 and 5xx are retried; if the
  judge stays unreachable, the trial has no valid reward and is run again (the
  original-side runner does the same). Each judge request has 120 s and
  6 tries. (The parity runs used 600 s per request; judging all rules of
  an item never took more than 50 s, so the shorter limit changes no result.)
- **Splits.** `full` (911), `parity` (70: one item from each of 70 language
  pairs), `sanity` (6). The id lists in `parity/` are the splits: `--split parity`
  and the original-side runner read the same file. (The lists were drawn with
  a fixed seed; a unit test, which needs the data file, keeps the sampler
  and the files equal.)

## Generated Task Structure

```
ltbv1-<id>/
├── task.toml              # name last-translation-benchmark/ltbv1__<id>; judge settings in [verifier.env]
├── instruction.md         # upstream's prompt + where to write the answer
├── environment/Dockerfile # python:3.13-slim (pinned digest), creates /app/output
├── solution/
│   ├── solve.sh           # oracle: copies the human reference
│   └── reference.txt
└── tests/
    ├── Dockerfile         # verifier image
    ├── test.sh            # runs judge.py, writes /logs/verifier/reward.txt
    ├── judge.py           # stdlib only: upstream's verify prompt + parser
    └── item.json          # source text, languages, verification rules
```

## Run Evaluation / Harness

The verifier calls the judge, so every run needs the judge's endpoint and key:

```bash
export OPENAI_API_KEY=...                # key for the judge endpoint
export OPENAI_BASE_URL=...               # OpenAI-compatible endpoint (default https://api.openai.com/v1)
export LTB_JUDGE_MODEL=...               # the judge model's name at that endpoint; required, no default
                                         # (parity runs: google/gemini-3.8-flash at https://openrouter.ai/api/v1)

# Oracle on all 911 tasks
harbor run -c src/last-translation/run_last-translation.yaml

# Any agent on one task
harbor run -p datasets/last-translation/ltbv1-149 -a codex -m openai/<model>
```

An installed agent can read the key it runs with. When that key can call more
than one model, give the agent its own endpoint and key
(`--base-url <url> --api-key-name <variable>`), as the parity runs do; the
judge keeps `OPENAI_API_KEY` / `OPENAI_BASE_URL`.

## Usage: Create Task Directories

```bash
cd src/last-translation
uv run last-translation --output-dir ../../datasets/last-translation                       # all 911
uv run last-translation --split parity --output-dir ../../datasets/last-translation-parity  # 70
uv run last-translation --split sanity --output-dir ../../datasets/last-translation-sanity  # 6
```

The data file is downloaded once at the pinned revision and checked against its
sha256; `--data-path` takes a local copy.

## Comparison with Original Benchmark (Parity)

**Result: the run ranges overlap.** Original 13.33 ± 1.26, Harbor 12.38 ± 1.26
(pass rate in %, mean ± sample SEM over 3 runs).

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|---|---|---|---|---|---|---|
| codex@0.171.0 | openai/deepseek-v4.1-flash | Pass rate (%) | 3 | 70 of 911 (7.7%) | 13.33 ± 1.26 | 12.38 ± 1.26 |

| Run | Original | Harbor |
|---|---|---|
| 1 | 11.43 (8 of 70) | 14.29 (10 of 70) |
| 2 | 15.71 (11 of 70) | 10.00 (7 of 70) |
| 3 | 12.86 (9 of 70) | 12.86 (9 of 70) |
| Range | 11.43 to 15.71 | 10.00 to 14.29 |

Judge: the API reported `google/gemini-3.8-flash` for all 666 judge requests
(original 341, Harbor 325) and rejected none.

Code since the runs: three changes to the judge code, none of which changes a
score. The request limit was 600 s (now 120 s; no item's judging took more
than 50 s), the judge model name had a default (the runs set it explicitly),
and the error text of a rejected request was not stored (none was rejected).
The task files the Harbor runs used differ from the current ones only in
`tests/judge.py` and in the `task.toml` lines for these settings.

Per-item gap, Harbor minus original, mean and 95% t-interval over the 70
items: −0.95 [−5.23, +3.32]. Every run scored all 70 items on both sides.

Four things a reader should know, each detailed below:

| Topic | Short version |
|---|---|
| Agent endpoint | The agent reaches a relay that serves one model; the judge has its own key |
| Provider changes | The provider changed the served model snapshot during run 1 and capped output length during run 2 |
| Interruptions | Three; attempts they cut short were run again; one item of run 3 was treated unevenly |
| Agent self-calls | The agent's shell commands also called the relay: the same model, on both sides |

### Settings

Upstream has no agent, so the original side is a fork of upstream at `dff5868`
with an added `agents/` runner (https://github.com/gloriaowowo/last-translation-benchmark/tree/c90784bbd283d73901aceefadffc2ce3ecdf19b3, branch `harbor-parity`;
upstream's code is unchanged; the branch adds `agents/`,
`tests/test_agents.py`, `pyproject.toml`, `uv.lock`, a README note and a
`.gitignore` line). The runner
runs the Codex CLI in a container built like the Harbor task and scores the
answer with upstream's verification prompt and parser.

| | Original side | Harbor side |
|---|---|---|
| Runner | Fork's `agents/` runner (`python -m agents.codex_agent`) | Built-in `codex` agent, `run_last-translation_codex.yaml` |
| Agent | Codex CLI 0.171.0, `deepseek-v4.1-flash`, reasoning effort high, web search off | same |
| Instruction | The Harbor task's `instruction.md`, byte for byte | same |
| Container | `python:3.13-slim` (pinned digest), 1 CPU, 1 GB; local Docker (Colima), 2 items at a time | same |
| Agent endpoint | Single-model relay (`--agent-base-url`, `--agent-api-key-name`) | Same relay (`--base-url`, `--api-key-name`) |
| Network while the agent works | The relay's host only (Harbor's egress sidecar, used unchanged by the fork) | same |
| Time limits | Agent 900 s, Codex install 1,800 s | same |
| Judge | `google/gemini-3.8-flash` on OpenRouter, upstream's verification prompt and parser, one call per rule; run on the host | same, in the separate verifier |
| Items | 70 (`parity/parity_ids.txt`) | same |
| Runs | 3, 2026-12-16 to 2026-12-18 (UTC); both sides of a run at the same time | same |

The judge model and provider are the ones upstream's scorer uses
(`scripts/41-score_leaderboard.py`: `google/gemini-3.8-flash` through OpenRouter).

### Agent endpoint: a single-model relay

Codex runs shell commands, and those commands can read the key Codex was
started with. A key that can call several models lets the agent ask other
models for the answer
([harbor-framework/harbor#4838](https://github.com/harbor-framework/harbor/issues/4838)).
A first set of runs, where agent and judge shared one multi-model key, showed
such calls on both sides; those runs are not reported here.

In the reported runs the agent gets the address of a relay and a run token.
The relay holds the provider key (`https://app.ppapi.ai/v1`); the judge's key
is a different one that the agent never receives.

| Relay rule | Detail |
|---|---|
| Model | Forwards a request only when it names `deepseek-v4.1-flash`; any other name gets 403 |
| Paths | `POST /v1/responses`, `POST /v1/chat/completions`; `GET /v1/models` lists only that model |
| Tools | Tools the client runs (`function`, `custom`, `local_shell`); hosted tools such as web search get 403 |
| Fields | Fallback-model, provider-routing, plugin and stored-conversation fields get 403 |
| Log | One line per request: time, path, model, decision, tool types; no keys and no bodies |

What the relay log shows for the three runs (both sides together):

| Requests | Count |
|---|---|
| Forwarded, all naming `deepseek-v4.1-flash` | 6,186 |
| … from Codex itself (`/v1/responses`) | 4,322 |
| … from the agent's own shell commands (`/v1/chat/completions`) | about 1,860 |
| Naming another model (14 different names) | 33, all refused |
| Asking for a hosted tool | 0 |
| Other paths (2,948 of them Codex's WebSocket attempt, after which it uses HTTP) | 2,973, all refused |
| Without a valid run token (mostly the run script's check every 5 minutes; about 60 from agent containers) | 367, all refused |
| `GET /v1/models` | 67, answered with the one model name |
| Other (2 other methods, 1 body that is not JSON, 2 while the provider was unreachable) | 5, all refused |
| All requests | 9,631 |

**Agent self-calls.** In 7 to 15 counted attempts per run and side (original
7 / 11 / 13, Harbor 12 / 9 / 15; counted: a shell command that names
`chat/completions`), Codex used `curl` or Python to send its own requests to the relay, for example to ask for a
second translation. The relay answers these with the same model, so every
model output an agent saw came from a request for `deepseek-v4.1-flash`. Both
sides allow the same calls.

**Gaps that remain.** Public host names resolve inside the agent's container
and a TCP connection to them opens; the TLS handshake then fails, so no page
content arrives. The egress allowlist works per host, so every port
of the relay's host accepts a connection, including the VM's ssh port (key
login only); no port other than the relay's returned content. The relay log
has no model name from the provider's replies (see the next section).

### Provider changes during the runs

Both sides of a run ran at about the same time, so each run compares the two
sides under about the same provider state (both changes below fell inside a
run). Run 1 and runs 2 and 3 differ in provider state.

| Change | When (UTC) | How it shows |
|---|---|---|
| Served snapshot `deepseek-v4-1-flash-261017` → `deepseek-v4-1-flash-261214` | 2026-12-17, between about 02:40 and 03:35 (inside run 1, which ended 05:01) | The model name in replies to the agents' own calls; seen in 13 and 45 transcripts |
| Output capped at 8,192 tokens per response | From about 06:50 on 2026-12-17 (inside run 2) | Before: 15 responses were longer (largest 23,110 tokens). After: none |

The cap cuts long reasoning, Codex stops with `Incomplete response returned,
reason: max_output_tokens`, and the attempt is scored with whatever is in the
answer file (the rule below). Such endings: Harbor 0 / 14 / 13, original
1 / 11 / 6 in runs 1 / 2 / 3. Over runs 2 and 3 that is 27 of 140 against 17
of 140 (Fisher's exact test, two-sided, p = 0.14).

The result without these attempts:

| | Original | Harbor |
|---|---|---|
| All 70 items (reported) | 11.43 / 15.71 / 12.86 = 13.33 ± 1.26 | 14.29 / 10.00 / 12.86 = 12.38 ± 1.26 |
| Without the 22 items that had such an ending in any run on any side (48 items) | 12.50 / 18.75 / 12.50 = 14.58 ± 2.08 | 12.50 / 14.58 / 16.67 = 14.58 ± 1.20 |
| Without the affected attempts only, per run | 11.59 / 18.64 / 14.06 | 14.29 / 12.50 / 14.04 |

The run ranges overlap in all three rows.

### Which attempts count

Same rule on both sides; `parity/collect_parity.py` applies it.

| What happened | Treatment |
|---|---|
| Agent finished | Scored |
| Agent hit the 900 s limit, or stopped on an output limit (`max_output_tokens`) | Scored with whatever is in the answer file |
| No answer file, or an empty one | Scored: every rule fails |
| Codex install failed, sandbox failed, judge unreachable, run stopped by an interruption | Not scored; the item runs again and its first scored attempt counts |

Scored attempts that did not finish normally:

| | Original 1 | Original 2 | Original 3 | Harbor 1 | Harbor 2 | Harbor 3 |
|---|---|---|---|---|---|---|
| Time limit | 4 | 7 | 4 | 4 | 4 | 4 |
| Output limit (`max_output_tokens`) | 1 | 11 | 6 | 0 | 14 | 13 |
| No or empty answer (all causes) | 4 | 15 | 9 | 3 | 15 | 16 |

Every Codex transcript on both sides was checked: every failed turn ended on
`max_output_tokens`, and every other unfinished attempt ended at the time
limit. Every non-empty answer was judged; no judge failure was scored.

### Interruptions

| When (UTC) | What happened | What was done |
|---|---|---|
| 2026-12-16 ~16:41 to 12-17 01:48 | The host slept and Docker stopped (run 1) | Run 1 resumed; scored items kept |
| 2026-12-17 about 09:15 to 13:07 | Network outage of at least 10 minutes (last forwarded request 09:14, install failures until 09:24); the run script's watchdog stopped both sides at 09:25 (run 2) | Run 2 resumed at 13:07 |
| 2026-12-17 21:39 to 22:39 | Provider and judge unreachable; the watchdog stopped both sides at 21:44 (run 3) | Run 3 resumed at 22:39 |

Attempts that were not counted:

| Side | Attempts | What they were |
|---|---|---|
| Harbor | 14 trials set aside before a resume (kept under `interrupted/`) | 10 failed installs, 2 stopped during the install, 2 without a result file whose logs end in the install step |
| Harbor | 3 retries inside a job, 2 run-1 trials removed by `harbor job resume` | Sandbox or install failures (retries); the 2 removed trials left no files |
| Original | 25 `.attemptN` folders with a record | Failed installs (`sandbox_error`) |
| Original | 6 `.attemptN` folders with only the instruction | Stopped by an interruption before the runner wrote a record: items 3247 and 3283 (run 1), 3238 and 5171 (run 2), 3247 and 3320 (run 3) |

No uncounted attempt has an answer file or a transcript. For the 6 stopped
fork attempts the files cannot show whether Codex had started; by the timing,
it probably had in item 3247 of run 3 (stopped 21 minutes after its start).

**Item 3320 in run 3 was treated unevenly.** The third interruption hit both
sides while they worked on this item.

| Side | What happened | Counted as |
|---|---|---|
| Harbor | The attempt ran 21:28 to 21:43, the last minutes into the provider outage, and ended at the time limit | Failed (the time-limit rule) |
| Original | The attempt that started at 21:35 was stopped by the watchdog; the item ran again after the resume | Passed |

Without this item, run 3 is 11.59 (original) and 13.04 (Harbor); the ranges
still overlap.

### Cost

| Part | Tokens | Estimate |
|---|---|---|
| Codex, original side, 3 runs | 36.3M input (34.8M cached), 1.86M output | about $2.9 |
| Codex, Harbor side, 3 runs | 39.6M input (37.9M cached), 2.25M output | about $3.5 |
| Judge, parity, both sides | 666 calls, ~130 input + ~150 output each | about $0.4 |
| Judge, oracle on 911 and sanity checks | ~1,720 calls | about $1.1 |
| **Total** | | **about $8** |

The provider's price for `deepseek-v4.1-flash` is unknown. The estimate uses
the list price most providers in LiteLLM's table give for it ($0.30 / M input,
$0.006 / M cached input, $1.20 / M output) and LiteLLM's `gemini-3.8-flash`
price ($0.75 / M input, $3.75 / M output). Token counts come from Codex's
session files of the counted attempts. The agents' own calls to the relay
(about 1,860 requests) and the uncounted attempts are outside the estimate.
Harbor's `cost_usd` is empty because LiteLLM has no price for
`openai/deepseek-v4.1-flash`.

### Reproduce

The relay (`proxy.py`), the run script with its watchdog and the helper that
sets aside interrupted trials are stored with the run folders: https://huggingface.co/datasets/gigiiii2025/last-translation-parity-experiments/tree/79c125a3114ca0ac5b48ee92dfaf2ca0faf68e90/adapters/last-translation/codex-parity.

```bash
# 1. Relay, on a host the agent containers can reach and that runs nothing else
#    (the egress allowlist opens every port of that host)
export UPSTREAM_BASE_URL=...   # the provider's OpenAI-compatible endpoint
export UPSTREAM_API_KEY=...    # the provider key; it stays with the relay
export ALLOWED_MODEL=deepseek-v4.1-flash RUN_TOKEN=<random string> PORT=8787
python3 proxy.py

# 2. Judge and agent settings, for both sides
export OPENAI_API_KEY=...                           # the judge's key
export OPENAI_BASE_URL=https://openrouter.ai/api/v1
export LTB_JUDGE_MODEL=google/gemini-3.8-flash
export LTB_AGENT_API_KEY=<the run token>

# 3. Harbor side, run i (from the repository root)
(cd src/last-translation && uv run last-translation --split parity --output-dir ../../datasets/last-translation-parity)
uv run --project src/last-translation --extra parity harbor run -y \
  -c src/last-translation/run_last-translation_codex.yaml \
  --base-url http://<relay host>:8787/v1 --api-key-name LTB_AGENT_API_KEY --job-name codex-relay-run1

# 4. Original side, run i (from the fork's root; start again with the same --run-name to resume)
uv run python -m agents.codex_agent --model deepseek-v4.1-flash --reasoning-effort high \
  --agent-base-url http://<relay host>:8787/v1 --agent-api-key-name LTB_AGENT_API_KEY \
  --judge-model google/gemini-3.8-flash --data <v1.json> --case-ids-file <adapter>/parity/parity_ids.txt \
  -e docker --num-workers 2 --setup-timeout-sec 1800 --output-dir jobs --run-name codex-relay-run1

# 5. Compare (from src/last-translation)
uv run --extra parity python parity/collect_parity.py --ids parity/parity_ids.txt \
  --original <fork>/jobs/codex-relay-run1 --original <fork>/jobs/codex-relay-run2 --original <fork>/jobs/codex-relay-run3 \
  --harbor ../../jobs/codex-relay-run1 --harbor ../../jobs/codex-relay-run2 --harbor ../../jobs/codex-relay-run3 \
  --json metrics.json
```

`collect_parity.py` re-checks every judge verdict with upstream's parser,
checks that all runs share one Codex version, model, judge, judge endpoint,
upstream commit (this adapter's) and data revision, that every score file is
for its own item, that the judge API named one model and rejected no request
(a rejected request can be accepted with `--accept-judge-rejections`; the
counts then go into the metrics block), and claims parity only when every run scored every item and the run ranges
overlap. Run folders: https://huggingface.co/datasets/gigiiii2025/last-translation-parity-experiments/tree/79c125a3114ca0ac5b48ee92dfaf2ca0faf68e90/adapters/last-translation/codex-parity.

Dataset PR: https://github.com/harbor-framework/harbor-datasets/pull/387. Parity PR: https://huggingface.co/datasets/harborframework/parity-experiments/discussions/387 (empty for now: that repository is over its file limit, so the run folders are at the link above).

## Notes & Caveats

- **Oracle: 890 of 911.** Jobs `ltb-oracle-911` plus `ltb-oracle-911-retry`
  (141 items whose judge was unreachable during a DNS outage), judged with
  `gemini-3.8-flash` on the provider endpoint on 2026-12-12 and 12-13, before the parity
  judge moved to OpenRouter. The judge fails one rule of the human reference
  on 21 items: 578, 957, 1040, 1313, 1372, 1718, 2023, 2726, 2762, 2987, 3000,
  3165, 3167, 3999, 4108, 4214, 4220, 4836, 5017, 5053, 5126. Example: item
  1040's reference "Lies won't last forever" fails the rule "lies will not last
  long". These are judge readings of the rules; the tasks stay in the dataset
  as upstream has them. None of the 21 is in the parity set.
  A rule near the line can get another reading on another judge call: on
  2026-12-20 the oracle ran again on the 70 parity tasks (current task files,
  `google/gemini-3.8-flash` on OpenRouter, 133 judge requests) and passed 69;
  the judge failed one rule of item 378's reference, which it had passed on
  12-13. A no-op agent on the same 70 tasks scores 0.
- **The agent can read its key.** An installed agent's shell commands can read
  the key and endpoint it runs with
  ([harbor-framework/harbor#4838](https://github.com/harbor-framework/harbor/issues/4838)).
  The parity runs give the agent a single-model relay and a run token (see
  Parity); the agent still sends its own requests to that relay, which answers
  with the same model.
- **Item 378.** Upstream's own stored checks fail its reference on 1 of 4
  rules. `gemini-3.8-flash` passed all four on 12-13 (provider endpoint) and
  failed one on 12-20 (OpenRouter).
- **Agent setup.** Upstream makes one model call per item. The parity uses
  Codex on both sides, so the parity numbers compare the two harnesses with one
  agent; upstream's leaderboard numbers come from single calls.
- **Outages.** Upstream scores a call that keeps failing as a fail. Here both
  sides run such an item again, so API outages do not lower the score. One
  item of run 3 is an exception (item 3320, see Interruptions).
- **Trailing newlines.** The verifier drops trailing newlines from the answer
  file (file-writing agents usually end files with one); the fork's runner
  applies the same rule.
- **No reply cache.** Upstream's scorer asks its server to cache judge replies;
  every call here is fresh, so repeated runs are independent samples.
- **Public answers.** References are public on Hugging Face, so the agent phase
  has no network. Harbor still allows the model endpoint of an installed agent.
- **Not adapted.** The 2,545 other `LTBv1` items: those with images, audio or
  video, and those outside the eval subset.

## Installation / Prerequisites

- Python ≥ 3.13, [uv](https://docs.astral.sh/uv/), Docker (or a Daytona key).
- An OpenAI-compatible endpoint and key for the judge.
- Parity tooling: `uv sync --extra parity` (Harbor 0.28.0).
- Tests: `uv run pytest -q`.

## Troubleshooting

| Symptom | Cause |
|---|---|
| Trial is a verifier error, no reward | Judge unreachable or `OPENAI_API_KEY` missing in the verifier; see `verifier/test-stdout.txt` |
| `has sha256 ..., expected ...` | The data file is not `v1.json` at revision `a483825` |
| Reward 0 with no judge calls | The answer file is missing or empty |
| Codex trial fails before launch | Codex install failed or ran out of time (slow network); rerun the item |

## Citation

```bibtex
@misc{zouhar2026translationbenchmark,
  title={Last Translation Benchmark},
  author={Vilém Zouhar and others},
  year={2026},
  eprint={2609.04173},
  archivePrefix={arXiv},
  primaryClass={cs.CL},
  url={https://arxiv.org/abs/2609.04173},
}
```

Upstream asks to truncate the (very long) author list or cite as `author={LTB}`.

## Authors & Contributions

Adapter by Gloria Tan. Benchmark by Vilém Zouhar and the Last Translation
Benchmark contributors.
