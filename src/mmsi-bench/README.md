## MMSI-Bench → Harbor Adapter

## Overview

MMSI-Bench is a multiple-choice visual question answering benchmark for spatial reasoning across several images of the same real-world scene. This adapter turns each of its 1,000 questions into one Harbor task, `openrobotlab/mmsi-bench-<index>` for index 0 to 999, so the adapted benchmark has 1,000 tasks and excludes nothing.

In each task the question's images (2 for 810 questions, 3 to 10 for the rest) are in `/app/images`, the instruction gives the official prompt unchanged, and the agent writes its answer to `/logs/artifacts/answer.txt`. A separate verifier with no network access scores the answer with the official answer-extraction rule. The reward is 1 or 0, and the metric is accuracy, the mean reward over the tasks, as in the original evaluation.

The only change for agents is a short header that lists the image files and a footer that names the answer file. Parity experiments are pending (see [Parity](#comparison-with-original-benchmark-parity)).

## What is MMSI-Bench?

[MMSI-Bench](https://arxiv.org/abs/2505.23764) ([code](https://github.com/OpenRobotLab/MMSI-Bench), [data](https://huggingface.co/datasets/RunsenXu/MMSI-Bench)) contains 1,000 four-option questions that 3D-vision researchers wrote by hand over real photographs from autonomous driving, robot manipulation and indoor scanning datasets. Each question needs reasoning across two or more images and belongs to one of 11 categories:

- six positional relationships between the camera, objects and regions;
- two attribute types (measurement and appearance);
- two motion types (camera and object);
- multi-step reasoning.

The official evaluation is a copy of VLMEvalKit in the code repository. It sends the images and the question with a fixed post-prompt that asks for the option letter in backticks, extracts the letter with a regular expression, and reports accuracy. On the authors' leaderboard humans reach 97.2% and the best model, Gemini-3-pro, reaches 49.2%. The benchmark is released under CC-BY-4.0.

## Adapter Features

- **Pinned source file.** Tasks are generated from `MMSI_bench.tsv`, the file the official harness evaluates, at Hugging Face revision `ec7c92bfaf7728fcca1d61e3e224e190af309436`. The generator checks it against the MD5 hard-coded in the official harness (`c473f72a345f616fa68a628580b573b6`). Its images, questions and answers are byte-identical to the dataset's parquet release.
- **Original images.** Each task holds the question's original image bytes (2,402 JPEG and 148 PNG files in total) under task-unique names such as `mmsi-bench-42-1.jpg`. The instruction lists them in the order the question refers to them.
- **Official prompt.** The instruction contains the question followed by the official post-prompt, "Answer with the option's letter from the given choices directly. Enclose the option's letter within ``.", unchanged.
- **Separate offline verifier.** The verifier runs in its own container without network access and receives the gold letter through `[verifier].env`, so nothing in the agent's container reveals or changes it. `tests/grade.py` holds the official `extract_single_choice_with_word_boundary` unchanged and the comparison from `MMSIBenchDataset.evaluate`. Unit tests check both against the upstream source on 20,000 generated answers.
- **Oracle.** `solution/solve.sh` writes the gold letter in the format the post-prompt asks for, for example ``` ``B`` ```.
- **Parity agent.** `mmsi_bench.parity_agent:MMSIParityAgent` sends the same chat-completions request as the official harness with an OpenAI model:
  - one user message with every image, then the prompt;
  - each image decoded, saved as JPEG and encoded as JPEG again, as the harness does, with `detail: high`;
  - `temperature` 0, `max_tokens` 2048, a 66 s timeout, and up to 10 attempts with the harness's rule for a successful answer.

  The image helpers are copied unchanged from the harness's `vlmeval/smp/vlm.py`.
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
│   │       ├── mmsi-bench-0-1.jpg
│   │       └── mmsi-bench-0-2.jpg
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
├── parity/                      # original-side scripts and the request check
├── tests/                       # unit tests
└── src/mmsi_bench/
    ├── adapter.py               # MMSIBenchAdapter: writes one task per question
    ├── main.py                  # command line
    ├── data.py                  # downloads, checks and reads the TSV; loads the difficulty labels
    ├── difficulty.json          # difficulty of each question, from the parquet release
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
  uvx --python 3.12 --from harbor==0.28.0 --with pillow==13.0.0 harbor run \
  -p datasets/mmsi-bench -a mmsi_bench.parity_agent:MMSIParityAgent -m gpt-4.1-2025-04-14 -n 8
```

Set `OPENAI_BASE_URL` as well to use an OpenAI-compatible endpoint other than OpenAI.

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
- `--tsv PATH`: use a local copy of `MMSI_bench.tsv` instead of downloading it. Its MD5 is still checked.
- `--cache-dir PATH`: where the downloaded TSV is kept (default `~/.cache/harbor-mmsi-bench`).

Each task is written to a temporary directory and renamed into place, so an interrupted run leaves no half-written task.

## Comparison with Original Benchmark (Parity)

Parity experiments are pending. The plan, to be confirmed with the Harbor team, is three runs of `gpt-4.1-2025-04-14` on all 1,000 questions on each side: the official harness on one side, and the parity agent in Harbor on the other. A run of `claude-code` on a sample of tasks will show that the tasks also work with a standard agent. For reference, the authors' leaderboard lists GPT-4.1 at 30.9%.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|------------------|--------------|------------------------------|----------------------------|
| mmsi-bench-vlmevalkit@1.0.0 | gpt-4.1-2025-04-14 | Accuracy | pending | 1,000 | pending | pending |

**Request equivalence (no API cost).** Both sides were pointed at a local stub server (`parity/capture_server.py`) that answers every request with ``` ``A`` ```:

- **Official harness:** 1,000 requests carrying 2,550 images. Accuracy 26.5%, which is the share of questions whose answer is A.
- **Parity agent in Harbor** (0.28.0, 1,000 trials): all 1,000 request bodies are identical to the official ones, images included. Mean reward 0.265, with no errors.
- **Per question,** Harbor's reward equals the official score on all 1,000 questions.
- **`parity/original_subset.py`** on questions 0 to 9 sends the same 10 requests as the full run.

**Original side.** The official harness is OpenRobotLab/MMSI-Bench at commit `13e58a2b8b30d880d7e8a1e4a6aa1c0feda94cac`, run unchanged:

```bash
cd src/mmsi-bench
bash parity/setup_original.sh <workdir> <path to MMSI_bench.tsv>
OPENAI_API_KEY=sk-... bash parity/run_original.sh <workdir> gpt-4.1-2025-04-14 <output dir>
```

The harness requires `OPENAI_API_KEY` to start with `sk-`. For another endpoint, set `OPENAI_API_BASE` to its full chat-completions URL. To run only some questions, use `parity/original_subset.py`, which calls the harness's own `infer_data_api` and `MMSIBenchDataset.evaluate`. Give each run of `run_original.sh` a new output dir. It refuses a dir that is not empty, because the harness would reuse the predictions it finds there and make no API calls. The harness prints the API key in its log, and both scripts mask it.

**Harbor side.** Use the parity agent command under [Run Evaluation](#run-evaluation--harness), with the same model. A trial's reward is 1 for a correct answer and 0 otherwise.

**Failed calls.** A question counts as failed on the original side when its prediction is `Failed to obtain answer via API.`, and on the Harbor side when its trial ended with an error. Failed questions are run again on that side, with `parity/original_subset.py` or by generating them with `--task-ids` for the parity agent. Each side's accuracy is then taken over the questions answered on both sides, and the number left out is reported with the results.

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

`compare_requests.py` exits with status 1 if any request differs, and shows the first difference for up to three prompts. Add `--subset` when the second file covers only some questions.

## Notes & Caveats

- **Instruction header and footer.** For agents that work with files, the instruction adds a header that lists the image paths and a footer that names the answer file around the official prompt. The parity agent removes both and sends only the images and the official prompt, as the original harness does. Standard agents see the whole instruction and have to open the images themselves.
- **Failed API calls.** The original harness tries a request up to 10 times. If every attempt fails, it records `Failed to obtain answer via API.` as the prediction, which scores as wrong. The parity agent retries the same way, and an empty reply after 10 attempts also scores 0. If the last attempt raises an error, the trial ends with a Harbor error: Harbor scores a timeout or a content-filter refusal as 0, and leaves rate-limit, server and other API errors without a valid reward. The parity comparison treats failed calls the same way on both sides (see Failed calls under [Parity](#comparison-with-original-benchmark-parity)).
- **Public answers.** The questions and answers are public on Hugging Face, and the task container keeps network access because agents such as claude-code need it for their model API. An agent could look up the answer.
- **Repeated question texts.** Five question texts appear twice each (10 tasks), with different images. They are separate questions in the original and separate tasks here.
- **Categories.** The TSV labels categories in Chinese. `metadata.category` in `task.toml` uses the English names of the same questions in the dataset's parquet release, for example `Motion (Cam.)`, and `MSR` for multi-step reasoning.
- **Difficulty.** The official TSV has no difficulty column. `metadata.difficulty` in `task.toml` (easy, medium or hard: 334, 333 and 333 questions) is the `difficulty` column of the dataset's parquet release at the same revision, where a question's `id` is its TSV index. `src/mmsi_bench/difficulty.json` holds the 1,000 labels with the parquet file's URL and SHA-256. Grading does not use them.
- **Image sources.** The images come from ScanNet, nuScenes, Matterport3D, Ego4D, AgiBot-World, DTU, DAVIS-2017 and Waymo, which have their own terms of use.
- **Trial time.** The separate verifier starts a second container for every trial, which adds about 20 seconds per trial.

## Installation / Prerequisites

- Docker, running.
- [uv](https://docs.astral.sh/uv/) and Harbor (tested with 0.28.0 and 0.29.0).
- Task generation uses only the Python 3.12 standard library: `cd src/mmsi-bench && uv sync`.
- The parity agent needs Pillow 13.0.0 in the Harbor process and an OpenAI API key; see [Run Evaluation](#run-evaluation--harness).
- The original side needs git, uv and about 2 GB for its virtual environment, which uses CPU-only PyTorch.
- Unit tests: `uv run python -m unittest discover -s tests`. Add `--with harbor==0.28.0 --with pillow==13.0.0` after `uv run` to include the parity agent's tests. To check the data against the real files, set `MMSI_TSV` to `MMSI_bench.tsv` and `MMSI_PARQUET` to `MMSI_Bench.parquet` from the pinned revision, and add `--with pyarrow==19.0.1`.

## Troubleshooting

- **`... has MD5 ..., expected c473f72a345f616fa68a628580b573b6`.** The local or cached TSV is not the official file, or a download was cut short. Delete it and run again.
- **`Illegal openai_key [redacted]`, or `OPENAI_API_KEY must be set and start with 'sk-'`, from the original side.** The official harness requires `OPENAI_API_KEY` to start with `sk-`.
- **`... is not empty. Use a new output dir for each run`.** `run_original.sh` refuses an output dir that already has results. Give each run a new one.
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
