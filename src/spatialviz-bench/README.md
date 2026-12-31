# SpatialViz-Bench → Harbor Adapter

## Overview

This adapter turns every question of SpatialViz-Bench into one Harbor task: 1,180 tasks from the Hugging Face release
[`PLM-Team/Spatial-Visualization-Benchmark`](https://huggingface.co/datasets/PLM-Team/Spatial-Visualization-Benchmark)
at revision `c722d00b2f740eacb1b56f4cbcd3af47bbbe40b8`. The agent sees the question image at `/app/image.png` and the
original prompt, writes its reply to `/app/answer.txt`, and a separate verifier scores the reply with the original
`evaluation/evaluate.py` of [wangst0181/SpatialViz-Bench](https://github.com/wangst0181/SpatialViz-Bench) at commit
`c27f9111a2674f2ea03e2ca1f5833326cf1eec1a`. The reward is 1 for the correct option and 0 otherwise.

## What is SpatialViz-Bench?

SpatialViz-Bench ([paper](https://arxiv.org/abs/2507.07610), ICLR 2026) tests spatial visualization in multimodal
models. Its 1,180 four-option questions cover 4 abilities (mental rotation, mental folding, visual penetration,
mental animation) with 3 tasks each and 2 or 3 difficulty levels per task, 40 or 50 questions per level. Eleven
tasks are generated programmatically with Python and FreeCAD; the Mechanical System task (80 questions) was designed
by hand. Each question has one image; the options are usually sub-images labelled A–D inside it. The original
harness makes one API call per question and scores the extracted option letter by exact match. Code and data are MIT.
The paper's best score is Gemini-2.5-pro at 44.66%; random choice scores 25.08%.

## Adapter Features

- **Original prompt.** The instruction is the text the original `evaluate.py` sends with its command-line defaults
  (prompt `choice_reasoning_tagged`), built by its own `resolve_prompt_for_item`, followed by one sentence giving the
  image path and the reply file. The dataset's `Explanation` field, which names the correct option, is not shown.
- **Original scoring.** The verifier carries the original `evaluate.py` unmodified (sha256 checked by the tests). It
  builds the result record the way `run_model_for_item` does and scores it with the original `get_answer`, with the
  tail fallback off, which is the command-line default.
- **Separate verifier.** The verifier runs in its own offline container built from `tests/Dockerfile`; the answer key
  is only in that image. `/app/answer.txt` is the declared artifact that moves from the agent's container to it.
- **Parity agent.** `spatialviz_bench.parity_agent:OriginalEvaluateAgent` sends the original request: it downloads
  the task image and calls the pinned `get_response` with Harbor's endpoint, retrying as `run_model_for_item` does.
- **Original-side runner.** `python -m spatialviz_bench.original` writes the release in the layout `evaluate.py`
  reads and scores a results file with the original `get_answer`.

## Generated Task Structure

```
spatialviz-bench/
├── <task-id>/                     # e.g. arrowmoving-level0-0-3-3-2
│   ├── task.toml                  # separate offline verifier, agent phase without network, artifact /app/answer.txt
│   ├── instruction.md             # the original prompt text and the two file paths
│   ├── environment/
│   │   ├── Dockerfile             # python:3.12-slim (pinned digest), copies the image to /app/image.png
│   │   └── <task-id>/image.png
│   ├── solution/solve.sh          # writes the reference option in the original reply format
│   └── tests/
│       ├── Dockerfile             # the verifier image: python:3.12-slim, openai and tqdm (imported by evaluate.py)
│       ├── test.sh
│       ├── grade.py
│       ├── evaluate.py            # the original evaluation/evaluate.py, unmodified
│       ├── LICENSE-SpatialViz-Bench
│       ├── SOURCE
│       └── <task-id>/question.json   # this question's row of the release
```

Files that differ between tasks sit in a directory named after the task, and every other file is identical across
tasks; see [Notes & Caveats](#notes--caveats) for why.

## Run Evaluation / Harness

From the repository root, after generating the tasks into `datasets/spatialviz-bench`:

```bash
harbor run -p datasets/spatialviz-bench -a oracle
harbor run -p datasets/spatialviz-bench -a <agent_name> -m "<model_name>"
harbor trial start -p datasets/spatialviz-bench/arrowmoving-level0-0-3-3-2 -a <agent_name> -m "<model_name>"
```

The parity agent, from `src/spatialviz-bench` so its module is importable:

```bash
uv run --extra parity harbor run -p ../../datasets/spatialviz-bench \
  -a spatialviz_bench.parity_agent:OriginalEvaluateAgent \
  -m openrouter/openai/gpt-4o-2024-08-06 --base-url https://openrouter.ai/api/v1 --api-key-name OPENROUTER_API_KEY
```

The original sends the OpenRouter model name `openai/gpt-4o-2024-08-06`. With `-m openai/gpt-4o-2024-08-06` Harbor
reads `openai` as the provider and the request carries `gpt-4o-2024-08-06`; the `openrouter/` prefix keeps the full
name. Each trial's `agent/call.json` records the model name sent, the text and every attempt.

## Usage: Create Task Directories

```bash
cd src/spatialviz-bench
uv sync
uv run spatialviz-bench --output-dir ../../datasets/spatialviz-bench
```

The two release files are downloaded once into `~/.cache/harbor-spatialviz-bench/<revision>` (or
`$SPATIALVIZ_BENCH_CACHE`) and checked by sha256. `--task-ids`, `--limit` and `--overwrite` select or replace tasks.

## Comparison with Original Benchmark (Parity)

Not run yet. The plan sent to the Harbor team on 2026-12-24: `openai/gpt-4o-2024-08-06` through OpenRouter on all
1,180 questions, one call per question with the original request on both sides, three runs per side, after a paired
sanity run of 10 questions from 10 different tasks on both sides. The paper reports 31.10% for GPT-4o with reasoning.

The sanity run is done (2026-12-25, `evidence/logs/sanity-20261225-154509*.log`). The 10 questions are positions
0, 118, …, 1062 of the sorted task ids, one from each of 10 tasks; one run per side. Both sides finished all 10 calls
with no failed call and scored 6/10, and the extracted answers were the same on 6 of the 10 questions. The original
sends no temperature, so the provider's default applies and two runs can pick different options; ten questions show
that both sides run end to end, not that their scores match.

Original side, from `src/spatialviz-bench`, in a new results directory for every run:

```bash
uv run python3 -m spatialviz_bench.original prepare --benchmark-dir /tmp/spatialviz
uv run python3 <SpatialViz-Bench checkout at c27f9111>/evaluation/evaluate.py --model_list openai/gpt-4o-2024-08-06 \
  --benchmark_test_path /tmp/spatialviz --data_file SpatialViz_Bench_test.json --save_dir <new results dir> \
  --run_mode modify --openrouter_api_key "$OPENROUTER_API_KEY"
uv run python3 -m spatialviz_bench.original score --results <results dir>/results_gpt-4o-2024-08-06.jsonl
```

`evaluate.py` prints its parsed arguments, including the API key, on its first line; remove that line from any log
before sharing it.

Harbor side, from `src/spatialviz-bench`:

```bash
uv run --extra parity harbor run -p ../../datasets/spatialviz-bench \
  -a spatialviz_bench.parity_agent:OriginalEvaluateAgent \
  -m openrouter/openai/gpt-4o-2024-08-06 --base-url https://openrouter.ai/api/v1 --api-key-name OPENROUTER_API_KEY
```

If a Harbor-side trial ends with a verifier timeout or another verifier infrastructure error, it would be missing
only from the Harbor side. Only those trials are rescored from their saved replies, without new model calls, one at a
time with `uv run --extra parity harbor trial regrade <trial dir> -p ../../datasets/spatialviz-bench/<task-id>`;
every other trial keeps its reward from the original job. `harbor job regrade` is not used: it fails on trials that
have no answer file, which leaves them out of the mean instead of scoring 0 (reproduced in review on Harbor 0.32.0,
PR #153). The regraded trials are reported with the run.

## Notes & Caveats

### Oracle

`solution/solve.sh` writes the reference option in the reply format the original prompt asks for
(`<think>…</think><answer>X</answer>`). The tests check that this reply scores 1 and each of the other three options
scores 0 on all 1,180 questions.

On a dataset generated again after the review changes (`evidence/logs/generate-20261225-174127.log`), the oracle
scored 1 on all 1,180 tasks and the `nop` agent scored 0 on all 1,180, every report `missing_answer`
(`evidence/logs/oracle-report-status-20261226-050446.log`, `evidence/logs/nop-report-status-20261226-050446.log`,
counted by `evidence/scripts/report_status.py`). Both counts include one rerun of failed trials. In the oracle job
16 trials, all `3viewprojection-level1-cad3view`, ended with "Verifier execution timed out after 120.0 seconds";
their verifier phases (which also include starting the verifier container) all began between 02:47:30 and 02:48:27
UTC and ended between 02:57:24 and 02:57:29 UTC. The next 16 tasks of that kind passed, and the 16 timed-out tasks
scored 1 when run again alone
(`evidence/logs/oracle-cad3view-l1-times-20261226-051000.log` from `evidence/scripts/trial_times.py`,
`evidence/logs/oracle-20261226-021239.log`, `evidence/logs/oracle-rerun-20261226-044526.log`, with notes
`evidence/logs/oracle-rerun-note-*.log`; the cause was not found in the Docker daemon log). In the `nop` job, which
ran while `scripts/check_built_images.py` was still building and removing images, one task's image build failed with
a Docker snapshot error, and the task scored 0 when run again (`evidence/logs/nop-failed-build-times-20261226-051000.log`,
`evidence/logs/nop-20261225-174151.log`, `evidence/logs/nop-rerun-*.log`). Before the review changes the oracle
scored 1 and `nop` 0 on all 1,180 with no exceptions (`evidence/logs/oracle-20261224-112257.log`,
`evidence/logs/nop-20261224-150543.log`, `evidence/logs/nop-report-status-20261225-160511.log`). On a copy of two
tasks with the gold of `2drotation-level1-24-3-3` changed from C to A, the oracle scored 1 on the untouched task and 0
on the changed one (`evidence/logs/negative-verifier-20261224-112803.log`).

### Failed and empty calls

- The original makes up to three attempts per question, one second apart, and after the last failure writes the
  record as `"Failed!!!"`, which `get_answer` leaves out of the score. The parity agent makes the same attempts and
  then ends the trial with `UnknownApiError`, which Harbor counts as having no valid reward, so the trial is left out
  as well. Both sides report how many calls were left out.
- If `get_response` returns an empty non-string reply (for example `None`), the original does not retry; it stores
  the record and its `get_answer` then stops with an `AttributeError`, so that run has no score at all. The parity
  agent ends the trial with `UnknownApiError` and records `no_reply` in `agent/call.json`. A run with any such reply,
  on either side, is not used and is run again. An empty string reply is graded as usual (it scores 0) on both sides.
- If copying the image out of the task container or the reply into it fails, the parity agent also ends the trial
  without a valid reward; a failed transfer is not a model answer.
- A reply of exactly `Failed!!!` is the original's failure marker, which `get_answer` leaves out of the score. On
  Harbor a failed call ends the trial without a reply, so the string can only be the reply itself; the verifier
  scores it 0 (status `failed_call_marker`) so that an agent cannot drop its own trial from the score. This differs
  from the original only if a model's whole reply is exactly `Failed!!!`, which the original would leave out; the
  original-side `score` command counts such records with the failed calls. On a copy of one task whose `solve.sh`
  writes exactly `Failed!!!`, the verifier scored 0 with status `failed_call_marker`
  (`evidence/logs/negative-failed-marker-20261225-174602.log`; the earlier `...-174336.log` left `solve.sh`
  unchanged and scored 1, as the note in the later log says).
- If the grader itself fails (for example `get_answer` raises, or `tests/` does not hold exactly one
  `question.json`), it writes no reward: the reward file is written last, and `test.sh` has already removed any
  earlier one. Harbor then records the trial as having no valid reward instead of a 0, so a grader bug shows up as
  an error rather than as a wrong answer.
- A reply that takes more than 30 s of CPU time to grade scores 0 (status `reply_too_slow`). An unclosed `<answer>` followed by
  a few thousand newlines makes the original's first answer pattern backtrack for roughly the cube of the length:
  without the limit, 8.7 s of CPU for 2,000 newlines and 585 s for 8,000
  (`evidence/logs/reply-timing-20261229-053101.log` from `evidence/scripts/reply_timing.py`), past the 120 s verifier
  timeout, which Harbor would leave out of the score. Grading runs in a child process whose CPU limit the kernel
  enforces, since some of the regex engine's inner loops never check for Python signals. In the verifier image with
  one CPU, a correct reply scored 1, and both 8,000 newlines and a 24 MiB reply scored 0 after about 30 s
  (`evidence/logs/reply-limit-linux-20261229-060731.log`).
- Running `evaluate.py --run_mode modify` a second time in the same results directory does not only retry failed
  calls: it asks again for every record without a valid A–D answer. The Harbor side asks once per task, so each
  original-side run is a single invocation in a new directory.

### Differences from the original

- **Tail fallback.** `get_answer`'s Python default is `tail_fallback=True`, while the command line keeps it off
  (`--enable_tail_fallback`, "Not recommended"). The upstream script does not call `get_answer` itself; this adapter
  uses `False` on both sides.
- **Concurrency.** The original sends questions one at a time. Harbor runs several trials at once; each request is
  unchanged.
- **Agent timeout.** The original has no overall deadline. The agent phase allows 7,200 s. Three attempts, each of
  which the OpenAI client may send up to three times with a 600 s timeout and waits of up to 120 s between them, come
  to 6,123 s. The 600 s is a read timeout between chunks, so a reply that keeps streaming slowly can take longer on
  the original side, where it would still be scored; on Harbor the trial would time out.
- **Malformed reply files.** A reply file that is missing or a directory scores 0. A reply that is not valid UTF-8
  is decoded with replacement characters and then graded as usual. The original always receives the reply as a
  string.
- **Grading time limit.** The original has no limit on grading, so a reply that takes minutes to grade is still
  scored there, normally as wrong. Here it scores 0 after 30 s of CPU time (see above).
- **Reply size limit.** A reply file over 10 MiB scores 0 without being read (status `reply_too_large`). A very
  large file can make the grader run out of the verifier's 1 GB of memory and write no reward: in the verifier image,
  600 MiB of 4-byte characters did this before the limit and scores 0 with it
  (`evidence/logs/reply-size-linux-20261230-164606.log`). The original receives replies from the API and has no such
  limit.
- **Never-correct option (from the original data).** 373 of the 1,180 questions offer "All three other options are
  incorrect", and it is never the answer. Guessing among the other three options on those questions raises chance
  accuracy from 25% to 27.6% (`evidence/logs/never-correct-option-20261229-053056.log` from
  `evidence/scripts/never_correct_option.py`).

### Docker build context reuse

On Docker 29.1.3 with buildx 0.39.1, `docker build` of one task's `tests/` directory right after another's produced
an image whose `question.json` was the other task's: the two files had the same path, size (758 bytes) and
modification time (they were written within the same millisecond tick), and the build context transfer kept the
earlier copy. In the first oracle run this scored the reference reply of `2drotation-level1-23-3-3` against the gold
of `2drotation-level1-24-3-3`. Every file that differs between tasks now sits in a directory named after the task,
and the files outside those directories are byte-identical across tasks (checked by the tests), so a reused file is
always the right one. `scripts/check_built_images.py` builds every task's two images in turn and checks that each
contains its own image and question. On the generated dataset it found 0 mismatches in 2,360 checks
(`evidence/logs/check-images-20261224-112441.log`), and again 0 in 2,360 after the review changes
(`evidence/logs/check-images-20261225-174151.log`); on a copy of one task whose Dockerfile copies another task's
image instead, it reported the mismatch and exited 1 (`evidence/logs/negative-checker-20261224-112742.log`; the
changed Dockerfile and image hashes are in `evidence/logs/negative-checker-setup-20261225-160511.log`). The
report from the first oracle run is `evidence/logs/docker-reuse-oracle-20261224-093242-2drotation-level1-23-3-3-report.json`.

## Installation / Prerequisites

- Python 3.12 and [uv](https://docs.astral.sh/uv/).
- Docker, for running the tasks.
- Harbor 0.30.0 (`uv sync --extra parity` installs it with the parity agent).
- An OpenAI-compatible endpoint that serves the model under test, for the parity agent and the original side.

```bash
cd src/spatialviz-bench
uv sync --extra parity
uv run --extra parity pytest -q tests
```

## Troubleshooting

- **sha256 mismatch for a release file.** Delete the file from the cache directory and rerun; the download is
  retried from the pinned revision.
- **`No reply the original would score` in a trial.** `agent/call.json` lists the attempts. If the last attempt is
  `error`, the call failed three times and the trial is left out of the score, as the original leaves out
  `"Failed!!!"` records (the parity agent writes no reply in that case). If it is `no_reply`, the model returned an
  empty non-string reply, which leaves the original with no score for the whole run; discard that run on both sides
  and run it again.
- **A `ValueError` about unpacking in the verifier.** `tests/` must hold exactly one
  `<task-id>/question.json`; regenerate the task.

## Citation

```bibtex
@misc{wang2026spatialvizbenchcognitivelygroundedbenchmarkdiagnosing,
      title={SpatialViz-Bench: A Cognitively-Grounded Benchmark for Diagnosing Spatial Visualization in MLLMs},
      author={Siting Wang and Minnan Pei and Luoyang Sun and Cheng Deng and Yuchen Li and Kun Shao and Zheng Tian and Haifeng Zhang and Jun Wang},
      year={2026},
      eprint={2507.07610},
      archivePrefix={arXiv},
      primaryClass={cs.CV},
      url={https://arxiv.org/abs/2507.07610},
}
```

## Authors & Contributions

Adapter by Ruoke Zhang ([RuokeZhang](https://github.com/RuokeZhang)). SpatialViz-Bench is by Siting Wang, Minnan Pei,
Luoyang Sun, Cheng Deng, Yuchen Li, Kun Shao, Zheng Tian, Haifeng Zhang and Jun Wang.
