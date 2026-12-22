# MaritimeBench → Harbor Adapter

## Overview

This adapter converts [MaritimeBench](https://huggingface.co/datasets/Hi-Dolphin/MaritimeBench) into Harbor tasks. Each task is one single-choice question on shipping and maritime operations. The agent writes its answer as `<A>`–`<D>`, and the task is graded the way OpenCompass grades it.

- **Tasks:** 1,888, all of upstream's single `test` split (HF revision [`08839d7`](https://huggingface.co/datasets/Hi-Dolphin/MaritimeBench/tree/08839d787bb0a655806b4edb20f3f0e3ee52ebd5)). 1,392 questions have four options and 496 have three (A–C).
- **Domains:** navigation, marine engineering, electro-technical officer duties, GMDSS and crew training, drawn from Chinese maritime certification exams and textbooks. 1,510 questions are in Chinese and 378 in English; the surrounding prompt is always upstream's Chinese template.
- **Grading:** OpenCompass's `parse_bracketed_answer` takes the first `<A>`/`<B>`/`<C>`/`<D>` in the answer file and compares it to the key by exact match. Reward is 1 or 0; the benchmark score is accuracy, the mean reward.
- **Bench-pool:** `bp-005286` on the [Harbor bench-pool board](https://harbor-index.github.io/bench-pool/#/board).
- **License:** Apache-2.0 (upstream).

The prompt is upstream's, unchanged. The instruction wraps it in two English sentences: one says it is posed as in MaritimeBench, and one asks for the answer in `/app/answer.txt`.

## What is MaritimeBench?

MaritimeBench is Hi-Dolphin's benchmark of professional shipping knowledge. Its 1,888 objective questions follow a three-level taxonomy (subject, sub-subject, exam point) and are sampled evenly across categories from real industry exam banks and textbooks. The reference implementation is the [OpenCompass config](https://github.com/open-compass/opencompass/tree/88cc770542f9074c91aa8bc6b8cac91a3fcbd124/opencompass/configs/datasets/maritimebench). It uses a zero-shot generation prompt with one fixed worked example in the instruction, asks for the option inside angle brackets, and scores accuracy. OpenCompass lists Qwen2.5-32B at 72.99.

## Adapter Features

- **Pinned data.** The adapter downloads `MaritimeBench.jsonl` at HF revision `08839d787bb0a655806b4edb20f3f0e3ee52ebd5` and checks its SHA-256 before generating anything (`--data-file` to use a local copy). Task `maritimebench__NNNN` is row `NNNN` of that file, 0-based, the same index OpenCompass uses.
- **Upstream prompt, verbatim.** The prompt is OpenCompass's template with the question and options filled in. All 1,888 prompts and answer keys were checked against the prompts OpenCompass itself renders at commit `88cc770`, with 0 mismatches (see [Parity](#comparison-with-original-benchmark-parity)).
- **Upstream parser.** `tests/verify.py` holds a copy of `parse_bracketed_answer(text, options='A|B|C|D')` and the exact-match check of `AccEvaluator`. Parsing is case-sensitive and the first bracketed letter wins, as upstream.
- **Separate verifier, no network.** `[verifier] environment_mode = "separate"` with `artifacts = ["/app/answer.txt"]`; the answer key exists only in the verifier image. The agent runs with `network_mode = "no-network"`; allow the model API at run time with `--allow-agent-host api.anthropic.com`.
- **Scored paths.** A missing, empty, unreadable or oversized (> 256 KiB) answer file scores 0, as does text with no bracketed option. `/logs/verifier/result.json` records the parsed prediction, the key and the file status.
- **Oracle.** `solution/solve.sh` writes the key as `<X>`.

## Generated Task Structure

```
maritimebench/
├── maritimebench__0000/
│   ├── task.toml                 # separate verifier, artifact = /app/answer.txt
│   ├── instruction.md            # upstream prompt inside <prompt> … </prompt>
│   ├── environment/
│   │   └── Dockerfile            # python:3.12-slim, workdir /app
│   ├── solution/
│   │   └── solve.sh              # writes the key, e.g. <B>
│   └── tests/
│       ├── Dockerfile            # verifier image
│       ├── test.sh               # runs verify.py, writes /logs/verifier/reward.txt
│       ├── verify.py             # upstream parser + exact match
│       └── task_data.json        # row index and answer key
```

Adapter code:

```
src/maritimebench/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_maritimebench.yaml
├── uv.lock
├── maritimebench_parity_agent.py   # single-call agent used for parity
├── parity/                         # original-side harness (OpenCompass)
│   ├── Dockerfile
│   ├── eval_maritimebench.py
│   ├── render_prompts.py
│   └── collect_results.py
└── src/maritimebench/
    ├── __init__.py
    ├── adapter.py
    ├── main.py
    └── task-template/
```

## Run Evaluation / Harness

Registry (after the dataset is published):

```bash
harbor run -d maritimebench/maritimebench -a claude-code -m anthropic/claude-haiku-5-5 \
  --allow-agent-host api.anthropic.com
```

Local tasks:

```bash
# Oracle (expects 100%)
harbor run -c src/maritimebench/run_maritimebench.yaml

# Any agent on the full set or one task
harbor run -p datasets/maritimebench -a claude-code -m anthropic/claude-haiku-5-5 \
  --allow-agent-host api.anthropic.com
harbor trial start -p datasets/maritimebench/maritimebench__0000 -a claude-code \
  -m anthropic/claude-haiku-5-5 --allow-agent-host api.anthropic.com
```

## Usage: Create Task Directories

```bash
cd src/maritimebench
uv sync
uv run maritimebench --output-dir ../../datasets/maritimebench          # all 1,888 tasks
uv run maritimebench --output-dir ../../datasets/maritimebench-parity --split parity   # 500-question parity subset
uv run maritimebench --output-dir /tmp/mb --limit 20
uv run maritimebench --output-dir /tmp/mb --task-ids maritimebench__0000 maritimebench__1887 --overwrite
uv run maritimebench --output-dir /tmp/mb --data-file /path/to/MaritimeBench.jsonl
```

The download is cached in `~/.cache/harbor-maritimebench/<revision>/`.

## Comparison with Original Benchmark (Parity)

PARITY_SECTION

## Notes & Caveats

- **Three-option questions show `D:None`.** 496 rows have no `D` key. OpenCompass loads the data from ModelScope, where the missing field becomes `None`, and its template formatter writes it as the string `None`, so these prompts end in `D:None`. The adapter reproduces this so the prompt matches upstream exactly. The answer key never points at D for these questions.
- **Chinese prompt, English wrapper.** The instruction text, worked example and format request (answer inside `<>`) are upstream's, in Chinese. The two English sentences around it say where to put the answer. They do not change the requested format.
- **Answer in a file.** OpenCompass parses the model's reply. Harbor grades files, so the agent writes the reply to `/app/answer.txt` and the same parser reads it. Text around the bracketed letter is allowed; only the first `<A>`–`<D>` counts.
- **Case-sensitive.** `<b>` or a bare `B` scores 0, as upstream.

## Installation / Prerequisites

- Docker.
- [uv](https://docs.astral.sh/uv/) and Python ≥ 3.11 for the adapter.
- Harbor CLI (`uv tool install harbor`). Experiments here used Harbor 0.30.0.
- Network access at generation time (Hugging Face) and image build time.
- For the original side of parity: the `parity/` image (about 3 GB; CPU-only PyTorch plus OpenCompass).

## Troubleshooting

- **Agent cannot reach the model.** The agent has no network by default. Pass `--allow-agent-host api.anthropic.com` (or your provider's host).
- **Checksum error at generation.** The HF file changed or the download was cut off. Delete the cache directory and re-run, or pass `--data-file`.

## Citation

```bibtex
@misc{hidolphin2025maritimebench,
  title={MaritimeBench},
  author={{Hi-Dolphin}},
  year={2025},
  howpublished={\url{https://huggingface.co/datasets/Hi-Dolphin/MaritimeBench}},
}
```

## Authors & Contributions

- Adapter: Saiteja Utpala.
- Benchmark: Hi-Dolphin. Questions, answers and the prompt come from the upstream dataset and its OpenCompass config.
