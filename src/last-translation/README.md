# Last Translation Benchmark → Harbor Adapter

## Overview

| | |
|---|---|
| Source | [zouharvi/last-translation-benchmark](https://github.com/zouharvi/last-translation-benchmark) at `dff5868`, data [zouhar/last-translation-benchmark](https://huggingface.co/datasets/zouhar/last-translation-benchmark) `data/v1.json` at revision `a483825` |
| Tasks | **911**: every item of `LTBv1-eval`, the text-only evaluation subset |
| Task | Translate one hard input; write the translation to `/app/output/translation.txt` |
| Metric | **Pass rate (%)**: an item passes when an LLM judge passes every one of its hand-written verification rules |
| Judge | OpenAI-compatible chat model set by `LTB_JUDGE_MODEL` (default `gpt-6-luna`); upstream's leaderboard uses `google/gemini-3.8-flash` |
| License | Code MIT, data CC BY 4.0 |
| Status | WIP: adapter, oracle and parity tooling done; parity runs pending |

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
  (`environment_mode = "separate"`); the agent's container has no network and
  never sees the rules, the reference or any key.
- **Upstream's reply rules.** A degenerate reply becomes `"teapot"`, one with
  "our " 1,000 or more times becomes `teapot`, and a request the endpoint
  rejects as bad or unprocessable (HTTP 400/422) gets the reply `teapot`, as
  upstream's client does with its server's 418 for such requests.
- **Outages are rerun.** Timeouts, 408/409/429 and 5xx are retried; if the
  model or the judge stays unreachable, the trial has no valid reward and is
  run again (the original-side runner does the same).
- **Splits.** `full` (911), `parity` (150, stratified by language pair, every
  pair at least once), `sanity` (6). Fixed seed; id lists in `parity/`.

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
export OPENAI_API_KEY=...          # key for the judge endpoint
export OPENAI_BASE_URL=...         # OpenAI-compatible endpoint (default https://api.openai.com/v1)
export LTB_JUDGE_MODEL=gpt-6-luna  # judge model (default gpt-6-luna)

# Oracle on all 911 tasks
harbor run -c src/last-translation/run_last-translation.yaml

# Any agent on one task
harbor run -p datasets/last-translation/ltbv1-149 -a codex -m openai/<model>
```

## Usage: Create Task Directories

```bash
cd src/last-translation
uv run last-translation --output-dir ../../datasets/last-translation                       # all 911
uv run last-translation --split parity --output-dir ../../datasets/last-translation-parity  # 150
uv run last-translation --split sanity --output-dir ../../datasets/last-translation-sanity  # 6
```

The data file is downloaded once at the pinned revision and checked against its
sha256; `--data-path` uses a local copy instead.

## Comparison with Original Benchmark (Parity)

**Pending.** Plan:

| | Original side | Harbor side |
|---|---|---|
| Runner | `parity/run_original.py`: upstream's prompts, request and scoring | `ltb-direct@1.0.0` (`parity_agent.py`), Harbor port of upstream's call |
| Request | `chat.completions`, one user message, `seed=0` | same request |
| Model / judge | `gpt-6-luna` / `gpt-6-luna` | same |
| Items | parity split, 150 (`parity/parity_ids.txt`) | same |
| Runs | 5 | 5 |

Upstream's own scripts send every call through the authors' server
(`LTB_API_URL` plus login cookies). `run_original.py` is the thin fork: the same
prompt functions and the same request, sent to the same OpenAI-compatible
endpoint as the Harbor side.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|---|---|---|---|---|---|---|
| ltb-direct@1.0.0 | openai/gpt-6-luna | Pass rate (%) | 5 | 150 of 911 (16.5%) | TBD | TBD |

Each run on each side makes 424 calls: 150 translations and 274 judge calls.

Reproduce: from the repository root, with the endpoint and keys in the environment
(see the header of `parity/run_parity.sh`):

```bash
# Sanity check first (6 items), then runs 1 to 5; each command runs both sides at the same time
src/last-translation/parity/run_parity.sh 1 sanity
src/last-translation/parity/run_parity.sh 1          # ... up to 5
# Items without a valid score (API outage): attempt them again, the rest of the run stays
RERUN=1 src/last-translation/parity/run_parity.sh 1

# After all runs (give a run's retry jobs after its own job, joined by commas)
python3 src/last-translation/parity/collect_parity.py --ids src/last-translation/parity/parity_ids.txt \
  --original parity-experiments/parity-original/run_{1,2,3,4,5} \
  --harbor jobs/parity-run1 jobs/parity-run2 jobs/parity-run3 jobs/parity-run4 jobs/parity-run5 \
  --json parity-experiments/summary.json --export-dir parity-experiments/results_collection
```

`collect_parity.py` re-checks every judge verdict against upstream's parser,
checks that both sides used one model, judge, endpoint and upstream commit, and
claims parity only when the data are complete and the run ranges overlap.

## Notes & Caveats

- **Judge.** Upstream's leaderboard judge is `google/gemini-3.8-flash`. Parity
  uses `gpt-6-luna` on both sides, so the parity numbers compare the two
  harnesses with one judge; they are not upstream's leaderboard numbers.
- **Outages.** Upstream scores a call that keeps failing as a fail (an empty
  translation, or a failed rule). Here both sides run such an item again, so
  API outages do not lower the score.
- **Trailing newlines.** The verifier drops trailing newlines from the answer
  file (file-writing agents usually end files with one); `run_original.py`
  applies the same rule before judging.
- **No reply cache.** Upstream's scorer asks its server to cache judge replies;
  every call here is fresh, so repeated runs are independent samples.
- **Public answers.** References are public on Hugging Face, so the agent phase
  has no network. Harbor still allows the model endpoint of an installed agent.
- **Not adapted.** The 2,545 other `LTBv1` items: those with images, audio or
  video, and those outside the eval subset.
- **Oracle.** The human references are scored by the same LLM judge, so the
  oracle can miss a rule the judge reads differently. Upstream's own stored
  checks pass 910 of 911 references; the exception is item 378 (Hindi →
  English), whose reference fails the first of its 4 rules. Oracle result with
  the parity judge: TBD.

## Installation / Prerequisites

- Python ≥ 3.13, [uv](https://docs.astral.sh/uv/), Docker (or a Daytona key).
- An OpenAI-compatible endpoint and key for the judge.
- Parity tooling: `uv sync --extra parity` (Harbor 0.27.0, openai 2.43.0).
- Tests: `LTB_DATA_PATH=<v1.json> uv run --extra parity --group dev pytest tests`.

## Troubleshooting

| Symptom | Cause |
|---|---|
| Trial is a verifier error, no reward | Judge unreachable or `OPENAI_API_KEY` missing in the verifier; see `verifier/test-stdout.txt` |
| `has sha256 ..., expected ...` | The data file is not `v1.json` at revision `a483825` |
| Reward 0 with no judge calls | The answer file is missing or empty |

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
