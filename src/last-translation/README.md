# Last Translation Benchmark → Harbor Adapter

## Overview

| | |
|---|---|
| Source | [zouharvi/last-translation-benchmark](https://github.com/zouharvi/last-translation-benchmark) at `dff5868`, data [zouhar/last-translation-benchmark](https://huggingface.co/datasets/zouhar/last-translation-benchmark) `data/v1.json` at revision `a483825` |
| Tasks | **907** of the 911 items of `LTBv1-eval`, the text-only evaluation subset (4 are left out, see [Excluded items](#excluded-items)) |
| Task | Translate one hard input; write the translation to `/app/output/translation.txt` |
| Metric | **Pass rate (%)**: an item passes when an LLM judge passes every one of its hand-written verification rules |
| Judge | OpenAI-compatible chat model set by `LTB_JUDGE_MODEL` (required, no default); the results here use `gemini-3.1-pro-preview`, one of upstream's six reference verifiers and the one whose verdicts upstream releases (field `verified`); upstream's leaderboard scorer is `gemini-3.8-flash` |
| License | Code MIT, data CC BY 4.0 |
| Parity | Codex CLI on both sides, 69 items, 3 runs per side: original 13.04 ± 1.45, Harbor 12.56 ± 2.11; the run ranges overlap |
| Oracle | 906 of 907 human references pass in one run; the other one (673) passes 4 of 5 repeats |

## What is Last Translation Benchmark?

Human-authored examples that break state-of-the-art machine translation, each
with verification rules that say how to check any future translation
objectively (for example: *"Nurse must be translated to its male version
(Krankenpfleger), not Krankenschwester."*). `LTBv1` has 3,456 items;
`LTBv1-eval` is the 911 text-only items meant for evaluation.

| | LTBv1-eval | This adapter |
|---|---|---|
| Items | 911 | 907 |
| Language pairs | 117 (86 source languages, 21 target languages) | same |
| Items into English | 622 | 619 |
| Rules per item | 1 to 10 (median 1; 1,693 in all) | 1 to 10 (median 1; 1,682 in all) |
| References | one human translation per item | same |

Upstream scores a model with one translation call per item (one user message,
`seed=0`), then one judge call per rule; the reply's last word decides pass or
fail, or the whole reply when the last word is neither (`scripts/41-score_leaderboard.py`).

## Adapter Features

- **Upstream's prompt, byte for byte.** `instruction.md` is upstream's
  translation prompt for the item, followed by one block saying where to write
  the answer. Copies of upstream's functions live in
  `src/last_translation/upstream.py`; unit tests pin the prompt strings.
- **Upstream's scoring.** `tests/judge.py` sends upstream's verification prompt
  for each rule and reads the reply with upstream's parser. Reward 1 only when
  every rule passes. An empty translation fails every rule with no judge call.
- **Separate verifier.** The judge runs in its own container
  (`environment_mode = "separate"`); the agent's container gets no content from the
  network beyond the agent's own model endpoint (public names resolve and a
  connection opens, the TLS handshake fails) and never sees the rules, the
  reference or the judge's key.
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
  a rejected request until someone has looked at it. The parity results have
  none in 642 judge requests; the rejection path has run only against a local
  stub.
- **Outages are rerun.** Timeouts, 408/409/429 and 5xx are retried; if the
  judge stays unreachable, the trial gets no reward. Run it again with
  `harbor jobs resume -p <job> -f RewardFileNotFoundError`; the original-side
  runner has the same rule. Each judge request has 120 s and 6 tries.
- **Splits.** `full` (907), `parity` (69: one item from each of 69 language
  pairs), `sanity` (6). The id lists in `parity/` are the splits: `--split parity`
  and the original-side runner read the same file. (The lists were drawn from
  all 911 items with a fixed seed, and the excluded items then left out; a unit
  test, which needs the data file, keeps the sampler and the files equal.)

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
                                         # (results here: gemini-3.1-pro-preview at https://app.ppapi.ai/v1, the
                                         #  Harbor team's API proxy; on OpenRouter: google/gemini-3.1-pro-preview)

# From the registry, once the dataset is published
harbor run -d last-translation-benchmark/ltbv1 -a <agent> -m <model>

# Oracle on all 907 tasks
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
uv run last-translation --output-dir ../../datasets/last-translation                       # all 907
uv run last-translation --split parity --output-dir ../../datasets/last-translation-parity  # 69
uv run last-translation --split sanity --output-dir ../../datasets/last-translation-sanity  # 6
```

The data file is downloaded once at the pinned revision and checked against its
sha256; `--data-path` takes a local copy. An output folder that an earlier
version filled with all 911 tasks needs `--overwrite`, which also removes the
four excluded tasks.

## Comparison with Original Benchmark (Parity)

**Result: the run ranges overlap.** Original 13.04 ± 1.45, Harbor 12.56 ± 2.11
(pass rate in %, mean ± sample SEM over 3 runs).

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|---|---|---|---|---|---|---|
| codex@0.171.0 | openai/deepseek-v4.1-flash | Pass rate (%) | 3 | 69 of 907 (7.6%) | 13.04 ± 1.45 | 12.56 ± 2.11 |

| Run | Original | Harbor |
|---|---|---|
| 1 | 11.59 (8 of 69) | 15.94 (11 of 69) |
| 2 | 15.94 (11 of 69) | 8.70 (6 of 69) |
| 3 | 11.59 (8 of 69) | 13.04 (9 of 69) |
| Range | 11.59 to 15.94 | 8.70 to 15.94 |

Per-item gap, Harbor minus original, mean and 95% t-interval over the 69
items: −0.48 [−3.98, +3.02]. After the reruns of interrupted attempts, every
item has one counted attempt per run and side; 62 of the 414 left no answer
and count as failed (original 28, Harbor 34).

**Two judgings.** The agents ran once, 2026-12-16 to 2026-12-18, on 70 items,
judged as they ran with `google/gemini-3.8-flash`, upstream's leaderboard
judge. On 2026-12-27 the stored answers of both sides were judged again with
`gemini-3.1-pro-preview`, and item 378 left the comparison because its human
reference fails that judge in 4 of 5 repeats ([Excluded items](#excluded-items)).
Its attempts fail on both sides in every run under both judges, so leaving it
out changes no run's number of passes, only the denominator. The results above
are from the second judging. The run ranges overlap in all four views:

| Judge | Items | Original runs | Harbor runs | Original | Harbor | Per-item gap, Harbor minus original |
|---|---|---|---|---|---|---|
| `gemini-3.8-flash` | 70 | 11.43 / 15.71 / 12.86 | 14.29 / 10.00 / 12.86 | 13.33 ± 1.26 | 12.38 ± 1.26 | −0.95 [−5.23, +3.32] |
| `gemini-3.8-flash` | 69 | 11.59 / 15.94 / 13.04 | 14.49 / 10.14 / 13.04 | 13.53 ± 1.28 | 12.56 ± 1.28 | −0.97 [−5.30, +3.37] |
| `gemini-3.1-pro-preview` | 70 | 11.43 / 15.71 / 11.43 | 15.71 / 8.57 / 12.86 | 12.86 ± 1.43 | 12.38 ± 2.08 | −0.48 [−3.92, +2.97] |
| **`gemini-3.1-pro-preview`** | **69** | **11.59 / 15.94 / 11.59** | **15.94 / 8.70 / 13.04** | **13.04 ± 1.45** | **12.56 ± 2.11** | **−0.48 [−3.98, +3.02]** |

The first row is the result posted on the adapter PR on 2026-12-19, before
the judge changed. The judges differ on three attempts: original run 3,
item 4586 (pass under `gemini-3.8-flash`, fail under `gemini-3.1-pro-preview`);
Harbor run 1, item 1751 (fail, then pass); Harbor run 2, item 3811 (pass, then
fail).

**What the subset can show.** 17 of the 69 items pass in at least one of the
six runs; the other 52 fail in every run on both sides. A run has 6 to 11
passes. The comparison would show a large gap between the two sides; a gap
of a few points (the interval above is about ±3.5 points wide) can stay
unseen.

The two judges give the same verdict on 349 of the 352 attempts on the 69
items that have an answer (355 of 358 on the 70); the other 62 are empty and
fail without a judge call. In the second
judging the API reported `gemini-3.1-pro-preview` for all 642 judge requests on
the 69 items (original 329, Harbor 313) and rejected none.

The task files of the agent runs differ from the current ones only in
`tests/judge.py` and in the `task.toml` lines for the judge's settings (time
limits, required judge model name). The second judging used the current files.

Four things a reader should know, each detailed below:

| Topic | Short version |
|---|---|
| Agent endpoint | The agent reaches a relay that serves one model and never holds a provider key |
| Provider changes | The provider changed the served model snapshot during run 1 and capped output length during run 2 |
| Interruptions | Three; attempts they cut short were run again; one item of run 3 was treated unevenly |
| Agent self-calls | The agent's shell commands also called the relay: the same model, on both sides |

Pass rates below are for the 69 items and the second judging. The relay log,
self-call and interruption records cover all 70 items the agents ran on.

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
| Judge | `gemini-3.1-pro-preview` at `https://app.ppapi.ai/v1`, upstream's verification prompt and parser, one call per rule; run on the host | same, in the separate verifier |
| Items | 69 (`parity/parity_ids.txt`); the agents ran these and item 378 | same |
| Runs | 3, 2026-12-16 to 2026-12-18 (UTC); both sides of a run at the same time; judged 2026-12-27 | same |
| Order | A 6-item sanity check (`parity/sanity_ids.txt`) before the first set of runs; four one-item probes through the relay before the reported runs; run 1; then runs 2 and 3 | same |

**Why this judge.** The paper builds the benchmark with Gemini 3.1 Pro:
contributors saw its verdict on each rule while they wrote an item ("we use
Gemini 3.1 Pro with Prompt 2", Section 2), and it is one of the verifiers in
the paper's Main Table 2. The paper names no single scorer and reports that
pass rates are stable across verifiers. In upstream's code, six models check
each human reference (`scripts/20c-verify_by_extra_models.py`). An item can enter
`LTBv1-eval` only when its reference passes every rule under at least 75% of
the models that gave a complete set of verdicts
(`scripts/03a-prepare_release.py`).
Of the six, upstream releases the verdicts of Gemini 3.1 Pro with the data
(field `verified`). `gemini-3.8-flash`, which the paper does not name, scores
the leaderboard (`scripts/41-score_leaderboard.py`). The first oracle run here used the
leaderboard judge and failed 21 of the 911 human references (2026-12-13).
The judge was changed after that run, to the paper's verifier, whose verdicts
on the references are public. A full run of the 911 references with it came first
(2026-12-20 and 12-24, 907 pass; [Excluded items](#excluded-items)); then the
change was put to the reviewers on the adapter PR on 2026-12-25, before the
second judging. Pass rates under this judge are not
on the same scale as upstream's leaderboard numbers.

The judge and the item list changed after a parity result was public:

| Date (UTC) | Event |
|---|---|
| 2026-12-07 | Harbor team's guidance for this adapter (Discord): the judge is the paper's model |
| 12-13 | Plan on the adapter PR: `gemini-3.8-flash`, the leaderboard scorer, with the question whether the paper's judge differs. Oracle with it: 890 of 911 |
| 12-16 to 12-18 | Agent runs, judged as they ran with `gemini-3.8-flash` |
| 12-19 | First parity result on the PR: 13.33 ± 1.26 vs 12.38 ± 1.26 (70 items) |
| 12-20 | Upstream's release script read: the released verdicts on the references are Gemini 3.1 Pro's |
| 12-20, 12-24 | Full reference run with `gemini-3.1-pro-preview`: 907 of 911 |
| 12-25 | Judge change proposed on the PR, item 378 named as a likely exclusion. One reviewer agreed to the judge and asked that the left-out references stay documented (12-25, 12-28); a core reviewer's answer is still open |
| 12-27 | Oracle with `harbor run` (908 of 911) and, in the same hours, the second judging of the stored answers; after both, the five repeats and the exclusion rule |

### Agent endpoint: a single-model relay

Codex runs shell commands, and those commands can read the key Codex was
started with. A key that can call several models lets the agent ask other
models for the answer
([harbor-framework/harbor#4838](https://github.com/harbor-framework/harbor/issues/4838)).
A first set of runs (2026-12-13 to 12-15, three per side on the same 70 items,
agent and judge on one multi-model key) showed such calls on both sides, in
9 to 15 scored attempts per run. Those runs are no part of the result,
and their folders are not published: the transcripts hold a provider key. As
recorded then (judge `gemini-3.8-flash`): original 15.71 / 8.57 / 17.14,
Harbor 10.00 / 12.86 and a third run left 2 items short when the judge
endpoint failed.

In the reported runs the agent gets the address of a relay and a run token.
The relay holds the provider key (`https://app.ppapi.ai/v1`); the agent never
receives that key or the judge's.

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
1 / 11 / 6 in runs 1 / 2 / 3. Over runs 2 and 3 that is 27 of 138 against 17
of 138 (Fisher's exact test, two-sided, p = 0.14).

The result without these attempts:

| | Original | Harbor |
|---|---|---|
| All 69 items (reported) | 11.59 / 15.94 / 11.59 = 13.04 ± 1.45 | 15.94 / 8.70 / 13.04 = 12.56 ± 2.11 |
| Without the 22 items that had such an ending in any run on any side (47 items) | 12.77 / 19.15 / 12.77 = 14.89 ± 2.13 | 14.89 / 12.77 / 17.02 = 14.89 ± 1.23 |
| Without the affected attempts only, per run | 11.76 / 18.97 / 12.70 | 15.94 / 10.91 / 14.29 |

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

`collect_parity.py` reads the Codex transcript of every attempt it would
count, on both sides, and prints the endings per run. In these runs every
failed turn carries Codex's output-limit message (`Incomplete response
returned, reason: max_output_tokens`), and every attempt without a turn end
reached the time limit; one of those, Harbor's item 3320 in run 3, timed out
during a provider outage (see Interruptions). The collector leaves an attempt
unscored, so the item has to run again, in three cases: a turn failed and no
later turn completed, unless the failure is Codex's message for an output
limit, an exhausted context or a refusal, or Harbor's error patterns name it
as one of those (a provider, relay or network failure ends a turn the same
way); the transcript has no turn end and the runner recorded no time limit;
there is no transcript, or it names no session. None of the 420 attempts is
such a case, and no two share a Codex session. Every non-empty
answer was judged; no judge failure was scored, and no stored judge reply is
empty or upstream's stand-in for a degenerate reply.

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

Without this item, run 3 is 10.29 (original) and 13.24 (Harbor); the ranges
still overlap.

### Cost

| Part | Tokens | Estimate |
|---|---|---|
| Codex, original side, 3 runs | 36.3M input (34.8M cached), 1.86M output | about $2.9 |
| Codex, Harbor side, 3 runs | 39.6M input (37.9M cached), 2.25M output | about $3.5 |
| First judging, `gemini-3.8-flash`: parity, oracle on 911, sanity checks | about 2,390 calls | about $1.5 |
| Second judging, `gemini-3.1-pro-preview`: parity | 666 calls | about $3 |
| Second judging, `gemini-3.1-pro-preview`: oracle on 911, repeats | about 1,800 calls | about $9 |
| **Total** | | **about $20** |

The provider's price for `deepseek-v4.1-flash` is unknown. The estimate uses
the list price most providers in LiteLLM's table give for it ($0.30 / M input,
$0.006 / M cached input, $1.20 / M output) and LiteLLM's `gemini-3.8-flash`
price ($0.75 / M input, $3.75 / M output). The second judging is an estimate
at about $0.005 per call (the author's record of 50 requests to this model at
another provider on 2026-12-20: $0.006 per call). Token counts come from Codex's
session files of the counted attempts. The agents' own calls to the relay
(about 1,860 requests), the uncounted attempts, the first set of runs with a
shared key (not reported) and the offline reference run are outside the estimate.
Harbor's `cost_usd` is empty because LiteLLM has no price for
`openai/deepseek-v4.1-flash`.

### Reproduce

The relay (`proxy.py`), the run script with its watchdog and the helper that
sets aside interrupted trials are stored with the run folders: https://huggingface.co/datasets/gigiiii2025/last-translation-parity-experiments/tree/a49b6c50ce2f82c3c0608420918295cf4a9f1dc5/adapters/last-translation/codex-parity.

```bash
# 1. Relay, on a host the agent containers can reach and that runs nothing else
#    (the egress allowlist opens every port of that host)
export UPSTREAM_BASE_URL=...   # the provider's OpenAI-compatible endpoint
export UPSTREAM_API_KEY=...    # the provider key; it stays with the relay
export ALLOWED_MODEL=deepseek-v4.1-flash RUN_TOKEN=<random string> PORT=8787
python3 proxy.py

# 2. Judge and agent settings, for both sides
export OPENAI_API_KEY=...                           # the judge's key
export OPENAI_BASE_URL=...                          # used here: https://app.ppapi.ai/v1 (the Harbor team's API proxy)
export LTB_JUDGE_MODEL=gemini-3.1-pro-preview       # on OpenRouter: google/gemini-3.1-pro-preview
export LTB_AGENT_API_KEY=<the run token>

# 3. Harbor side, run i (from the repository root)
(cd src/last-translation && uv run last-translation --split parity --output-dir ../../datasets/last-translation-parity)
uv run --project src/last-translation --extra parity harbor run -y \
  -c src/last-translation/run_last-translation_codex.yaml \
  --base-url http://<relay host>:8787/v1 --api-key-name LTB_AGENT_API_KEY --job-name codex-relay-run1

# 4. Original side, run i (from the fork's root; start again with the same --run-name to resume)
uv run python -m agents.codex_agent --model deepseek-v4.1-flash --reasoning-effort high \
  --agent-base-url http://<relay host>:8787/v1 --agent-api-key-name LTB_AGENT_API_KEY \
  --judge-model gemini-3.1-pro-preview --data <v1.json> --case-ids-file <adapter>/parity/parity_ids.txt \
  -e docker --num-workers 2 --setup-timeout-sec 1800 --output-dir jobs --run-name codex-relay-run1

# 5. Compare (from src/last-translation)
uv run --extra parity python parity/collect_parity.py --ids parity/parity_ids.txt \
  --original <fork>/jobs/codex-relay-run1 --original <fork>/jobs/codex-relay-run2 --original <fork>/jobs/codex-relay-run3 \
  --harbor ../../jobs/codex-relay-run1 --harbor ../../jobs/codex-relay-run2 --harbor ../../jobs/codex-relay-run3 \
  --json metrics.json
```

These steps judge each answer as the run goes. Judging stored answers again, as
done here on 2026-12-27, leaves the agent's part as it is:

```bash
# Harbor side (from the repository root); then give collect_parity.py the new job folder.
# For our own runs, <parity tasks> are the 70 tasks this adapter generated at commit cc01c19.
harbor jobs regrade jobs/codex-relay-run1 -p <parity tasks> --job-name codex-relay-run1-pro
```

On the original side, `rejudging/rejudge_original.py` (stored with the run
folders) calls the fork's judge code on each stored `translation.txt`. Start it
again to resume: cases the new judge has scored are skipped.

The published numbers come from the stored run folders (link below; each
`-pro` folder next to the folder it was judged again from):

```bash
# from src/last-translation; <runs> = adapters/last-translation/codex-parity of the download
uv run --extra parity python parity/collect_parity.py --ids parity/parity_ids.txt \
  --original <runs>/original_parity/codex-relay-run1-pro --original <runs>/original_parity/codex-relay-run2-pro \
  --original <runs>/original_parity/codex-relay-run3-pro \
  --harbor <runs>/harbor_parity/codex-relay-run1-pro --harbor <runs>/harbor_parity/codex-relay-run2-pro \
  --harbor <runs>/harbor_parity/codex-relay-run3-pro
```

`collect_parity.py` reads a regrade job together with its source job and checks
that both hold the same answer and rules; per item it takes the new verdicts of
the source job's first counted attempt. An original-side `-pro` folder is read
as a plain run folder: its answers, attempts and rules are those of the first
judging (all 210 cases compared), with new verdicts. The collector re-checks
every judge verdict with upstream's parser,
checks that all runs share one Codex version, model, judge, judge endpoint,
upstream commit (this adapter's) and, on the original side, data revision, that
every score file is for its own item, that the judge API named one model and rejected no request
(a rejected request can be accepted with `--accept-judge-rejections`; the
counts then go into the metrics block), and claims parity only when every run scored every item and the run ranges
overlap. Run folders: https://huggingface.co/datasets/gigiiii2025/last-translation-parity-experiments/tree/a49b6c50ce2f82c3c0608420918295cf4a9f1dc5/adapters/last-translation/codex-parity.

Adapter PR: https://github.com/harbor-index/adapters/pull/71. Dataset PR: https://github.com/harbor-framework/harbor-datasets/pull/387. Parity PR: https://huggingface.co/datasets/harborframework/parity-experiments/discussions/387 (empty for now: that repository is over its file limit, so the run folders are at the link above).

## Notes & Caveats

- **Oracle: 906 of 907.** Job `ltb-oracle-911-pro` (2026-12-27, `harbor run`,
  Docker, all 911 tasks, 0 errors), read without the four excluded items. The
  one failure is item 673. The judge is an LLM and can read a borderline rule
  either way, so another run can fail a different reference or two. This is
  below the guide's 100%: item 673 is kept because its reference passes 4 of 5
  repeats ([Excluded items](#excluded-items)). With upstream's leaderboard
  judge, `gemini-3.8-flash`, 890 of the 911 references passed (2026-12-13 UTC,
  job `ltb-oracle-911` and its retry). A missing or empty answer fails every
  rule without a judge call: the 62 such attempts of the parity runs all score 0.
- **The agent can read its key.** An installed agent's shell commands can read
  the key and endpoint it runs with
  ([harbor-framework/harbor#4838](https://github.com/harbor-framework/harbor/issues/4838)).
  The parity runs give the agent a single-model relay and a run token (see
  Parity); the agent still sends its own requests to that relay, which answers
  with the same model.
- **Agent setup.** Upstream makes one model call per item. The parity uses
  Codex on both sides, so the parity numbers compare the two harnesses with one
  agent; upstream's leaderboard numbers come from single calls.
- **Outages.** Upstream scores a call that keeps failing as a fail. Here both
  sides run such an item again, so API outages do not lower the score. One
  item of run 3 is an exception (item 3320, see Interruptions).
- **Lost sandbox after the answer (Harbor).** Harbor copies `/app/output` out
  of the agent's container on a best-effort basis. If that copy fails (the
  container is gone, for example), the verifier finds no answer and scores 0
  with no error, while the fork's runner leaves such an attempt unscored.
  `collect_parity.py` leaves those Harbor trials unscored too (it checks the
  artifact manifest); all 210 manifests of the parity runs report the folder
  as collected. The manifest cannot tell a failed copy from a folder the agent
  deleted: such a Harbor trial stays unscored and the item runs again, where
  the fork's runner scores a missing folder as a fail. The verifier cannot
  tell the two apart either, so the fix belongs in Harbor; stopping the
  grading after a failed transfer is proposed in
  [harbor-framework/harbor#3531](https://github.com/harbor-framework/harbor/issues/3531).
- **Trailing newlines.** The verifier drops trailing newlines from the answer
  file (file-writing agents usually end files with one); the fork's runner
  applies the same rule.
- **No reply cache.** Upstream's scorer asks its server to cache judge replies;
  every call here is fresh, so repeated runs are independent samples.
- **Public answers.** References are public on Hugging Face, so the agent phase
  has no network. Harbor still allows the model endpoint of an installed agent.
- **Not adapted.** The 4 excluded items, and the 2,545 `LTBv1` items outside the
  eval subset or with images, audio or video.

### Excluded items

Four items are not adapted, because the judge fails their human reference in
most of five repeats, so a fail on them says little about the translation.
Upstream's released Gemini 3.1 Pro verdicts pass three of these references and
fail the same rule of 378.

All 911 references went through two full runs with `gemini-3.1-pro-preview`:
offline with this adapter's `judge.py` (2026-12-20 and 12-24, through Google
Colab's model proxy, `google.colab.ai`, base URL
`https://mp.kaggle.net/models/openapi`) and with `harbor run` (2026-12-27,
`https://app.ppapi.ai/v1`). Each reference that failed in either run was judged
five more times at the second endpoint. An item is left out when its reference
fails most of the five. The rule was set on 2026-12-27, after the two full
runs and after the second judging of the parity answers, because the set of
failing references changed between the full runs: only 4220 failed in both.
The 12-25 proposal had been to leave out every reference that fails the
oracle. Of the four, only 378 is in the parity list, and its attempts fail on
both sides in every run, so the rule changes no run's number of passes. Over
all seven verdicts the left-out items pass 1 to 3 times and the kept ones 5.

| Item | Rule the judge failed (abridged) | Offline | `harbor run` | Passes in 5 repeats | Passes of all 7 | |
|---|---|---|---|---|---|---|
| 3999 | blavák refers to a person from Bratislava | fail | pass | 0 | 1 | left out |
| 378 | identify jhamela as chaos/problem, machana is to cause | pass | fail | 1 | 2 | left out |
| 4220 | "a lega tei de curmei" should be translated as "make up excuses to get out of doing something" | fail | fail | 1 | 1 | left out |
| 4465 | "Prokaryotic" is translated as "Prokariotske", "eukaryotic" as "eukariotske" | fail | pass | 2 | 3 | left out |
| 673 | conveys a bride receiving expensive traditional gifts, a lavish dowry or a substantial courtship offering | pass | fail | 4 | 5 | kept |
| 2023 | the third occurrence is an abstract noun naming a flaw | fail | pass | 4 | 5 | kept |

| | Before exclusion | After exclusion |
|---|---|---|
| Oracle, 2026-12-27 | 908 of 911 | 906 of 907 |
| Parity, original | 12.86 ± 1.43 (70 items) | 13.04 ± 1.45 (69 items) |
| Parity, Harbor | 12.38 ± 2.08 (70 items) | 12.56 ± 2.11 (69 items) |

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
