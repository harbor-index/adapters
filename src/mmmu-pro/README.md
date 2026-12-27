# MMMU-Pro → Harbor Adapter

## Overview

This adapter converts [MMMU-Pro](https://mmmu-benchmark.github.io/#leaderboard) into Harbor tasks. MMMU-Pro is a harder, more robust version of MMMU: college-level multiple-choice questions over images from 30 subjects in 6 disciplines.

- **Tasks:** 3,460, which is every question of the two settings in the official MMMU-Pro score:
  - `standard`: "standard (10 options)", 1,730 tasks. The question text and its options (10 for most questions, 2 to 12 in all) are given as text, with 1 to 7 images.
  - `vision`: 1,730 tasks. The same questions, but the question and options are shown only inside one screenshot or photo.
- **Source:** Hugging Face [`MMMU/MMMU_Pro`](https://huggingface.co/datasets/MMMU/MMMU_Pro) at revision `0d7426df4ccb3d8704a992fe6850abee7c262127` (Apache-2.0), with the official inference and scoring code from [MMMU-Benchmark/MMMU](https://github.com/MMMU-Benchmark/MMMU/tree/e68841074635dfc9817be17059d747c095427fb7/mmmu-pro) at commit `e68841074635dfc9817be17059d747c095427fb7`.
- **Not adapted:** "standard (4 options)". It is an ablation setting and is not part of the official score.
- **Metric:** accuracy (exact match on the parsed option letter). The official MMMU-Pro score is the mean of the two settings. Both settings have 1,730 tasks, so the mean reward over all tasks equals that score.

## What is MMMU-Pro?

MMMU-Pro ([Yue et al., ACL 2025](https://arxiv.org/abs/2409.02813)) builds on MMMU in three steps: it removes questions that text-only models can answer, it adds options so most questions have 10, and it adds a vision-only setting where the model must read the question from an image. Models score much lower on MMMU-Pro than on MMMU. The official code prompts each model directly (no agent) with a chain-of-thought (CoT) or direct-answer prompt and parses the last `Answer: X` line.

## Adapter Features

- **Data:** each task holds its images in `/app/task/images/` and `question.json` in `/app/task/`. For `vision` tasks, `question.json` has no question text or options, so the agent must read the image, as in upstream. `question.json` has no upstream id or subject, so the task files do not point to the answer. The question text itself is public, so an agent with web access could still search for it (see Network in Notes & Caveats).
- **Instruction:** the upstream CoT prompt. For `standard` tasks it includes the question and lettered options, with a list that maps each `<image N>` tag to its file. The agent writes its full response to `/app/response.txt`.
- **Separate verifier:** the verifier runs in a fresh container with no network. Only `/app/response.txt` is handed over. The answer is only in `tests/config.json`, so the agent never sees it.
- **Grading:** `tests/evaluate.py` uses upstream's `parse_multi_choice_response` and `get_multi_choice_info` (copied from `mmmu-pro/evaluate.py`), then an exact match with the answer letter. Reward is 1 or 0. Details (parsed letter, answer) go to `/logs/verifier/details.json`.
- **Oracle:** `solution/solve.sh` writes `Answer: <letter>`. Result: 3,460 / 3,460 tasks get reward 1, with 0 exceptions (Harbor 0.29.0).
- **Parity agent** (`src/mmmu_pro/parity_agent.py`, `MMMUProParityAgent`): upstream has no agent loop, so this agent sends the same single request as `mmmu-pro/infer/infer_gpt.py`. It uses the same prompt text (rebuilt with upstream's own functions), the same images in the same order, PNG re-encoding with the `data:image/jpeg` label, the same system prompt, `max_tokens=4096`, no temperature, and a 60 s timeout. A network error where no response arrived is retried up to 2 more times, and the parity fork does the same (upstream has no retry). A failed request gives an empty response, as upstream's `{"error": ...}` responses do. `tests/test_prompt_fidelity.py` checks that the request content is identical to upstream's for both settings and both prompt modes.
- **Parity split:** `--split parity` writes 348 tasks: 174 questions (10% per subject, seed 42, from the standard setting) in both settings.

## Generated Task Structure

```
<output-dir>/
├── standard-test-history-1/
│   ├── task.toml                 # name: mmmu/mmmu-pro__standard-test-history-1
│   ├── instruction.md
│   ├── environment/
│   │   ├── Dockerfile
│   │   └── task/
│   │       ├── question.json     # setting, question, options, image files
│   │       └── images/image_1.png
│   ├── solution/solve.sh
│   └── tests/
│       ├── test.sh
│       ├── evaluate.py
│       └── config.json           # options and answer (verifier only)
└── vision-test-history-1/
    └── ...                       # same layout; question.json has no text or options
```

Task names are `<setting>-<upstream id>`, lowercased with `_` replaced by `-` (for example `test_History_1` becomes `standard-test-history-1` and `vision-test-history-1`).

## Run Evaluation / Harness

Registry (after the dataset is published):

```bash
harbor run -d mmmu/mmmu-pro -a <agent> -m <model>
harbor run -d mmmu/mmmu-pro@parity -a <agent> -m <model>
```

Local tasks:

```bash
harbor run -c src/mmmu-pro/run_mmmu-pro.yaml          # oracle by default
harbor run -p datasets/mmmu-pro -a codex --ak version=0.179.0 -m openai/gpt-4o-mini-2024-07-18
harbor trial start -p datasets/mmmu-pro/standard-test-history-1 -a oracle
```

## Usage: Create Task Directories

```bash
cd src/mmmu-pro
uv sync
uv run mmmu-pro --output-dir ../../datasets/mmmu-pro                            # 3,460 tasks
uv run mmmu-pro --split parity --output-dir ../../datasets/mmmu-pro-parity      # 348 tasks
uv run mmmu-pro --setting vision --limit 10 --output-dir /tmp/mmmu-pro-sample
uv run mmmu-pro --task-ids test_History_1 --output-dir /tmp/one                 # both settings
```

Flags: `--output-dir`, `--limit`, `--overwrite`, `--task-ids` (Harbor names or upstream ids), `--split {full,parity}`, `--setting {all,standard,vision}`. `--limit N` writes the first N tasks in total. `standard` comes before `vision`, so a small limit with `--setting all` gives only `standard` tasks. Add `--setting vision` to get `vision` tasks.

## Comparison with Original Benchmark (Parity)

Parity ran on the 348-task parity subset (10% of 3,460) with gpt-4o-mini-2024-07-18 and the CoT prompts, 3 runs per side. Both sides sent the same requests at the same time from the same machine. Scores are accuracy (%) over all 348 tasks, reported as mean ± sample SEM.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
|-------|-------|--------|----------------|--------------|----------------------|--------------------|
| mmmu-pro-parity-agent@1.0.0 | gpt-4o-mini-2024-07-18 | accuracy (%) | 3 | 348 (10% of 3,460) | 40.23 ± 0.72 | 40.71 ± 0.42 |
| codex@0.179.0 | gpt-4o-mini-2024-07-18 | accuracy (%) | 1 | 348 (10% of 3,460) | N/A | 35.92 |

- Runs, original: 39.37, 39.66, 41.67. Runs, Harbor: 41.38, 40.80, 39.94. The ranges overlap.
- Per setting (original vs Harbor): `standard` 43.68 ± 1.45 vs 43.30 ± 0.51 (ranges overlap), `vision` 36.78 ± 0.33 vs 38.12 ± 0.38 (ranges touch at 37.36).
- Per task: 251 of 348 tasks have the same number of correct runs (out of 3) on both sides. Harbor is higher on 48 tasks and the original on 49.
- Checks: the request content (prompt text and images) is identical to upstream's on all 348 tasks, and the Harbor verifier gives the same letter as upstream's `evaluate.py` on every parsed response. 0 API errors in all 6 runs.
- The `codex` row is not a parity comparison (upstream has no agent). It shows that the tasks work with a standard CLI agent: codex opens the images with its image tool and writes `/app/response.txt`. Score: 125 / 348 (standard 70 / 174 = 40.23, vision 55 / 174 = 31.61). On 13 tasks codex gave an answer in chat but did not write the file, so those get reward 0.

Reproduction, original side ([parity fork](https://github.com/dipta007/MMMU/tree/harbor-parity), see its `mmmu-pro/harbor_parity/README.md`):

```bash
git clone -b harbor-parity https://github.com/dipta007/MMMU.git && cd MMMU/mmmu-pro
pip install datasets==5.2.0 pillow==13.0.0 requests==2.34.2 openai==3.73.0 pyyaml==6.0.5 tqdm==4.70.2 numpy==2.5.5 pandas==3.1.2
OPENAI_API_KEY=... bash harbor_parity/run_parity.sh 1    # then 2 and 3
```

Reproduction, Harbor side (from the repository root):

```bash
cd src/mmmu-pro && uv sync --extra parity
uv run mmmu-pro --split parity --output-dir ../../datasets/mmmu-pro-parity
cd ../.. && OPENAI_API_KEY=... uv run --project src/mmmu-pro --extra parity harbor run -c src/mmmu-pro/mmmu-pro-parity.yaml   # once per run
```

Links: original benchmark [MMMU-Benchmark/MMMU](https://github.com/MMMU-Benchmark/MMMU), parity fork [dipta007/MMMU@harbor-parity](https://github.com/dipta007/MMMU/tree/harbor-parity), adapter PR [harbor-index/adapters#134](https://github.com/harbor-index/adapters/pull/134), dataset PR [harbor-datasets#77](https://huggingface.co/datasets/harborframework/harbor-datasets/discussions/77), parity results [parity-experiments-1#11](https://huggingface.co/datasets/harbor-index/parity-experiments-1/discussions/11).

## Notes & Caveats

- **Upstream bugs found (fixed only in the parity fork, with `harbor-parity` comments; the first two are reported in [MMMU#384](https://github.com/MMMU-Benchmark/MMMU/issues/384)):**
  - `infer_gpt.py` checks `len(sys.argv) == 3` but reads `sys.argv[3]`, so the model, mode and setting arguments are always ignored and the defaults (`gpt-4o`, `direct`, `vision`) run. The fork checks `>= 4`.
  - When `infer_gpt.py` saves **vision** results, it drops only keys that start with `image_`. The vision column is `image`, so `json.dump` fails after all requests are done. The fork drops `image` too.
  - The API key is hard-coded as `'your_api_key'`. The fork reads `OPENAI_API_KEY`.
- **Retry on network errors:** upstream sends each request once. During parity, a few requests failed with SSL errors before any response arrived, which upstream scores as a random guess. In that first attempt, Harbor had 7 such errors (40.80%) and the original had 6 (41.09%). That attempt is not reported. Both the fork and the parity agent now retry these errors up to 2 times, and the 3 reported runs were made after this change. Read timeouts and API errors are still not retried.
- **Task files changed after parity:** the parity runs used tasks whose `question.json` also had the upstream `id` and `subject`. These fields were then removed so that the task files do not point to the answer. Also, `standard-validation-pharmacy-4` and `standard-validation-pharmacy-22` no longer ship images that no `<image N>` tag uses (3 images in all); upstream never sends these, and the parity agent did not send them either. So the parity requests are unchanged. The oracle and the `codex` run use the tasks with the id removed; the 2 changed tasks were re-checked with the oracle (2/2).
- **Random fallback:** when no letter can be parsed, upstream picks a random letter from a stream seeded once per result file, so a pick depends on the earlier samples in that file. The verifier seeds per task with `"42:<task name>"`, so each task always gets the same pick. The expected score is the same.
- **Missing response:** if `/app/response.txt` does not exist (the agent never answered), the reward is 0 with no random guess. Upstream always has a response, and an empty one gets the random pick. An empty file from a failed parity request is scored as upstream does.
- **Instruction for agents:** standard agents get the upstream CoT prompt plus a list of image files and a line that says where to save the response. The parity agent ignores `instruction.md` and sends upstream's exact prompt.
- **Network:** the agent phase keeps network access, because CLI agents call their model API. MMMU-Pro is public with its answers, so an agent could search the web for them; the parity agent does not. Users who need to rule this out can limit the agent's network to their model API host.
- **Image size:** the full dataset is about 2.3 GB.

## Installation / Prerequisites

- Docker and [uv](https://docs.astral.sh/uv/).
- Harbor 0.29.0 or newer (`uv tool install harbor`, or `uv sync --extra parity` in `src/mmmu-pro`). Tested on 0.29.0 and 0.30.0. `uv.lock` pins 0.29.0, the version the parity runs used.
- Hugging Face access to `MMMU/MMMU_Pro` (public, no login needed).
- For parity or agent runs: `OPENAI_API_KEY` (and optionally `OPENAI_BASE_URL`).

## Troubleshooting

- **Slow first run:** the first `uv run mmmu-pro` downloads the dataset (about 2 GB) into the Hugging Face cache. Set `HF_HOME` to move the cache.
- **Parity tasks score 0 or show a random letter:** check `agent/response.json` in the trial folder. A non-empty `error` means the API call failed (for example a missing key or rate limit). These trials do not fail: as in upstream, the empty response is scored as a random guess. Before you use a score, count the trials with a non-empty `error`. Lower `n_concurrent_trials` if you see rate limits.
- **Every trial fails before grading with `cannot change network policy after start`:** the verifier uses `network_mode = "no-network"`, and Harbor enforces it with nftables rules. This needs `CONFIG_NFT_FIB_INET` in the Docker host kernel. Check it with `docker run --rm alpine sh -c 'zcat /proc/config.gz | grep NFT_FIB_INET'`. Some Docker Desktop versions on macOS do not have it (our runs used Docker Desktop with kernel `6.10.14-linuxkit`, which has it). Fix: update Docker Desktop or use a Linux host. For a local check only, you can delete the `network_mode` lines under `[verifier]` and `[verifier.environment]` in each `task.toml`. The verifier then has network access, but it does not use it.
- **Tests:** `uv run --extra parity --group dev pytest` (the prompt-fidelity test downloads the dataset; set `MMMU_PRO_SKIP_DATA=1` to skip it).

## Citation

```bibtex
@inproceedings{yue2025mmmupro,
  title     = {{MMMU-Pro}: A More Robust Multi-discipline Multimodal Understanding Benchmark},
  author    = {Yue, Xiang and Zheng, Tianyu and Ni, Yuansheng and Wang, Yubo and Zhang, Kai and Tong, Shengbang and Sun, Yuxuan and Yu, Botao and Zhang, Ge and Sun, Huan and Su, Yu and Chen, Wenhu and Neubig, Graham},
  booktitle = {Proceedings of the 63rd Annual Meeting of the Association for Computational Linguistics},
  year      = {2025}
}
```

## Authors & Contributions

This adapter was built by Shubhashis Roy Dipta ([@dipta007](https://github.com/dipta007)). The benchmark, data and original code are by the MMMU-Pro authors listed in the citation.
