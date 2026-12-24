# Multi-Challenge

## Overview

Multi-Challenge evaluates whether a model can answer the last turn of a realistic multi-turn conversation. Each example is scored by an instance-level yes/no rubric. This adapter turns the 273 conversations from the upstream release into Harbor tasks.

- **Source repository**: [ekwinox117/multi-challenge](https://github.com/ekwinox117/multi-challenge) at `5ccefcca6a39020d66c1383c4e6a809cb07afa33`
- **Paper**: Sirdeshmukh et al., ACL 2025 Findings ([arXiv:2501.17399](https://arxiv.org/abs/2501.17399))
- **Data**: `data/benchmark_questions.jsonl` in that commit (273 rows)
- **License**: see the upstream repository
- **Task count**: 273

## What is Multi-Challenge?

Multi-Challenge is a multi-turn conversation benchmark from Scale AI. The model is given a conversation of up to 19 turns and must reply to the final user message. There is no single gold reply. Human raters wrote a binary question about the reply, and a model passes when a judge answers that question with YES.

The four axes are instruction retention, inference memory, reliable versioned editing, and self-coherence. In this release the counts are 69, 113, 41, and 50.

## Adapter Features

- One Harbor task per `QUESTION_ID`.
- The agent sees the conversation as a transcript and writes its reply to `/workspace/response.txt`.
- The verifier uses the upstream judge prompt, `gpt-4o-2024-08-06`, temperature 0, and a structured YES/NO verdict. Reward is 1 when the verdict equals `PASS_CRITERIA` (YES on every row) and 0 otherwise.
- With one attempt, the mean reward is the upstream overall accuracy. Upstream `--attempts` greater than 1 counts a task as passed if any attempt passes; keep attempts at 1 on both sides unless that aggregation is matched explicitly.
- `--split parity` regenerates a fixed 27-task subset: 10% of each axis, seed `20260323`, at least one task per axis.
- The oracle writes a rubric-directed reply. The upstream data has no reference replies.

## Generated Task Structure

```
multi-challenge/
└── multi-challenge-<question_id>/
    ├── task.toml
    ├── instruction.md
    ├── environment/
    │   └── Dockerfile
    ├── solution/
    │   └── solve.sh
    └── tests/
        ├── test.sh
        ├── judge.py
        └── ground_truth.json
```

Adapter directory layout:

```
src/multi-challenge/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── run_multi-challenge.yaml
├── pyproject.toml
└── src/multi_challenge/
    ├── adapter.py
    ├── data.py
    ├── main.py
    ├── oracle.py
    └── task-template/
```

## Run Evaluation / Harness

Oracle check, after tasks have been generated and `OPENAI_API_KEY` is set for the judge:

```bash
uvx --from harbor==0.23.0 harbor run -c src/multi-challenge/run_multi-challenge.yaml
```

A generated directory can be run directly:

```bash
uvx --from harbor==0.23.0 harbor run -p datasets/multi-challenge -a oracle
```

One task:

```bash
uvx --from harbor==0.23.0 harbor trial start -p datasets/multi-challenge/multi-challenge-<question_id> -a oracle
```

## Usage: Create Task Directories

```bash
cd src/multi-challenge
uv run multi-challenge --output-dir ../../datasets/multi-challenge
uv run multi-challenge --split parity --output-dir ../../datasets/multi-challenge-parity
uv run multi-challenge --limit 5 --overwrite --output-dir ../../datasets/multi-challenge
```

The loader caches the pinned jsonl at `~/.cache/harbor-adapters/multi-challenge/`. Pass `--data-file` to use a local copy.

## Comparison with Original Benchmark (Parity)

Parity has not been run. The table is the plan to confirm before any API spend. The subset is `--split parity` (27 of 273 tasks, stratified by axis, seed `20260323`). Run the same transcript prompt, the same agent and model, temperature and turn limits, and the same `gpt-4o-2024-08-06` judge on both sides. Use one attempt per task. Three runs per side. Estimated cost about $40 with a low-cost chat model plus the judge; replace this after the team confirms the model.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
| ----- | ----- | ------ | -------------- | ------------ | -------------------- | ------------------ |
| pending | pending | accuracy | 3 | 27 | pending | pending |

```bash
cd src/multi-challenge
uv run multi-challenge --split parity --output-dir ../../datasets/multi-challenge-parity
cd ../..
export OPENAI_API_KEY="your_openai_api_key"
uvx --from harbor==0.23.0 harbor run -p datasets/multi-challenge-parity -a <agent> -m "<model>"
```

The original side is not Harbor-compatible yet. Fork [ekwinox117/multi-challenge](https://github.com/ekwinox117/multi-challenge) and grade the same transcript prompt with the same model before comparing scores.

## Notes & Caveats

- The agent instruction adds an output path (`/workspace/response.txt`) and shows the history as a transcript. The upstream code sends the history as chat messages. Apply the same transcript prompt on the original side during parity.
- The rubric stays in `tests/ground_truth.json`. It is not written into `instruction.md`.
- Judge failures (missing API key, request error, empty verdict) exit non-zero and do not write a reward, so they are verifier errors. A missing or empty reply is a real miss and scores 0.
- Upstream `Evaluator` passes `max_tokens=4096` into `OpenAIModel`, whose constructor does not accept that argument. Grading uses `OpenAIModel.generate`, which sets the model, temperature 0, and the structured verdict. This adapter follows that generate call.
- The judge prompt is filled by splitting the two template placeholders. The text matches `str.format` when the reply and rubric contain no braces, and it still grades replies that contain braces.
- Oracle replies are built from the rubric because the benchmark ships none. They are not yet confirmed at reward 1.0 against the judge.
- This adapter pins the 273-row GitHub release, not the later Hugging Face refresh.

## Installation / Prerequisites

```bash
cd src/multi-challenge
uv sync
```

The task image installs `openai` and `pydantic` for the judge. Export `OPENAI_API_KEY` before an oracle or agent run. Harbor itself is installed separately, for example `uv tool install harbor`.

## Troubleshooting

- `Could not download Multi-Challenge`: pass `--data-file` pointing at `benchmark_questions.jsonl` from the pinned commit.
- Judge errors about `OPENAI_API_KEY`: export the key in the environment Harbor passes into the verifier. The run config already forwards it.
- Oracle reward stays below 1: the reply text is rubric-directed, not a checked gold answer. Inspect `/logs/verifier/grading_details.json` and adjust `oracle.py` for that question.

## Citation

```bibtex
@article{sirdeshmukh2025multichallenge,
  title={MultiChallenge: A Realistic Multi-Turn Conversation Evaluation Benchmark Challenging to Frontier LLMs},
  author={Sirdeshmukh, Ved and Deshpande, Kaustubh and Mols, Johannes and Jin, Lifeng and Cardona, Ed-Yeremai and Lee, Dean and Kritz, Jeremy and Primack, Willow and Yue, Summer and Xing, Chen},
  journal={Findings of the Association for Computational Linguistics: ACL 2025},
  year={2025},
  url={https://arxiv.org/abs/2501.17399}
}
```

## Authors & Contributions

Benchmark authors: Ved Sirdeshmukh, Kaustubh Deshpande, Johannes Mols, Lifeng Jin, Ed-Yeremai Cardona, Dean Lee, Jeremy Kritz, Willow Primack, Summer Yue, and Chen Xing.

Harbor adapter: Manan Dey (manandey1@gmail.com).
