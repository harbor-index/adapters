# CaveBench → Harbor Adapter

## Overview

> **✍️ TO WRITE (Yichen):** 2–4 sentences in your own words: what the adapter covers, how the 1,180 tasks come from the original test split, and the main adaptation choices (prompt kept verbatim plus a short I/O note; agent phase without network). The facts are listed below.

- **Tasks:** 1,180, one per test question. The test split has 200 episodes (10 per apparatus) and each is asked at k = 1..6 events, except apparatus S11 at k = 3..6 only: 190 questions each at k = 1 and 2, 200 each at k = 3 to 6. No question is excluded.
- **Domains:** 20 apparatuses (S01–S20) in five domains: Dynamics, Thermal physics, Electromagnetism, Acoustics and Optics.
- **Metric:** exact match of the full control sequence (the paper's Exact metric), used as the Harbor reward; event accuracy and format validity are also reported.
- **Source:** [PIER-Lab/CaveBench](https://github.com/PIER-Lab/CaveBench) pinned at [`c75766e`](https://github.com/PIER-Lab/CaveBench/tree/c75766e37d676ec2b012c8eab0aa234a4a0345c0) (MIT license for the code) and the Hugging Face data [linguanxin/CaveBench](https://huggingface.co/datasets/linguanxin/CaveBench) at revision `df3c19c` (no license stated).
- **Parity subset:** 118 tasks (10%), `--split parity`.

## What is CaveBench?

> **✍️ TO WRITE (Yichen):** a short paragraph on the original benchmark: its goal (abductive physical reasoning from internal observations), the setup (a closed apparatus, interior frames F0..Fk, infer the external controls applied at each hidden event), who it is for, and how the original scores it (exact match of the full sequence, reported by k and pooled over all 1,180 questions).

Paper: [CaveBench: Benchmarking Abductive Physical Reasoning from Internal Observations](https://arxiv.org/abs/2611.32251) (Lin et al., 2026) · [Project page](https://pier-lab.github.io/CaveBench/) · [Code](https://github.com/PIER-Lab/CaveBench) · [Data](https://huggingface.co/datasets/linguanxin/CaveBench)

## Adapter Features

- **One task per upstream test question**, named `cavebench/<scene>-<sample>-k<k>` (for example `cavebench/s09-sample-0001-k2`). The upstream question ID is kept in `[metadata].upstream_id`, with the paper's apparatus code, domain and k.
- **Instruction:** the upstream archived prompt verbatim, followed by a short Harbor I/O note (where the frames are, and that the answer goes to `/workspace/answer.json`).
- **Environment:** the first Dockerfile stage downloads the apparatus's test-frame archive from the pinned Hugging Face revision and checks its size and SHA-256; the final image holds only frames F0..Fk of that question. The base image is pinned by digest. The task folders hold no images.
- **No network for the agent:** `[agent] network_mode = "no-network"`. Upstream evaluates models without tools or internet, and the answer key (`labels.jsonl`) is public on Hugging Face. Harbor still lets an installed agent reach its model endpoint.
- **Verifier:** the upstream scorer (`contracts.score`) copied verbatim and SHA-256 checked, run in a separate verifier container. `reward.json` holds `reward` (exact match), `event_accuracy` and `format_valid`. Rescoring all 47,240 released predictions (main, adaptation and reasoning-effort tables) with it reproduces the recorded scores with 0 mismatches.
- **Oracle:** writes the reference sequence from the simulator log; 1,180/1,180 tasks score 1.0.
- **Parity subset:** `--split parity` selects one question per (apparatus, k), 19 × 6 + 4 for S11 = 118, taking in each group the question with the smallest `sha256("cavebench-parity-v1/<id>")`. The result is checked against the frozen list `src/cavebench/parity_ids.txt`.
- **Parity agent `cavebench-llm`** (`cavebench_llm_agent.py`, version `1.1+upstream.c75766e`): installs the upstream inference code at the pinned commit (each file SHA-256 checked) and runs the `run.py --paper-settings` protocol inside the task container. That is the archived prompt plus frames F0..Fk in one message, the model's recorded per-question settings from upstream `inference/profiles.json`, the upstream streaming answer controller, and at most one answer-completion request. It reads `OPENROUTER_API_KEY` (or `CAVEBENCH_API_KEY`) from the host and reports its endpoint to Harbor, so that host is reachable under no-network.
- **Failed requests are not scores:** a question scores 0 only when the protocol ran to completion (both requests returned HTTP 200 from the verified model and finished normally) and the model still gave no legal answer. An HTTP error, lost or cut-off stream, provider error, unverified model identity or local error ends the trial with `ApiError`; the reward is marked invalid and the parity job retries it.
- **`cavebench-parity-score`:** scores both parity sides with the upstream scorer on exactly the frozen IDs and refuses any run with an unmeasured trial or a missing question.

## Generated Task Structure

```
datasets/cavebench/
├── s09-sample-0001-k2/
│   ├── task.toml                 # name, upstream authors, metadata (apparatus, domain, k, upstream_id, pins)
│   ├── instruction.md            # upstream prompt verbatim + Harbor I/O note
│   ├── environment/
│   │   ├── Dockerfile            # downloads and checks the frame archive, keeps F0..Fk
│   │   ├── fetch_frames.py
│   │   └── question.json         # the public upstream question row
│   ├── solution/
│   │   ├── solve.sh              # oracle: copies the reference answer
│   │   └── answer.json
│   └── tests/
│       ├── test.sh               # runs grade.py, writes /logs/verifier/reward.json
│       ├── grade.py
│       ├── contracts.py          # upstream scorer, verbatim
│       └── expected.json
└── ...
```

Adapter code:

```
src/cavebench/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_cavebench.yaml            # oracle job, all 1,180 tasks
├── run_cavebench_parity.yaml     # parity job, cavebench-llm on the 118-task subset
├── cavebench_llm_agent.py        # parity agent
├── run_cavebench_llm.py          # protocol runner copied into the container
├── tests/                        # unit tests
├── validation/oracle-summary.json
└── src/cavebench/
    ├── adapter.py
    ├── main.py
    ├── parity_ids.txt            # frozen 118 upstream IDs
    ├── parity_score.py           # cavebench-parity-score
    └── task-template/
```

## Run Evaluation / Harness

From the registry, once the dataset is published ([harbor-framework/harbor-datasets#431](https://github.com/harbor-framework/harbor-datasets/pull/431)):

```bash
harbor run -d cavebench/cavebench -a oracle                      # all 1,180 tasks
harbor run -d cavebench/cavebench -a <agent> -m "<model>"
harbor run -t cavebench/s09-sample-0001-k2 -a <agent> -m "<model>"   # one task
```

From locally generated tasks (see [Usage](#usage-create-task-directories)), from the root of this repository:

```bash
harbor run -c src/cavebench/run_cavebench.yaml                   # oracle on datasets/cavebench
harbor run -p datasets/cavebench -a <agent> -m "<model>" -n 4
harbor trial start -p datasets/cavebench/s09-sample-0001-k2 -a oracle

# Parity agent on the 118-task subset (needs OPENROUTER_API_KEY in the environment)
PYTHONPATH=src/cavebench harbor run -c src/cavebench/run_cavebench_parity.yaml
# Rerun trials that produced no measurement
PYTHONPATH=src/cavebench harbor jobs resume -p jobs/<job> -f ApiError
```

Results are written to `jobs/`. Each trial's `reward.json` has `reward` (exact match), `event_accuracy` and `format_valid`; the job summary reports their means.

## Usage: Create Task Directories

```bash
cd src/cavebench
uv sync
uv run cavebench --output-dir ../../datasets/cavebench                        # all 1,180 tasks
uv run cavebench --split parity --output-dir ../../datasets/cavebench-parity   # 118-task parity subset
uv run cavebench --task-ids s09-sample-0001-k2 --output-dir ../../datasets/cavebench
```

Flags:
- `--output-dir`: where to write the tasks (default `datasets/cavebench` at the repository root).
- `--split {full,parity}`: all 1,180 questions, or the 118-question parity subset.
- `--task-ids`: only these tasks, as `s09-sample-0001-k2` or the upstream form `scene_02/sample_0001/k2`.
- `--limit N`: only the first N tasks.
- `--overwrite`: replace existing task folders that differ from what the adapter generates (without it they make the run fail; identical folders are kept).
- `--source-dir`: a local copy of the pinned Hugging Face files (`questions.jsonl`, `labels.jsonl`, `test_frames_manifest.json`); by default they are downloaded to `~/.cache/harbor-cavebench` and checked by SHA-256.
- `--ids-out FILE`: also write the selected upstream question IDs, one per line, in the format of upstream `run.py --ids`.

## Comparison with Original Benchmark (Parity)

Upstream evaluates vision-language models directly rather than through an agent harness, so parity uses a custom agent on the Harbor side (Scenario 3). Both sides run the authors' `run.py --paper-settings` protocol with `deepseek/deepseek-v4.1-flash-1017`, one of the paper's 27 models, through OpenRouter chat completions (the upstream default endpoint), 4 questions at a time, on the 118-task parity subset, 3 runs each. The original side is [a fork of CaveBench](https://github.com/wyc0807/CaveBench/tree/c58fe416dbaced5fabff0c4224ecb637fd776a7f) whose only changes are to the runner: `--ids`, `--workers`, `--trace`, `--resume`, and the same failure rule as the Harbor agent. A 10-task sanity check on both sides (2/10 exact on each, the same two questions) came before the runs.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| cavebench-llm@1.1+upstream.c75766e | deepseek/deepseek-v4.1-flash-1017 | exact_match (%) | 3 | 118 (10%) | 16.38 ± 1.2313 | 17.80 ± 1.2945 |
| cavebench-llm@1.1+upstream.c75766e | deepseek/deepseek-v4.1-flash-1017 | event_accuracy (%) | 3 | 118 (10%) | 31.54 ± 2.0529 | 34.69 ± 1.9275 |

- Exact match per run: original 16.10, 14.41, 18.64; Harbor 16.95, 16.10, 20.34. The run ranges overlap.
- All 708 questions produced a measurement (no exceptions, no retries). One original-side question ended without a legal answer after the protocol completed and scores 0, as the paper counts it.
- Per task, no question is solved in 3/3 runs on one side and 0/3 on the other; 91 of 118 have equal solve counts, 15 lean Harbor and 12 lean original.
- For reference, the paper's recorded run of this model scores 16.53% exact on all 1,180 questions and 11.02% on these 118.
- Exact match is the primary metric (a question counts only if every event's control set is right); event accuracy is the fraction of events whose control set is right. Both are means over questions, in percent. Cost: $3.72 in total, including the sanity check.

Links: [adapter PR](https://github.com/harbor-index/adapters/pull/56) · [dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/431) · parity and oracle artifacts in [harbor-index/parity-experiments-1 #26](https://huggingface.co/datasets/harbor-index/parity-experiments-1/discussions/26) (tracking PR [harborframework/parity-experiments #419](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/419)) · [original repository](https://github.com/PIER-Lab/CaveBench) · [parity fork](https://github.com/wyc0807/CaveBench/tree/c58fe416dbaced5fabff0c4224ecb637fd776a7f) · [`parity_experiment.json`](parity_experiment.json)

Reproduce the Harbor side, from the root of this repository:

```bash
uv run --project src/cavebench cavebench --split parity --output-dir datasets/cavebench-parity
export OPENROUTER_API_KEY=...
for n in 1 2 3; do
  PYTHONPATH=src/cavebench harbor run -c src/cavebench/run_cavebench_parity.yaml --job-name cavebench-llm-parity-$n
done
```

Reproduce the original side with the fork (its README has the same steps):

```bash
git clone -b harbor-parity https://github.com/wyc0807/CaveBench.git && cd CaveBench
python -m pip install -r requirements.txt
python prepare_media.py --repo linguanxin/CaveBench --data ./dataset
export CAVEBENCH_API_KEY=...   # OpenRouter key
for n in 1 2 3; do
  mkdir -p run$n
  python run.py --data ./dataset --model deepseek/deepseek-v4.1-flash-1017 --paper-settings \
    --endpoint https://openrouter.ai/api/v1/chat/completions \
    --ids <adapters>/src/cavebench/src/cavebench/parity_ids.txt \
    --output run$n/predictions.jsonl --trace run$n/trace.jsonl --workers 4
done
# If a run exits non-zero, repeat its command with --resume.
```

Score both sides:

```bash
uv run --project src/cavebench cavebench-parity-score \
  --original <CaveBench>/run{1,2,3}/predictions.jsonl \
  --harbor jobs/cavebench-llm-parity-{1,2,3}
```

## Notes & Caveats

> **✍️ TO WRITE (Yichen):** the known limitations and deviations, in your own words. Topics from the notes: (1) upstream `run.py` stops the whole run at the first question with no legal answer, and the fork records it as an empty answer (scored 0) instead; (2) per-question settings in `inference/profiles.json` are used unchanged on both sides and are not described in the paper; (3) the upstream wall-clock limits and OpenRouter provider routing can end a question early with a forced answer, on both sides alike; (4) a provider failure partway through the first request leads to a forced answer from the recent reasoning (`transport_or_provider_failure`), which is scored, as in the authors' runner; (5) the paper's numbers are single runs per model; (6) 5 reference sequences coincide with the order of the allowed-control list in the prompt (the prompt is upstream's, verbatim); (7) image builds need huggingface.co, while the agent phase has no network except the model endpoint; (8) the Hugging Face data states no license.

## Installation / Prerequisites

- [Harbor](https://github.com/harbor-framework/harbor) 0.27.0 (`uv tool install harbor`) and Docker.
- [uv](https://docs.astral.sh/uv/) and Python 3.12 or later for the adapter: `cd src/cavebench && uv sync`.
- Network access to huggingface.co when generating tasks (about 6 MB of question files) and when building images (one frame archive per apparatus, 5–44 MB, 461 MB for all 20).
- For the parity agent only: an OpenRouter key in `OPENROUTER_API_KEY`.

## Troubleshooting

- **Image build fails while fetching frames:** the build downloads from huggingface.co and checks the archive's size and SHA-256 against the pinned revision. Check the network, then rerun; a checksum error means the file served differs from the pinned one.
- **Generation fails on an existing folder:** a task folder that differs from what the adapter would write stops the run. Use `--overwrite` to replace it.
- **Trials end in `ApiError`:** the model request failed (HTTP error, lost stream, provider error or wrong model), so the trial has no score. Rerun them with `PYTHONPATH=src/cavebench harbor jobs resume -p jobs/<job> -f ApiError`.
- **`cavebench-parity-score` refuses a run:** a Harbor job still has an unmeasured trial, or an original predictions file is missing questions. Resume the job, or rerun the original command with `--resume`.
- **Original `run.py` exits non-zero:** some questions hit request failures and were not recorded. Rerun the same command with `--resume`.

## Citation

```bibtex
@misc{lin2026cavebench,
  title  = {{CaveBench}: Benchmarking Abductive Physical Reasoning from Internal Observations},
  author = {Lin, Guanxin and Yang, Chen and Zeng, Shenxiang and Zhu, Honghui and Li, Xin and Deng, Wenbo and Fan, Jiansheng and Wang, Chen},
  year   = {2026},
  eprint = {2611.32251},
  archivePrefix = {arXiv},
  primaryClass = {cs.CV},
  url    = {https://arxiv.org/abs/2611.32251}
}
```

## Authors & Contributions

This adapter was developed by [Yichen Wang](mailto:ycwang6371@gmail.com). CaveBench was created by Guanxin Lin, Chen Yang, Shenxiang Zeng, Honghui Zhu, Xin Li, Wenbo Deng, Jiansheng Fan and Chen Wang (Tsinghua University).

Issues and pull requests: [harbor-index/adapters](https://github.com/harbor-index/adapters).
