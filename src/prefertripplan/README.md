# PreferTripPlan → Harbor Adapter

## Overview

This adapter converts the `test` split of [PreferTripPlan](https://github.com/UKPLab/arxiv2026-prefertripplan), a benchmark for travel planning with user preferences, into Harbor tasks.

- **Tasks:** 217 of the 225 rows. The other 8 are left out because no plan made of real database entries passes the original evaluator (see [Notes & Caveats](#notes--caveats)). Scores on 217 tasks are therefore not directly comparable with the paper's scores on 225.
- **Agent's job:** query a travel database with the `tripdb` command and write a day-by-day plan to `/app/travel_plan.txt`.
- **Reward:** 1 or 0, the benchmark's own "Final Pass Rate (incl. Preferences)". Every commonsense constraint, hard constraint and preference must pass.
- **Difficulty:** the best results in the paper on this split are 20.9% with direct planning and 31.1% with the agentic planner.

## What is PreferTripPlan?

PreferTripPlan extends TravelPlanner. Each request comes with a user profile and typed preferences, such as numeric, temporal, conditional or lexicographic ones, on top of the budget and other hard constraints. Trips last 3, 5 or 7 days and visit one, two or three cities. The split has 75 easy, 75 medium and 75 hard rows.

- Paper: <https://arxiv.org/abs/2612.22794>
- Code: <https://github.com/UKPLab/arxiv2026-prefertripplan> (Apache-2.0)
- Data: <https://huggingface.co/datasets/UKPLab/PreferTripPlan>

## Adapter Features

- **Pinned sources.** The dataset revision (`3f928cdf`), the code commit (`2cc9995`), the base image and the sha256 of every downloaded file are fixed.
- **Original evaluator.** Plans are graded by the unmodified upstream code. Two imports it never uses (`gradio`, `datasets`) are stubbed, and the flight table is reduced to the flight numbers in the plan.
- **Original tools.** `tripdb` offers the tools of the upstream agentic planner, with the same arguments and output text. Flights are read from an indexed copy of the table, because loading the CSV file for each call is slow.
- **Separate verifier.** Grading runs in a fresh container, and only the plan file crosses over. If the verifier itself fails, for example on a write error, it exits with an error and writes no reward, so only a plan can score 0.
- **Reference solutions.** Upstream publishes none. A seeded search over the database (`oracle/solve.py`) produced one for each of the 217 tasks.
- **Oracle check.** A run of the `oracle` agent on all 217 tasks gave reward 1 on every task, with no exceptions (2027-01-01, Harbor 0.31.0).
- **One image for all tasks**, about 1 GB. The database is downloaded during the build.
- **Parity agent.** `parity/ptp_agent.py` runs the upstream planner as a Harbor agent. It is used only for the parity runs.

## Generated Task Structure

```
prefertripplan-001/
├── task.toml
├── instruction.md             # upstream prompt, tripdb usage, profile and query
├── environment/
│   ├── Dockerfile
│   ├── build_db.py            # downloads and checks the database
│   ├── tripdb.py              # command-line access to the upstream tools
│   ├── _paths.py
│   ├── db_tools.py            # upstream, unmodified
│   └── schemas.py             # upstream, unmodified
├── solution/
│   ├── solve.sh
│   └── travel_plan.txt
└── tests/
    ├── test.sh
    ├── grade.py
    ├── row.json               # the row with its hidden preference fields
    └── upstream/              # original evaluator
```

The number in the task name is the row in the split. `task.toml` also keeps `source_id`, the row in the larger `test_large` split.

## Run Evaluation / Harness

From `src/prefertripplan`, after creating the tasks:

```bash
# Reference solutions, with the config in this folder
harbor run -c run_prefertripplan.yaml

# An agent on all tasks
harbor run -p datasets/prefertripplan -a <agent> -m <model>

# A single task
harbor run -p datasets/prefertripplan/prefertripplan-018 -a <agent> -m <model>
```

The dataset is not in the Harbor registry yet.

## Usage: Create Task Directories

```bash
cd src/prefertripplan
uv run prefertripplan --output-dir datasets/prefertripplan
```

| Option | Effect |
|---|---|
| `--output-dir PATH` | where the tasks are written |
| `--limit N` | only the first N tasks |
| `--task-ids 12 prefertripplan-034` | only these tasks |
| `--overwrite` | replace existing task folders |
| `--split parity` | only the 18 tasks of the parity subset |
| `--include-infeasible` | also write the 8 excluded rows |

Tests:

```bash
uv run python -m unittest discover -s tests
```

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|---|---|---|---|---|---|---|
| prefertripplan-agentic@2cc9995 | DeepSeek-V4.1-Flash | Final Pass Rate (incl. Preferences) | 3 | 18 tasks (8.3% of 217) | 50.00 ± 6.42 | 44.44 ± 3.21 |
| prefertripplan-agentic@2cc9995 | DeepSeek-V4.1-Flash | Final Pass Rate | 3 | 18 tasks (8.3% of 217) | 50.00 ± 6.42 | 44.44 ± 3.21 |
| prefertripplan-agentic@2cc9995 | DeepSeek-V4.1-Flash | Commonsense Constraint Macro Pass Rate | 3 | 18 tasks (8.3% of 217) | 50.00 ± 6.42 | 48.15 ± 4.90 |
| prefertripplan-agentic@2cc9995 | DeepSeek-V4.1-Flash | Delivery Rate | 3 | 18 tasks (8.3% of 217) | 100.00 ± 0.00 | 100.00 ± 0.00 |
| prefertripplan-agentic@2cc9995 | DeepSeek-V4.1-Flash | Commonsense Constraint Micro Pass Rate | 3 | 18 tasks (8.3% of 217) | 90.74 ± 0.46 | 90.97 ± 1.75 |
| prefertripplan-agentic@2cc9995 | DeepSeek-V4.1-Flash | Hard Constraint Micro Pass Rate | 3 | 18 tasks (8.3% of 217) | 67.46 ± 1.59 | 61.90 ± 4.12 |
| prefertripplan-agentic@2cc9995 | DeepSeek-V4.1-Flash | Preference Constraint Micro Pass Rate | 3 | 18 tasks (8.3% of 217) | 93.33 ± 3.33 | 93.33 ± 1.92 |
| codex@0.180.0 | gpt-6.1-sol | Final Pass Rate (incl. Preferences) | 6 | 18 tasks (8.3% of 217) | 6.48 ± 0.93 | 5.56 ± 0.00 |
| codex@0.180.0 | gpt-6.1-sol | Final Pass Rate | 6 | 18 tasks (8.3% of 217) | 6.48 ± 0.93 | 5.56 ± 0.00 |
| codex@0.180.0 | gpt-6.1-sol | Commonsense Constraint Macro Pass Rate | 6 | 18 tasks (8.3% of 217) | 6.48 ± 0.93 | 5.56 ± 0.00 |
| codex@0.180.0 | gpt-6.1-sol | Delivery Rate | 6 | 18 tasks (8.3% of 217) | 100.00 ± 0.00 | 100.00 ± 0.00 |
| codex@0.180.0 | gpt-6.1-sol | Commonsense Constraint Micro Pass Rate | 6 | 18 tasks (8.3% of 217) | 74.65 ± 0.82 | 74.54 ± 0.39 |
| codex@0.180.0 | gpt-6.1-sol | Hard Constraint Micro Pass Rate | 6 | 18 tasks (8.3% of 217) | 68.25 ± 3.82 | 59.13 ± 2.49 |
| codex@0.180.0 | gpt-6.1-sol | Preference Constraint Micro Pass Rate | 6 | 18 tasks (8.3% of 217) | 96.11 ± 0.56 | 96.11 ± 0.56 |

Scores are percentages, mean ± sample SEM. For both agents the run ranges of the two sides overlap on every metric. The micro rates count single checks; the others count whole plans.

**These results are preliminary.** The maintainers have not yet confirmed the models, the endpoints and the settings.

**Subset.** 18 of the 217 tasks (8.3%), 6 per difficulty level, drawn with seed 20261228 before any model run. `--split parity` generates them.

### Upstream planner (`prefertripplan-agentic`)

The unmodified upstream planner ran on both sides with DeepSeek-V4.1-Flash on Virginia Tech's ARC endpoint, which gives no dated model version. Settings: temperature 0.2, 16,384 output tokens per call, 300 s per request, 2,700 s per task, 6 tasks at a time, Harbor 0.31.0. The endpoint allows that many output tokens only in streaming mode, so both sides went through the same local gateway, which is not part of this adapter.

To repeat the runs with an endpoint that allows 16,384 output tokens without streaming:

```bash
export PTP_WORK=/path/to/work PTP_MODEL=<model> PTP_BASE_URL=<url> PTP_API_KEY=<key>
export PTP_MAX_TOKENS=16384 PTP_REQUEST_TIMEOUT=300 PTP_WORKERS=6 PTP_AGENT_TIMEOUT_MULTIPLIER=2.33
python parity/prepare.py "$PTP_WORK"
uv run prefertripplan --split parity --output-dir "$PTP_WORK/tasks"
for run in 1 2 3; do
  parity/run_parity.sh original "$run"
  parity/run_parity.sh harbor "$run"
done
python parity/compare.py "$PTP_WORK" --output parity_experiment.json
```

### Codex

Codex 0.180.0 ran with gpt-6.1-sol, default reasoning effort, web search off and 4 tasks at a time. The model was called through an OpenAI-compatible API, not OpenAI's own endpoint.

The original benchmark has no Codex support, so `parity/codex_original.py` provides that side without Harbor. Codex gets the same prompt and the same `tripdb` commands. The commands are answered by the upstream checkout with its full CSV database, and the plans are scored with upstream's own scripts.

After the preparation above, with `OPENAI_API_KEY` set:

```bash
for run in 1 2 3 4 5 6; do
  PTP_MODEL=gpt-6.1-sol python parity/codex_original.py "$PTP_WORK" "$run"
  harbor run -p "$PTP_WORK/tasks" -a codex -m openai/gpt-6.1-sol \
    --ak version=0.180.0 --ak web_search=disabled -n 4 --job-name "codex-$run" -y
done
```

For another endpoint, pass the same Codex `config.toml` to both sides: `PTP_CODEX_CONFIG=FILE` for the script and `--ak config=FILE` for Harbor.

### Links

- Original repository: <https://github.com/UKPLab/arxiv2026-prefertripplan>, commit `2cc9995`
- Adapter PR: <https://github.com/harbor-index/adapters/pull/170>
- Dataset PR and parity results on Hugging Face: not created yet

## Notes & Caveats

**Excluded rows.** 8 rows have no valid plan. `oracle/infeasible.py` reproduces the evidence, and the reasons are in `infeasible.json`.

| Rows | Reason |
|---|---|
| 2, 111, 175 | The evaluator places attractions before restaurants within a day. The preference needs a cheap restaurant first, while another rule requires an attraction. |
| 79 | Every lunch must cost exactly 35, and no restaurant in either city does. |
| 119 | The last night in Louisville must cost 160 to 240 per person, and no accommodation does. |
| 157, 165 | The cheapest trip that qualifies costs more than the budget (2,196 against 1,310, and 3,098 against 2,400). |
| 188 | Two days need a lunch at exactly 30 and an attraction in the same city. Only Charlotte has both, and only once. |

On rows 2, 111 and 175 the evaluator can still be satisfied with `Attraction: .`, which names nothing.

**Differences from the original benchmark.**

- The prompt is upstream's, plus a description of `tripdb` and of where to write the plan. One sentence of the upstream system prompt, about working in phases, is left out because it describes upstream's own loop.
- Agents query the database themselves. They do not get the reference information that upstream's direct-planning mode puts in the prompt.
- Flights come from an indexed copy of the table, and the verifier loads only the flights named in the plan. Results are the same as with the full table.

**Limits of the parity results.**

- Codex passed task 21 in every run on both sides, and task 215 once on the original side. So few passes say little about small differences. Every failed plan repeats a restaurant.
- In the first three runs per side, the micro pass rate for hard constraints did not overlap (original 71 to 74, Harbor 48 to 62). All Harbor runs had been done hours before the original runs, although the prompts, tools and settings were the same (Codex also sees the current date). Three more runs per side, alternating and with the test fixed in advance, did not confirm a difference (exact permutation test within tasks, p = 0.81). Over all six runs p = 0.086. The table includes all six.
- In the first Harbor run of Codex, three trials failed while Codex was being installed, before any model call, and were run again.
- Upstream's own summary leaves some hard constraints out of the denominator when no plan of the same level and length was checked that far. `parity/compare.py` always counts all 42 in this subset.
- With the upstream planner, task 110 passed 3/3 on the original side and 0/3 on Harbor. More runs of this task, which are not part of the scores, gave 7/10 against 2/10, and then 8/20 against 4/20 in a batch whose test was fixed in advance (Fisher's exact test, p = 0.301; both batches pooled, p = 0.029). Recorded episodes played back through both sides produced identical model requests. No adapter cause was found, but a difference on this task is not excluded.

**Rules the prompt does not state.** The upstream prompt asks for plans that follow common sense, but does not spell out every rule. Plans fail when they repeat a restaurant, combine flights with self-driving, or visit the wrong number of cities. The prompt was left as it is.

**Behaviour of the original evaluator, kept unchanged:**

- The parser is strict. `### Day 1:`, `**Day 1:**`, `- ` before a field, or a period after a meal make a plan fail. `Flight number:` instead of `Flight Number:` crashes the evaluator. The adapter scores such a plan 0.
- Combined house rules such as `No smoking & No visitors` are not split when preferences are checked. A hotel that bans something the traveller wants can therefore pass. This affects tasks 76, 94, 134, 140, 154, 159, 179, 194 and 208.
- The last attraction of a day is checked only if the line ends with `;`. With `Attraction: .` on every day, 115 of the 217 reference plans still pass. With an invented last attraction on every day, 135 do.
- On 3-day trips it does not check that the visited city is the requested one.
- Extra days after the end of the trip are ignored.
- For a few entries, mostly repeated names, `tripdb` and the evaluator use different prices: 49 of 7,007 restaurants and fewer than 10 of 3,284 hotels in the destination cities.

**Reference plans.** In tasks 10, 29, 91, 103, 118, 129, 156 and 210, the reference plan meets one preference trivially, which the evaluator counts as a pass. The plan for task 74 books a hotel in the home city on the return day, the only way to pass that preference.

**Public answers.** The dataset, including its hidden preference fields, is public on Hugging Face. Agents have internet access for their model API, so an agent could look a row up.

**Not adapted:** the `test_large` split.

## Installation / Prerequisites

- Docker
- [uv](https://docs.astral.sh/uv/) and Python 3.11 or newer
- Harbor. The results here use 0.31.0: `uv tool install harbor==0.31.0`
- An API key for the model, for any agent other than `oracle`

The parity scripts need a few more packages, listed at the top of `parity/run_parity.sh`.

## Troubleshooting

- **huggingface.co cannot be reached:** set `HF_ENDPOINT` to a mirror when creating the tasks, and pass the build argument of the same name when building the image. Checksums are verified either way.
- **The image build stops at the database download:** Hugging Face may be limiting requests. The build already makes five attempts with growing pauses; try again later.
- **Downloads are cached** in `~/.cache/harbor-prefertripplan`. Set `PREFERTRIPPLAN_CACHE` to use another folder.

## Citation

```bibtex
@misc{rizvi2026prefertripplanbenchmarkingpreferenceawareplanning,
      title={PreferTripPlan: Benchmarking Preference-Aware Planning with LLMs},
      author={Md Imbesat Hassan Rizvi and Subhabrata Dutta and Xiaodan Zhu and Iryna Gurevych},
      year={2026},
      eprint={2612.22794},
      archivePrefix={arXiv},
      primaryClass={cs.AI},
      url={https://arxiv.org/abs/2612.22794},
}
```

## Authors & Contributions

This adapter is developed and maintained by [Jierui Li](mailto:jerryli@vt.edu). PreferTripPlan was created by Md Imbesat Hassan Rizvi, Subhabrata Dutta, Xiaodan Zhu and Iryna Gurevych.

Please report problems and suggest changes through issues and pull requests in this repository.

## Acknowledgement

The parity runs with DeepSeek-V4.1-Flash used the API of Virginia Tech's Advanced Research Computing.
