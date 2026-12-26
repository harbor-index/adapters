# MMStar → Harbor Adapter

## Overview

This adapter converts [MMStar](https://mmstar-benchmark.github.io/) into Harbor tasks. MMStar is a vision-indispensable multimodal benchmark: 1,500 multiple-choice questions (options A to D), each with one image, where every question needs the image to be answered.

- **Tasks:** 1,500, the full benchmark (`val` split, the only split).
- **Categories:** 6 core capabilities × 3 sub-capabilities, 250 questions per capability: coarse perception, fine-grained perception, instance reasoning, logical reasoning, science & technology, math.
- **Source:** Hugging Face [`Lin-Chen/MMStar`](https://huggingface.co/datasets/Lin-Chen/MMStar), file `MMStar.tsv` at revision `bc98d668301da7b14f648724866e57302778ab27`, with the official evaluation code from [MMStar-Benchmark/MMStar](https://github.com/MMStar-Benchmark/MMStar/tree/88f243ab4a39cb339530085c33aecb22819881a1) at commit `88f243ab4a39cb339530085c33aecb22819881a1` (`eval/`, a VLMEvalKit fork).
- **Metric:** accuracy, using upstream's `MMStar_eval` rule on the first characters of the response. Every capability has 250 questions, so the mean reward over all tasks equals upstream's final score.
- **Not adapted:** the multi-modal gain (MG) and leakage (ML) metrics. They need a second, text-only run of the same model and are not part of the main score.

## What is MMStar?

MMStar ([Chen et al., NeurIPS 2024](https://arxiv.org/abs/2403.20330)) was built after finding that many multimodal benchmark questions can be answered without the image, or were seen during LLM training. The authors filtered about 22k samples from 6 existing benchmarks (SEEDBench, MMBench, MMMU, MathVista, ScienceQA, AI2D) with automated checks and human review, keeping 1,500 questions that need the image and are hard to answer from text alone. The official code prompts each model directly (no agent) and scores the raw response.

## Adapter Features

- **Data:** each task holds `image.jpg` and `question.json` in `/app/task/`. The image bytes are the dataset's original JPEG. `question.json` has the question text (which already lists the options, as in upstream) and the image file name. It has no upstream index, category or source benchmark, so the task files do not point to the answer.
- **Instruction:** upstream's prompt (`Question: {question}\n`), plus a line that says where the image is and where to save the answer.
- **Separate verifier:** the verifier runs in a fresh container with no network. Only `/app/response.txt` is handed over. The answer is only in `tests/config.json`, so the agent never sees it.
- **Grading:** `tests/evaluate.py` applies the `MMStar_eval` rule from `eval/vlmeval/evaluate/mmstar.py`: both strings are lowercased, stripped and newlines become spaces; the response is correct if its first character is the answer letter, or it starts with `(`, `option ` or `the answer is ` followed by the letter. Reward is 1 or 0. Details go to `/logs/verifier/details.json`.
- **Oracle:** `solution/solve.sh` writes the answer letter. Result: 1,500 / 1,500 tasks get reward 1, with 0 exceptions (Harbor 0.29.0; details in Notes & Caveats).
- **Parity agent** (`src/mmstar/parity_agent.py`, `MMStarParityAgent`): upstream has no agent loop, so this agent sends the same single request as upstream's GPT wrapper (`OpenAIWrapper` in `eval/vlmeval/api/gpt.py`): the same prompt, the image saved as JPEG and then thumbnailed to 512 px and re-encoded (`encode_image_to_base64`), `detail: low`, no system prompt, `temperature=0`, `max_tokens=1024`, a 60 s timeout, and the same retry (up to 5 tries). `tests/test_prompt_fidelity.py` checks these. One deliberate difference: when every try fails at the API level (HTTP error, timeout, no connection), upstream scores its fail message as a wrong answer, but the parity agent raises `ApiError` (`ApiRateLimitError` for HTTP 429). Harbor then shows the trial as an error, leaves it out of the mean, and `harbor jobs resume` reruns it. Five empty answers still score 0, as upstream.
- **Parity split:** `--split parity` writes 152 tasks: 10% per sub-capability (`l2_category`), seed 42.

## Generated Task Structure

```
<output-dir>/
└── mmstar-0000/
    ├── task.toml                 # name: mmstar/mmstar__mmstar-0000
    ├── instruction.md
    ├── environment/
    │   ├── Dockerfile
    │   └── task/
    │       ├── question.json     # question (with options) and image file name
    │       └── image.jpg
    ├── solution/solve.sh
    └── tests/
        ├── test.sh
        ├── evaluate.py
        └── config.json           # answer letter (verifier only)
```

Task names are `mmstar-<upstream index>`, zero-padded to 4 digits (index 0 to 1499).

## Run Evaluation / Harness

Registry (after the dataset is published):

```bash
harbor run -d mmstar/mmstar -a <agent> -m <model>
harbor run -d mmstar/mmstar@parity -a <agent> -m <model>
```

Local tasks:

```bash
harbor run -c src/mmstar/run_mmstar.yaml          # oracle by default
harbor run -p datasets/mmstar -a codex -m openai/gpt-4o-mini-2024-07-18
harbor trial start -p datasets/mmstar/mmstar-0000 -a oracle
```

## Usage: Create Task Directories

```bash
cd src/mmstar
uv sync
uv run mmstar --output-dir ../../datasets/mmstar                          # 1,500 tasks
uv run mmstar --split parity --output-dir ../../datasets/mmstar-parity    # 152 tasks
uv run mmstar --limit 10 --output-dir /tmp/mmstar-sample
uv run mmstar --task-ids 0 17 mmstar-0042 --output-dir /tmp/some           # upstream indices or Harbor names
```

Flags: `--output-dir`, `--limit`, `--overwrite`, `--task-ids`, `--split {full,parity}`, `--tsv` (use a local copy of `MMStar.tsv` instead of downloading it).

- `--limit N` (N ≥ 1) takes the first N selected tasks, so a rerun without `--overwrite` covers the same N tasks and writes nothing new.
- `--task-ids` accepts upstream indices (`17`), Harbor names (`mmstar-0017`) and full task names (`mmstar/mmstar__mmstar-0017`). An id that is not in MMStar (or not in the parity split, with `--split parity`) is an error.

## Comparison with Original Benchmark (Parity)

**Pending.** Parity will run on the 152-task parity subset with gpt-4o-mini-2024-07-18, 3 runs per side, reported as mean ± sample SEM. Results will be added here and in `parity_experiment.json`.

Pipeline check (no model): both sides were run once against a local mock server that answers `A` to every request. The request bodies (prompt, image bytes, parameters) were identical on all 152 tasks, and both sides scored the same 40 / 152 tasks as correct.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
|-------|-------|--------|----------------|--------------|----------------------|--------------------|
| mmstar-parity-agent@1.0.0 | gpt-4o-mini-2024-07-18 | accuracy (%) | 3 | 152 (10% of 1,500) | pending | pending |

Reproduction, original side ([parity fork](https://github.com/smsnobin77/MMStar/tree/harbor-parity), see its `eval/harbor_parity/README.md`):

```bash
git clone -b harbor-parity https://github.com/smsnobin77/MMStar.git && cd MMStar/eval
# install the packages listed in harbor_parity/README.md, download MMStar.tsv at the pinned revision, then:
python harbor_parity/make_subset.py /path/to/MMStar.tsv harbor_parity/LMUData
OPENAI_API_KEY=... bash harbor_parity/run_parity.sh 1    # then 2 and 3
```

Reproduction, Harbor side (from the repository root):

```bash
cd src/mmstar && uv sync --extra parity
uv run mmstar --split parity --output-dir ../../datasets/mmstar-parity
cd ../.. && OPENAI_API_KEY=... uv run --project src/mmstar --extra parity harbor run -c src/mmstar/mmstar-parity.yaml   # once per run
```

## Notes & Caveats

- **Oracle run (Docker, at 3c25a67):** Harbor 0.29.0, Docker on Linux (2 CPUs, 16 concurrent trials, about 2 hours): 1,500 / 1,500 tasks get reward 1, with 0 exceptions. During the run, 104 trials failed before the agent started because Docker ran out of network address pools (`all predefined address pools have been fully subnetted`) after an interrupted earlier run left networks behind. These trials were removed and rerun with `harbor jobs resume -f RuntimeError`, and all passed. A `nop` agent (no response file) gets reward 0 on all 10 tasks checked.
- **Oracle re-run (Podman, at fd855c4):** after the `task.toml` and Dockerfile changes, all 1,500 tasks were re-run with Harbor 0.29.0's Docker backend on Podman 5.8.11 (Docker Compose v5.8.1): 16 CPUs, 16 concurrent trials, 1 h 38 m. 1,500 / 1,500 tasks get reward 1, with 0 exceptions and 0 retries. Each task built its own image, and the verifier ran with `no-network`, enforced by an egress-control sidecar per verifier. Differences from Docker: CPU and memory limits were not enforced, file uploads used Harbor's fallback method, and Harbor skipped its image OS check; none of these affects grading. An Apptainer run at the same commit also scored 1,500 / 1,500, with the verifier network left `public` because Harbor's singularity backend does not support `no-network`.
- **Upstream GPT path does not run as-is:** `eval/vlmeval/config.py` registers only local models, so the GPT wrapper cannot be selected from `eval/run.py`, and `infer_data_api` calls `generate(image_path=..., prompt=..., dataset=...)`, which only `GPT4V.generate` accepts, and that method asserts `model == 'gpt-4-vision-preview'`. The [parity fork](https://github.com/smsnobin77/MMStar/tree/harbor-parity) registers `GPT4V` with `gpt-4o-mini-2024-07-18` and removes that assert, with no other change to the request (both marked `harbor-parity`).
- **First-character scoring:** upstream's rule only checks the start of the response, so it can be wrong both ways, here as in upstream:
  - A right answer can score 0: `The correct option is B` scores 0 when the answer is B.
  - A wrong answer can score 1: `Based on the image, the answer is D.` scores 1 when the answer is B, because it starts with `b`. Starting every response this way, with a wrong letter, gives 447 / 1,500 (29.8%), and 51 / 152 (33.6%) on the parity subset.
  - The instruction asks agents to start the file with the letter. The parity prompt is upstream's and does not, so the parity results report how many responses start with an answer form (`B`, `(B)`, `option B`, `the answer is B`).
- **MathVista hint:** 342 of the 1,500 questions (35 of the 152 parity tasks) come from MathVista and include upstream's hint "provide the correct option letter, e.g., A, B, C, D, at the end". A model that follows it and ends with the letter scores 0 on both sides, because only the start is scored. For agents, the instruction's "start the file with the letter" overrides the hint.
- **Known source data issues (kept as in upstream):** the adapter copies upstream's text and images exactly, and the oracle cannot reveal these, because it writes the stored letter:
  - 6 questions refer to more than one image (`<image 2>` or later), but each task has only the first image: 1257, 1305, 1332, 1352, 1361, 1395 (none in the parity subset). In 1257, 1352, 1361 and 1395 the options themselves are images.
  - 176 questions (23 in the parity subset) have at least one option that reads `nan`. In 2 of them the correct option reads `nan`: 0268, 0273.
  - 2 questions have the correct option's text repeated under another letter, and only one letter scores: 1025 (A and C), 1236 (C and D). 4 more have repeated wrong options: 1039, 1435, 1469, 1484 (1484's options A and B read `{}`).
- **API failures:** a trial whose API calls all fail raises `ApiError` instead of scoring 0 (see Parity agent). Rerun these with `harbor jobs resume` until none are left. The original side's `score.py` counts the same failures as `api_failures`; relaunch until it is 0 for every run.
- **No upstream code is copied:** the MMStar repository and dataset card have no license. The scoring rule and prompt are re-implemented (a few lines each) and checked by the tests, and the data is downloaded from Hugging Face at build time.
- **Missing response:** if `/app/response.txt` does not exist, the reward is 0.
- **Network:** the agent phase keeps network access, because CLI agents call their model API. MMStar is public with its answers, so an agent could search the web for them; the parity agent does not. Users who need to rule this out can limit the agent's network to their model API host.
- **Dataset size:** about 120 MB for all 1,500 tasks.
- **Base image:** the task Dockerfile pins `python:3.12-slim` to a digest, so every run uses the same image.

## Installation / Prerequisites

- Docker and [uv](https://docs.astral.sh/uv/).
- Harbor 0.29.0 or newer (`uv tool install harbor`, or `uv sync --extra parity` in `src/mmstar`). `uv.lock` pins 0.29.0, the version used for the oracle run.
- Original side (parity fork): Python 3.11, because `torch==2.1.2` has no Python 3.12 wheel, and `tiktoken>=0.7.0`. The GPT wrapper calls `tiktoken.encoding_for_model("gpt-4o-mini-2024-07-18")`, which older versions do not know; the error is raised inside the retry loop, so every answer would become the fail message.
- Hugging Face access to `Lin-Chen/MMStar` (public, no login needed).
- For parity or agent runs: `OPENAI_API_KEY` (and optionally `OPENAI_BASE_URL`).

## Troubleshooting

- **Parity trials end with `ApiError` or `ApiRateLimitError`:** every try failed. `agent/response.json` in the trial folder has the HTTP status and message in `error`. Lower `n_concurrent_trials` for rate limits, then rerun the failed trials with `harbor jobs resume`.
- **Parity agent fails at once with `OPENAI_API_KEY is not set`:** export the key where Harbor runs (the agent calls the API from the host).
- **Every trial fails before grading with `cannot change network policy after start`:** the verifier uses `network_mode = "no-network"`, which Harbor enforces with nftables rules. This needs `CONFIG_NFT_FIB_INET` in the Docker host kernel. Update Docker Desktop or use a Linux host.
- **Docker Hub rate limit (429) at the start of a large run:** pull the images once before running with high concurrency.
- **Tests:** `uv run pytest` (offline; no API key or Docker needed).

## Citation

```bibtex
@inproceedings{chen2024mmstar,
  title     = {Are We on the Right Way for Evaluating Large Vision-Language Models?},
  author    = {Chen, Lin and Li, Jinsong and Dong, Xiaoyi and Zhang, Pan and Zang, Yuhang and Chen, Zehui and Duan, Haodong and Wang, Jiaqi and Qiao, Yu and Lin, Dahua and Zhao, Feng},
  booktitle = {Advances in Neural Information Processing Systems},
  year      = {2024}
}
```

## Authors & Contributions

This adapter was built by Nobin Sarwar ([@smsnobin77](https://github.com/smsnobin77)). The benchmark, data and original code are by the MMStar authors listed in the citation.
