## MMSI-Bench → Harbor Adapter

## Overview

MMSI-Bench is a multiple-choice visual question answering benchmark for spatial reasoning across several images of the same real-world scene. This adapter turns each of its 1,000 questions into one Harbor task, `openrobotlab/mmsi-bench-<index>` for index 0 to 999, so the adapted benchmark has 1,000 tasks and excludes nothing.

In each task the question's images (2 for 810 questions, 3 to 10 for the rest) are in `/app/images`, the instruction gives the official prompt unchanged, and the agent writes its answer to `/logs/artifacts/answer.txt`. A separate verifier with no network access scores the answer with the official answer-extraction rule. The reward is 1 or 0, and the metric is accuracy, the mean reward over the tasks, as in the original evaluation.

The only change for agents is a short header that lists the image files and a footer that names the answer file. On 100 questions the official harness scores 52.33 ± 1.76% and Harbor 52.00 ± 2.52%, and the oracle scores 1,000 of 1,000 (see [Parity](#comparison-with-original-benchmark-parity)).

## What is MMSI-Bench?

[MMSI-Bench](https://arxiv.org/abs/2505.23764) ([code](https://github.com/OpenRobotLab/MMSI-Bench), [data](https://huggingface.co/datasets/RunsenXu/MMSI-Bench)) contains 1,000 four-option questions that 3D-vision researchers wrote by hand over real photographs from autonomous driving, robot manipulation and indoor scanning datasets. Each question needs reasoning across two or more images and belongs to one of 11 categories:

- six positional relationships between the camera, objects and regions;
- two attribute types (measurement and appearance);
- two motion types (camera and object);
- multi-step reasoning.

The official evaluation is a copy of VLMEvalKit in the code repository. It sends the images and the question with a fixed post-prompt that asks for the option letter in backticks, extracts the letter with a regular expression, and reports accuracy. On the authors' leaderboard humans reach 97.2% and the best model, Gemini-3-pro, reaches 49.2%. The benchmark is released under CC-BY-4.0.

## Adapter Features

- **Pinned source file.** Tasks are generated from `MMSI_bench.tsv`, the file the official harness evaluates, at Hugging Face revision `ec7c92bfaf7728fcca1d61e3e224e190af309436`. The generator checks it against the MD5 hard-coded in the official harness (`c473f72a345f616fa68a628580b573b6`). Its images, questions and answers are byte-identical to the dataset's parquet release.
- **Original images.** Each task holds the question's original image bytes (2,402 JPEG and 148 PNG files in total), named by position and the first 8 hex digits of the image's SHA-256, such as `image-1-dbc08d0d.jpg`. The instruction lists them in the order the question refers to them. No file name or text the agent sees names the benchmark or the question. The hash keeps different images apart across tasks, because Docker can reuse a cached file from another task's build when name, size and modification time match ([harbor-framework/harbor#3827](https://github.com/harbor-framework/harbor/issues/3827)).
- **Official prompt.** The instruction contains the question followed by the official post-prompt, "Answer with the option's letter from the given choices directly. Enclose the option's letter within ``.", unchanged.
- **Separate offline verifier.** The verifier runs in its own container without network access and receives the gold letter through `[verifier].env`, so nothing in the agent's container reveals or changes it. `tests/grade.py` holds the official `extract_single_choice_with_word_boundary` unchanged and the comparison from `MMSIBenchDataset.evaluate`. Unit tests check both against the upstream source on 20,000 generated answers. `test.sh` writes the reward only after `grade.py` succeeds, so a grader crash leaves no reward file.
- **Oracle.** `solution/solve.sh` writes the gold letter in the format the post-prompt asks for, for example ``` ``B`` ```.
- **Parity agent.** `mmsi_bench.parity_agent:MMSIParityAgent` sends the same chat-completions request as the official harness with an OpenAI model:
  - one user message with every image, then the prompt;
  - each image decoded, saved as JPEG and encoded as JPEG again, as the harness does, with `detail: high`;
  - `temperature` 0, `max_tokens` 2048, a 66 s timeout, and up to 10 attempts with the harness's rule for a successful answer.

  `--ak max_tokens=N` and `--ak timeout=S` change the last two, as GPT4V's `max_tokens` and `timeout` arguments do in the harness. When no attempt gives an answer, the trial ends with `UnknownApiError`, which Harbor gives no valid reward (see Failed calls under [Parity](#comparison-with-original-benchmark-parity)). The image helpers are copied unchanged from the harness's `vlmeval/smp/vlm.py`.
- **Request equivalence.** Pointed at a local stub server, the official harness and the parity agent sent identical request bodies for all 1,000 questions, images included. See [Parity](#comparison-with-original-benchmark-parity).

## Generated Task Structure

```
datasets/mmsi-bench/
├── mmsi-bench-0/
│   ├── task.toml                # name, difficulty, category, image count; the verifier's gold letter
│   ├── instruction.md           # image list, official prompt, answer file
│   ├── environment/
│   │   ├── Dockerfile           # python:3.12-slim, copies images/ to /app/images
│   │   └── images/
│   │       ├── image-1-dbc08d0d.jpg
│   │       └── image-2-17278ba3.jpg
│   ├── solution/
│   │   └── solve.sh             # writes ``<gold>`` to /logs/artifacts/answer.txt
│   └── tests/
│       ├── Dockerfile           # verifier image
│       ├── test.sh              # runs grade.py and writes /logs/verifier/reward.txt
│       └── grade.py             # official answer extraction and comparison
├── mmsi-bench-1/
└── ...
```

The adapter code:

```
src/mmsi-bench/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_mmsi-bench.yaml
├── parity/                      # original-side scripts, the parity subset and scorer, the request check
├── tests/                       # unit tests
└── src/mmsi_bench/
    ├── adapter.py               # MMSIBenchAdapter: writes one task per question
    ├── main.py                  # command line
    ├── data.py                  # downloads, checks and reads the TSV; loads the difficulty labels
    ├── difficulty.json          # difficulty of each question, from the parquet release
    ├── parity_subset.txt        # the 100 questions of --split parity
    ├── prompt.py                # instruction text
    ├── official_request.py      # the official harness's request
    ├── parity_agent.py          # MMSIParityAgent
    └── task-template/
```

## Run Evaluation / Harness

### Running with Datasets Registry

Once the dataset is registered:

```bash
# Oracle
uv run harbor run -d openrobotlab/mmsi-bench

# An agent and model
uv run harbor run -d openrobotlab/mmsi-bench -a claude-code -m claude-haiku-4-5-20251001
```

### Using Job Configurations

From the repository root, after generating the tasks into `datasets/mmsi-bench` (see [Usage](#usage-create-task-directories)):

```bash
# Oracle, the default in the config
uv run harbor run -c src/mmsi-bench/run_mmsi-bench.yaml

# Another agent on the local tasks
uv run harbor run -p datasets/mmsi-bench -a claude-code -m claude-haiku-4-5-20251001
```

The parity agent runs inside the Harbor process. It needs Pillow and this package on the import path:

```bash
OPENAI_API_KEY=... PYTHONPATH=src/mmsi-bench/src \
  uvx --python 3.12 --from harbor==0.31.0 --with pillow==13.0.0 harbor run \
  -p datasets/mmsi-bench -a mmsi_bench.parity_agent:MMSIParityAgent -m gpt-4.1-2025-04-14 -n 8
```

Set `OPENAI_BASE_URL` as well to use an OpenAI-compatible endpoint other than OpenAI. The parity runs add options to this command; see [Parity](#comparison-with-original-benchmark-parity).

### Running Individual Trial

```bash
uv run harbor trial start -p datasets/mmsi-bench/mmsi-bench-0
uv run harbor trial start -p datasets/mmsi-bench/mmsi-bench-0 -a claude-code -m claude-haiku-4-5-20251001
```

## Usage: Create Task Directories

```bash
cd src/mmsi-bench
uv run mmsi-bench --output-dir ../../datasets/mmsi-bench
```

The first run downloads the 1.06 GB TSV once and keeps it in the cache directory. Flags:

- `--output-dir`: where to write the tasks (default `datasets/mmsi-bench` in the current directory).
- `--limit N`: only the first N questions.
- `--overwrite`: replace existing task directories, which are otherwise skipped.
- `--task-ids`: only these tasks, given as `mmsi-bench-<index>` or `<index>`.
- `--split parity`: only the 100 questions of the parity experiments, listed in `src/mmsi_bench/parity_subset.txt` (see [Parity](#comparison-with-original-benchmark-parity)). The default, `--split full`, writes all 1,000.
- `--tsv PATH`: use a local copy of `MMSI_bench.tsv` instead of downloading it. Its MD5 is still checked.
- `--cache-dir PATH`: where the downloaded TSV is kept (default `~/.cache/harbor-mmsi-bench`).

Each task is written to a temporary directory and renamed into place, so an interrupted run leaves no half-written task.

## Comparison with Original Benchmark (Parity)

The official harness and the parity agent in Harbor ran `deepseek-v4.1-flash` on the same 100 questions, three times each, on 2026-12-24 through the Harbor team's endpoint. A check on 10 of the questions on both sides came first, then one full run on both sides, then runs 2 and 3. The run ranges overlap (49 to 55 and 47 to 55), and neither side had a failed call. Accuracy is mean ± sample SEM over the three runs:

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|------------------|--------------|------------------------------|----------------------------|
| mmsi-bench-vlmevalkit@1.1.0 | deepseek-v4.1-flash | Accuracy (%) | 3 | 100 (10%) | 52.33 ± 1.76 | 52.00 ± 2.52 |

| Run | Original | Harbor |
|-----|----------|--------|
| 1 | 49.00 | 55.00 |
| 2 | 53.00 | 47.00 |
| 3 | 55.00 | 54.00 |

The spread within each side comes from the model, which does not answer the same way twice at `temperature` 0: in run 1 the two sides sent identical requests yet gave the same score on only 80 of the 100 questions. For reference, the authors' leaderboard lists GPT-4.1 at 30.9% on all 1,000 questions.

**Per question.** `results_collection/per_question.csv` in the parity results has each run's score and failed-call flag for all 100 questions (`parity/score_runs.py --per-question` writes it). The two sides gave the same score on 80, 80 and 77 of the 100 questions in runs 1, 2 and 3. The endpoint reported the same model snapshot for all 300 Harbor trials (`served_model` in each trial's agent metadata). The uploaded files mask its ID, because the Harbor team asked to keep endpoint details private; the harness does not record it.

**Oracle.** On the current tasks the oracle scores 1,000 of 1,000 with 0 exceptions (Harbor 0.31.0, Docker, agent time limit 3,600 s, run on 2026-12-25; the job is under `oracle/` in the parity results).

**Tasks changed after the parity runs.** The parity runs and the standard-agent check below used tasks whose images were named `mmsi-bench-<index>-<k>` and whose `test.sh` wrote the reward directly. Neither change alters what is sent or scored: rebuilt from the current tasks, the parity agent's requests have the same SHA-256 as the ones recorded in all 300 parity trials and the 10-question check (`payload_sha256` in each trial's agent metadata).

**Standard agent.** `claude-code` 2.1.358 with `claude-haiku-4-5` (the ID on the team's endpoint) ran on the first 10 parity tasks to show that the tasks work with a standard agent. It opens the images with its Read tool and writes its answer in the requested format, and it answered 3 of the 10 correctly. On 3 tasks the agent time limit, then 900 s, stopped it while it was still cropping and re-reading the images with scripts it had written; those trials score 0. The tasks now allow 3,600 s. The task image has no Pillow, and 5 of the 10 trials hit the missing module. The 10 tasks cost $3.13 at Anthropic's list prices.

Links: [original benchmark](https://github.com/OpenRobotLab/MMSI-Bench/tree/13e58a2b8b30d880d7e8a1e4a6aa1c0feda94cac), [adapter PR](https://github.com/harbor-index/adapters/pull/125), [dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/409), [parity results](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/406). `harborframework/parity-experiments` is over the Hub's limit of 1,000,000 files ([harbor-framework/adapters#129](https://github.com/harbor-framework/adapters/issues/129)), so that PR links the files in a [public mirror](https://huggingface.co/datasets/zzwalala/mmsi-bench-parity-experiments/tree/a1bbc93c23c2405c2496f9dd5fae4e60516df7d8/adapters/mmsi-bench) pinned to commit `a1bbc93`.

**Parity subset.** Parity runs on 100 of the 1,000 questions, the same on both sides. `src/mmsi_bench/parity_subset.txt` lists them, and `--split parity` generates only those tasks. `parity/make_subset.py` drew them from each category in proportion to its size (6 to 20 per category) with seed 0; they are 37 easy, 32 medium and 31 hard questions with 258 images. To check the list, run `python parity/make_subset.py <all 1,000 tasks> --out <file>` and compare: it writes the same list.

**Request settings.** Both sides use the harness's config entry for `gpt-4.1-2025-04-14` with another model: `temperature` 0, full-size images at `detail: high`, 10 attempts. DeepSeek V4.1 Flash counts its thinking toward `max_tokens`, so both sides raise the harness's defaults, 2,048 tokens and a 60 s timeout (sent as 66 s), to 16,384 tokens and 300 s (sent as 330 s). Ten attempts and the waits between them can then take up to 3,390 s, which fits in the task's 3,600 s agent limit. The parity runs were made while that limit was 900 s, with `--agent-timeout-multiplier 4` for the same 3,600 s; no trial took longer than 500 s.

**Request equivalence (no API cost).** Both sides were pointed at a local stub server (`parity/capture_server.py`) that answers every request with ``` ``A`` ```:

- **Official harness:** 1,000 requests carrying 2,550 images. Accuracy 26.5%, which is the share of questions whose answer is A.
- **Parity agent in Harbor** (0.28.0, 1,000 trials): all 1,000 request bodies are identical to the official ones, images included. Mean reward 0.265, with no errors.
- **Per question,** Harbor's reward equals the official score on all 1,000 questions.
- **`parity/original_subset.py`** on questions 0 to 9 sends the same 10 requests as the full run.
- **With the parity settings** (model ID `deepseek-v4.1-flash`, 16,384 tokens, 300 s; Harbor 0.31.0): `original_subset.py --model-id` and the parity agent sent identical request bodies for the 100 parity questions, and `parity/score_runs.py` gives both sides 26.00% with no failed calls; 26 of the 100 answers are A.

**Original side.** The official harness is OpenRobotLab/MMSI-Bench at commit `13e58a2b8b30d880d7e8a1e4a6aa1c0feda94cac`, run unchanged. Set it up once, then run the 100 questions with `parity/original_subset.py`, which calls the harness's own `build_dataset`, `infer_data_api` and `MMSIBenchDataset.evaluate`, and builds the harness's `GPT4V` with the settings above. Use a new work dir for each run; the script refuses one that has files in it, because the harness would reuse the predictions cached there:

```bash
cd src/mmsi-bench
bash parity/setup_original.sh <workdir> <path to MMSI_bench.tsv>
cd <workdir>/mmsi-bench && LMUData=<workdir>/LMUData \
  OPENAI_API_KEY=sk-... OPENAI_API_BASE=https://<endpoint>/v1/chat/completions \
  <workdir>/venv/bin/python <adapter>/parity/original_subset.py --model-id deepseek-v4.1-flash \
  --max-tokens 16384 --timeout 300 --ids-file <adapter>/src/mmsi_bench/parity_subset.txt --work-dir <run dir> --nproc 8
```

Besides the harness's result files, the work dir gets `predictions.jsonl`: each question's prediction, the harness's score and whether the call failed. `parity/run_original.sh <workdir> <model> <output dir>` runs the harness's own `run.py` on all 1,000 questions with a model from its config. It refuses an output dir that is not empty, because the harness would reuse the predictions it finds there and make no API calls, and it unsets `MMEVAL_ROOT`, which the harness would use in place of `--work-dir`. The harness requires `OPENAI_API_KEY` to start with `sk-` and prints any other key; both scripts refuse such a key before starting the harness and mask the key in its log. `OPENAI_API_BASE` is the full chat-completions URL of an endpoint other than OpenAI.

**Harbor side.** Generate the 100 tasks, then run the parity agent with the same model and settings, with a new job name for each run:

```bash
cd src/mmsi-bench && uv run mmsi-bench --split parity --output-dir ../../datasets/mmsi-bench-parity && cd ../..
OPENAI_API_KEY=sk-... OPENAI_BASE_URL=https://<endpoint>/v1 PYTHONPATH=src/mmsi-bench/src \
  uvx --python 3.12 --from harbor==0.31.0 --with pillow==13.0.0 harbor run \
  -p datasets/mmsi-bench-parity -a mmsi_bench.parity_agent:MMSIParityAgent -m deepseek-v4.1-flash \
  --ak max_tokens=16384 --ak timeout=300 -n 8 --job-name harbor-run1
```

A trial's reward is 1 for a correct answer and 0 otherwise.

**Failed calls.** A question is a failed call when none of its 10 attempts gave an answer: an empty reply, a timeout, a filtered request or another API error. The harness then records `Failed to obtain answer via API.` as its prediction, and the parity agent ends the trial with `UnknownApiError`, which Harbor gives no valid reward. Neither counts as a wrong answer. `parity/score_runs.py` applies this rule to both sides: on the original side the fail message, on the Harbor side a trial that ended with an error, has no valid reward or is missing. Failed questions are run again on that side, in a new work dir with an `--ids-file` of those questions or a new Harbor job on those tasks, and the first answer for each question is kept. Every run is then scored on the questions answered in all runs on both sides, and the questions left out are listed with the results:

```bash
python src/mmsi-bench/parity/score_runs.py --subset src/mmsi-bench/src/mmsi_bench/parity_subset.txt \
  --original <run 1>/predictions.jsonl,<run 1 rerun>/predictions.jsonl <run 2>/predictions.jsonl <run 3>/predictions.jsonl \
  --harbor jobs/harbor-run1 jobs/harbor-run2 jobs/harbor-run3 --json parity-summary.json --per-question per_question.csv
```

It prints each side's runs, mean ± sample SEM and failed calls per run, and whether the two sides' run ranges overlap; `--per-question` also writes each run's score and failed-call flag per question. It refuses a question listed twice in the subset or in a predictions file.

**Checking requests.** To compare the two sides' requests without API cost, from the repository root:

```bash
python src/mmsi-bench/parity/capture_server.py --port 8765 --out capture-orig &
OPENAI_API_KEY=sk-local OPENAI_API_BASE=http://127.0.0.1:8765/v1/chat/completions \
  bash src/mmsi-bench/parity/run_original.sh <workdir> gpt-4.1-2025-04-14 orig-capture

python src/mmsi-bench/parity/capture_server.py --port 8766 --out capture-harbor &
OPENAI_API_KEY=sk-local OPENAI_BASE_URL=http://127.0.0.1:8766/v1 PYTHONPATH=src/mmsi-bench/src \
  uvx --python 3.12 --from harbor==0.28.0 --with pillow==13.0.0 harbor run \
  -p datasets/mmsi-bench -a mmsi_bench.parity_agent:MMSIParityAgent -m gpt-4.1-2025-04-14 -n 8

python src/mmsi-bench/parity/compare_requests.py capture-orig/requests.jsonl capture-harbor/requests.jsonl
```

`compare_requests.py` exits with status 1 if any request differs or there is nothing to compare, and shows the first difference for up to three prompts. Add `--subset` when the second file covers only some questions. `capture_server.py` refuses an `--out` dir that already holds a capture.

## Notes & Caveats

- **Instruction header and footer.** For agents that work with files, the instruction adds a header that lists the image paths and a footer that names the answer file around the official prompt. The parity agent removes both and sends only the images and the official prompt, as the original harness does. Standard agents see the whole instruction and have to open the images themselves.
- **Failed API calls.** The original harness tries a request up to 10 times. If no attempt gives an answer, it records `Failed to obtain answer via API.` as the prediction, which its own `evaluate` scores as wrong. The parity agent retries the same way and then ends the trial with `UnknownApiError`, which Harbor leaves without a valid reward, whatever the last attempt's error was. The parity comparison counts both as failed calls, reruns them and leaves out what still fails (see Failed calls under [Parity](#comparison-with-original-benchmark-parity)).
- **Output limit and timeout in the parity runs.** The parity runs raise the harness's `max_tokens` (2,048) and timeout (60 s) to 16,384 tokens and 300 s on both sides, because DeepSeek V4.1 Flash counts its thinking toward `max_tokens`. The prompt and everything else in the request are the harness's.
- **Public answers.** The questions and answers are public on Hugging Face. Nothing the agent sees names the benchmark or the question, but the agent phase keeps network access, because installed agents such as claude-code call their model API from the task container, so an agent could still look an answer up. Harbor can limit the agent phase to an allowlist of hosts, but only where the environment can change the network policy after setup; elsewhere such a trial stops with an error (`harbor/trial/trial.py` lines 301-313 in 0.31.0). Of the 34 `task.toml` templates in the repository that set an agent `network_mode`, 32 keep it public.
- **Answer extraction as in the harness's code.** `grade.py` follows the code the harness runs for MMSI-Bench, `MMSIBenchDataset.evaluate` with `extract_single_choice_with_word_boundary` (`vlmeval/dataset/mmsi_bench.py` lines 132-242), which uses regular expressions only. The upstream README also lists a `\{([^}]*)\}` pattern and an LLM fallback for answers the patterns miss; neither is in that code. A comment in `MMSIBenchCircular` (lines 735-748) says the authors used LLM extraction for three models.
- **Repeated question texts.** Five question texts appear twice each (10 tasks), with different images. They are separate questions in the original and separate tasks here.
- **Categories.** The TSV labels categories in Chinese. `metadata.category` in `task.toml` uses the English names of the same questions in the dataset's parquet release, for example `Motion (Cam.)`, and `MSR` for multi-step reasoning.
- **Difficulty.** The official TSV has no difficulty column. `metadata.difficulty` in `task.toml` (easy, medium or hard: 334, 333 and 333 questions) is the `difficulty` column of the dataset's parquet release at the same revision, where a question's `id` is its TSV index. `src/mmsi_bench/difficulty.json` holds the 1,000 labels with the parquet file's URL and SHA-256. Grading does not use them.
- **Image sources.** The images come from ScanNet, nuScenes, Matterport3D, Ego4D, AgiBot-World, DTU, DAVIS-2017 and Waymo, which have their own terms of use.
- **Trial time.** The separate verifier starts a second container for every trial, which adds about 20 seconds per trial.

## Installation / Prerequisites

- Docker, running.
- [uv](https://docs.astral.sh/uv/) and Harbor (tested with 0.28.0, 0.29.0 and 0.31.0).
- Task generation uses only the Python 3.12 standard library: `cd src/mmsi-bench && uv sync`.
- The parity agent needs Pillow 13.0.0 in the Harbor process and an OpenAI API key; see [Run Evaluation](#run-evaluation--harness).
- The original side needs git, uv and about 2 GB for its virtual environment, which uses CPU-only PyTorch. It was set up and run on Linux x86_64. Upstream's `requirements.txt` asks for `decord`, which has no arm64 build, or on macOS arm64 for `eva-decord`, which has no build for Python 3.12, so its setup fails on arm64.
- The parity scripts need Python 3.11 or later; `uv run` in `src/mmsi-bench` provides 3.12.
- Unit tests: `uv run python -m unittest discover -s tests`. Add `--with harbor==0.31.0 --with pillow==13.0.0` after `uv run` to include the parity agent's tests. To check the data against the real files, set `MMSI_TSV` to `MMSI_bench.tsv` and `MMSI_PARQUET` to `MMSI_Bench.parquet` from the pinned revision, and add `--with pyarrow==19.0.1`.

## Troubleshooting

- **`... has MD5 ..., expected c473f72a345f616fa68a628580b573b6`.** The local or cached TSV is not the official file, or a download was cut short. Delete it and run again.
- **`Illegal openai_key [redacted]`, or `OPENAI_API_KEY must ... start with 'sk-'`, from the original side.** The official harness requires `OPENAI_API_KEY` to start with `sk-`.
- **`... is not empty. Use a new output dir for each run`, or `... Use a new --work-dir`.** `run_original.sh` and `original_subset.py` refuse a dir that already has results. Give each run a new one.
- **`... already holds a capture`.** `capture_server.py` refuses to add to an earlier capture. Use a new `--out` dir.
- **`No module named 'mmsi_bench'` or `'PIL'` when loading the parity agent.** Run Harbor through `uvx --with pillow==13.0.0` and set `PYTHONPATH` to this adapter's `src/` directory.
- **Docker disk space.** Each trial builds two small images, which `delete: true` in the config removes afterwards. Interrupted jobs can leave images behind; `docker image prune` removes them.

## Citation

```bibtex
@inproceedings{yang2025mmsi,
  title={MMSI-Bench: A Benchmark for Multi-Image Spatial Intelligence},
  author={Yang, Sihan and Xu, Runsen and Xie, Yiman and Yang, Sizhe and Li, Mo and Lin, Jingli and Zhu, Chenming and Chen, Xiaochen and Duan, Haodong and Yue, Xiangyu and Lin, Dahua and Wang, Tai and Pang, Jiangmiao},
  booktitle={ICLR},
  year={2025}
}
```

## Authors & Contributions

This adapter was built by Zhiwei Zheng. MMSI-Bench, its data and its official evaluation code are the work of Sihan Yang, Runsen Xu, Yiman Xie, Sizhe Yang, Mo Li, Jingli Lin, Chenming Zhu, Xiaochen Chen, Haodong Duan, Xiangyu Yue, Dahua Lin, Tai Wang and Jiangmiao Pang.

**Issues and Contributions:**
- Submit issues and pull requests to the main repository.
- Follow the project's coding style and commit guidelines.
