# MedXpertQA-MM → Harbor Adapter

This adapter brings MedXpertQA-MM, the multimodal track of the MedXpertQA medical exam benchmark, to Harbor.

## Overview

MedXpertQA-MM tests expert-level clinical reasoning on exam questions that come with real medical images.

- **Task Type**: Multiple-choice Q&A (5 options: A-E) with 1-6 clinical images per question
- **Domain**: Medicine (radiology, pathology, dermatology, ECGs, charts), English
- **Dataset size**: 2,000 tasks, the complete MM `test` split
- **Not adapted**: the 5-question MM `dev` split (few-shot examples) and the text-only subset (2,450 questions)
- **Provenance**: [Paper (ICML 2025)](https://arxiv.org/abs/2501.18362) | [Code](https://github.com/TsinghuaC3I/MedXpertQA) | [HuggingFace Dataset](https://huggingface.co/datasets/TsinghuaC3I/MedXpertQA)
- **License**: MIT
- **Modifications**: images are files under `/app/images/` instead of inline API content; agents write the answer letter to `/app/answer.txt`; scoring logic is unchanged

## What is MedXpertQA-MM?

MedXpertQA (Zuo et al., ICML 2025) has 4,460 questions across 17 specialties and 11 body systems. The MM subset is built from exam-style questions with patient information and clinical images, not image-caption pairs. Every question is tagged with a medical task (Diagnosis, Treatment, Basic Science), a body system and a question type (Reasoning or Understanding).

The metric is **accuracy**: the option letter is extracted from the model response and compared with the label. Leaderboard: <https://medxpertqa.github.io>.

## Adapter Features

- **Pinned data**: downloads `MM/test.jsonl` and `images.zip` from HuggingFace at commit `7e7c465`, or reads a local copy (`--source-dir`)
- **Stable IDs**: `MM-26` becomes task `mm-26`
- **Per-question images**: each task image holds only that question's images
- **Original prompt**: the instruction reuses upstream's zero-shot CoT text
- **Original scoring**: `tests/verify.py` ports upstream's `answer_cleansing` and `set_correctness`; reward is 1 or 0
- **Category metadata**: `medical_task`, `body_system`, `question_type` in `task.toml`
- **Isolated grading**: the verifier runs in a separate container that receives only `/app/answer.txt`; the agent phase has no network
- **Frozen parity set**: `--split parity` generates 100 stratified tasks listed in `src/medxpertqa_mm/parity_ids.txt`
- **Parity agent** `medxpertqa-llm@0.1.0` (`medxpertqa_mm.agent:MedXpertQALLMAgent`): the original benchmark calls a chat API directly, so this agent sends the same two requests as upstream and writes the second response to `/app/answer.txt`
- **Checks**: `preflight.py` (key, model, image forwarding), `check_fidelity.py` (requests compared with upstream's own code), unit tests in `tests/`

## Generated Task Structure

```
medxpertqa-mm/
├── mm-0/
│   ├── task.toml                 # metadata, timeouts, verifier and network settings
│   ├── instruction.md            # question, image paths, answer format
│   ├── environment/
│   │   ├── Dockerfile            # python:3.11-slim, copies images to /app/images
│   │   └── images/               # this question's images
│   ├── solution/
│   │   └── solve.sh              # writes the label letter to /app/answer.txt
│   └── tests/
│       ├── test.sh               # runs verify.py, writes the reward
│       ├── verify.py             # original answer extraction + exact match
│       ├── ground_truth.json     # label and options
│       └── UPSTREAM_LICENSE
```

## Run Evaluation / Harness

### Running with Datasets Registry

Available once the dataset is published:

```bash
harbor run -d tsinghuac3i/medxpertqa-mm                                    # oracle
harbor run -d tsinghuac3i/medxpertqa-mm -a <agent_name> -m "<model_name>"
```

### Using Job Configurations

From the repository root, after generating the tasks:

```bash
harbor run -c src/medxpertqa-mm/run_medxpertqa-mm.yaml          # full set, oracle
harbor run -c src/medxpertqa-mm/run_medxpertqa-mm_parity.yaml   # parity set, parity agent
harbor run -p datasets/medxpertqa-mm -a <agent_name> -m "<model_name>"
```

### Running Individual Trial

```bash
harbor trial start -p datasets/medxpertqa-mm/mm-0 -a <agent_name> -m "<model_name>"
```

## Usage: Create Task Directories

```bash
cd src/medxpertqa-mm
uv sync
uv run medxpertqa-mm --output-dir ../../datasets/medxpertqa-mm                        # 2,000 tasks
uv run medxpertqa-mm --split parity --output-dir ../../datasets/medxpertqa-mm-parity  # 100 tasks
```

Flags: `--output-dir`, `--limit`, `--overwrite`, `--task-ids`, `--split` (`full`, `parity`, `parity-201`), `--source-dir`, `--revision`.

Generate the parity set into an empty directory. The command stops if the directory already contains other tasks, because Harbor runs every task it finds there.

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|----------------|--------------|--------------------------------|----------------------------|
| medxpertqa-llm@0.1.0 | deepseek-v4.1-flash | accuracy (%) | 3 | 100 (5%) | 63.33 ± 2.33 | 64.67 ± 2.03 |

| Run | Original | Harbor | Same outcome per question |
|---|---|---|---|
| 1 | 68.0 | 68.0 | 88 of 100 |
| 2 | 61.0 | 65.0 | 86 of 100 |
| 3 | 61.0 | 61.0 | 80 of 100 |

Mean ± sample SEM over runs. The run ranges are identical (61.0 to 68.0). Every question received a non-empty final answer on both sides in every run; there were no Harbor trial exceptions. All 1,200 requests were served as `deepseek-v4-1-flash-261214` (2077AI gateway, `https://app.ppapi.ai/v1`), with no question served by two different models. The model is not deterministic at temperature 0, which is why individual questions flip between runs and sides.

Oracle: 2,000/2,000 tasks, mean reward 1.000, 0 exceptions (Harbor 0.30.0).

Dataset registration: [harbor-datasets PR #432](https://github.com/harbor-framework/harbor-datasets/pull/432) adds `tsinghuac3i/medxpertqa-mm` (2,000 tasks, requested tag `v1.0`) and `tsinghuac3i/medxpertqa-mm-parity` (100 tasks, requested tag `parity`).

Result files for the parity runs, the oracle and the token-limit tests: [Hugging Face parity PR](https://huggingface.co/datasets/harbor-index/parity-experiments-1/discussions/25) ([files](https://huggingface.co/datasets/harbor-index/parity-experiments-1/tree/f4891553bf861ab98ed269dee5e68d8c5a9781fa/adapters/medxpertqa-mm)). They are in Harbor's overflow dataset because `harborframework/parity-experiments` is over the Hub's 1,000,000-file limit.

**Parity set.** The 100 tasks are drawn inside each `medical_task` × `question_type` group with seed 42, in proportion to the full split, and were frozen before any run. Both sides read the same ID file (sha256 of the sorted IDs: `b2aa33ed94d321f5401e033658417fc4c2c629e73a223f34130ea397c54b7d39`).

| medical_task | question_type | Full (2,000) | Parity set (100) |
|---|---|---|---|
| Basic Science | Reasoning | 218 | 11 |
| Basic Science | Understanding | 135 | 7 |
| Diagnosis | Reasoning | 811 | 41 |
| Diagnosis | Understanding | 388 | 19 |
| Treatment | Reasoning | 417 | 21 |
| Treatment | Understanding | 31 | 1 |

**Reproduction Requirements and Steps**

1. **Original benchmark**: fork at https://github.com/anas-zafar/MedXpertQA/tree/harbor-parity (commit `a9855c6`: upstream `5f1db16` plus a driver in `eval/harbor_parity/`; upstream's `main.py`, `utils.py` and `config/` are unchanged).
   ```bash
   cd MedXpertQA/eval
   pip install -r harbor_parity/requirements.txt
   export OPENAI_API_KEY=... OPENAI_BASE_URL=... MEDXPERTQA_PARITY_MAX_TOKENS=32768
   python harbor_parity/run_original.py --model <model id> --run-name run1
   ```
2. **Harbor adapter**:
   ```bash
   cd src/medxpertqa-mm
   uv run medxpertqa-mm --split parity --output-dir ../../datasets/medxpertqa-mm-parity
   uv run --extra parity python -m medxpertqa_mm.preflight --model <model id>
   cd ../..
   PYTHONPATH=src/medxpertqa-mm/src harbor run -c src/medxpertqa-mm/run_medxpertqa-mm_parity.yaml
   ```

Do not select parity tasks with `harbor run --n-tasks`; Harbor orders task directories alphabetically (`mm-1`, `mm-10`, `mm-100`, ...).

Score: accuracy in percent over answered questions, reported as mean ± sample SEM over runs. Questions that received no answer after all retries are listed separately on both sides. Versions: Harbor 0.30.0, dataset commit `7e7c465`, `openai==1.65.1` on the original side.

## Notes & Caveats

- **Two ways to run a task**: `medxpertqa-llm` reproduces upstream's API calls and is the only setup comparable to published numbers. CLI agents read `instruction.md` and open the images themselves; they need image support.
- **Token limit in parity**: `max_tokens` was 32768 on both sides instead of upstream's 2048. DeepSeek V4.1 Flash reasons before answering and the reasoning counts against the limit: on the first 5 parity questions, 2048 left 3 (original) and 2 (Harbor) answers empty, 8192 left 1 on each side and 32768 none. In the reported runs one first-turn request in each of Harbor runs 2 and 3 still reached the limit; the second turn returned an answer.
- **No partial credit**: after upstream's answer cleansing, the first standalone capital A-E must equal the label. A missing or empty `/app/answer.txt` scores 0.
- **Retries and failed requests**: same retry rules as upstream (10 attempts per request, each re-sent up to twice on transient errors, 600 s per request). A request that still fails raises `ApiError`, so Harbor retries the trial and does not count it as a wrong answer; the fork's driver handles such questions the same way. Run `preflight.py` first: it checks the key, the model and that the endpoint passes images to the model.
- **Isolation**: the agent phase runs without network and the verifier runs in a separate container that receives only `/app/answer.txt`. This needs Harbor 0.28 or newer and nftables on the Docker host.
- **Medical content**: about 600 MB of clinical images, some graphic; providers may filter some questions, which then count as incorrect, as upstream does.

## Installation / Prerequisites

- Docker running
- Harbor CLI 0.28 or newer: `uv tool install harbor`
- Python 3.11+ and `uv`; run `uv sync` in `src/medxpertqa-mm`
- Access to `huggingface.co` (public dataset, no token), or a local copy via `--source-dir`
- API keys for the agent and model you run, as environment variables

## Troubleshooting

- **`already holds N task(s) that are not part of this selection`**: use an empty output directory.
- **`Generated 0 tasks` / `Skipped N existing tasks`**: the tasks exist already; pass `--overwrite`.
- **Network errors when a trial starts**: `no-network` needs nftables on the Docker host and Harbor 0.28 or newer.
- **HuggingFace download fails**: download `MM/test.jsonl` and `images.zip` manually and pass `--source-dir`.
- **Reward 0 although the agent answered**: the answer must be in `/app/answer.txt`; the verifier does not read agent logs.

## Citation

```bibtex
@article{zuo2025medxpertqa,
  title={Medxpertqa: Benchmarking expert-level medical reasoning and understanding},
  author={Zuo, Yuxin and Qu, Shang and Li, Yifei and Chen, Zhangren and Zhu, Xuekai and Hua, Ermo and Zhang, Kaiyan and Ding, Ning and Zhou, Bowen},
  journal={arXiv preprint arXiv:2501.18362},
  year={2025}
}
```

## Authors & Contributions

This adapter is developed and maintained by [Anas Zafar](mailto:anaszafar98@gmail.com).

Issues and pull requests: [harbor-index/adapters](https://github.com/harbor-index/adapters).
