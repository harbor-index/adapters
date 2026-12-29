# Multi-Challenge

## Overview

Multi-Challenge evaluates whether a model can answer the last turn of a realistic multi-turn conversation. Each example is scored by an instance-level yes/no rubric. This adapter turns the 273 conversations from the upstream release into Harbor tasks.

- **Source repository**: [ekwinox117/multi-challenge](https://github.com/ekwinox117/multi-challenge) at `5ccefcca6a39020d66c1383c4e6a809cb07afa33`
- **Paper**: Sirdeshmukh et al., ACL 2025 Findings ([arXiv:2501.17399](https://arxiv.org/abs/2501.17399))
- **Data**: `data/benchmark_questions.jsonl` in that commit (273 rows)
- **License**: the pinned commit has no license file. Do not publish the dataset until the authors name one.
- **Task count**: 273

## What is Multi-Challenge?

Multi-Challenge is a multi-turn conversation benchmark from Scale AI. The model is given a conversation of up to 19 turns and must reply to the final user message. There is no single gold reply. Human raters wrote a binary question about the reply, and a model passes when a judge answers that question with YES.

The four axes are instruction retention, inference memory, reliable versioned editing, and self-coherence. In this release the counts are 69, 113, 41, and 50.

## Adapter Features

- One Harbor task per `QUESTION_ID`.
- The agent sees the conversation as a transcript and writes its reply to `/workspace/response.txt`.
- The verifier runs in its own image (`environment_mode = "separate"`). Harbor copies `/workspace/response.txt` into that image. The judge package is not installed in the agent image.
- The verifier uses the upstream judge prompt, `gpt-4o-2024-08-06`, temperature 0, and a structured YES/NO verdict. Reward is 1 when the verdict equals `PASS_CRITERIA` (YES on every row) and 0 otherwise.
- A Harbor job mean is a micro-average over tasks. Upstream `overall_score` is the unweighted mean of the four axis accuracies. Parity must compare those the same way on both sides, and should also report the four axis scores. `run_multi-challenge.yaml` sets `n_attempts: 1`. Upstream treats several attempts as a pass if any attempt passes. Harbor `n_attempts` greater than 1 averages trials instead, so it needs a different reducer.
- `--split parity` regenerates a fixed 27-task subset: 10% of each axis, seed `20260323`, at least one task per axis.
- The oracle checks every published reply in `data/final_model_responses`, strongest model first. It keeps the first reply that does not use a quoted word the rubric forbids and does include a quoted phrase the rubric requires. Curly quotes and punctuation at the end of a quote are ignored, and a "begin with" quote has to start the reply. If none qualify, it uses a rubric-directed reply. The files do not say whether the judge accepted a reply, so this is not a judge pass.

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
        ├── Dockerfile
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
uvx --from harbor==0.31.0 harbor run -c src/multi-challenge/run_multi-challenge.yaml
```

A generated directory can be run directly:

```bash
uvx --from harbor==0.31.0 harbor run -p datasets/multi-challenge -a oracle
```

One task:

```bash
uvx --from harbor==0.31.0 harbor trial start -p datasets/multi-challenge/multi-challenge-<question_id> -a oracle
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
uvx --from harbor==0.31.0 harbor run -p datasets/multi-challenge-parity -a <agent> -m "<model>"
```

The original side is not Harbor-compatible yet. Fork [ekwinox117/multi-challenge](https://github.com/ekwinox117/multi-challenge) and grade the same transcript prompt with the same model before comparing scores.

## Notes & Caveats

- The agent instruction adds an output path (`/workspace/response.txt`) and shows the history as a transcript (`role` on its own line, then the turn). Upstream sends the history as chat messages. That change is larger for instruction retention and self-coherence than for the other axes. Parity has to use this same transcript on both sides. A chat-message baseline is not part of this adapter.
- `difficulty = "hard"` is this adapter's label. Upstream does not ship a difficulty field.
- The rubric stays in `tests/ground_truth.json`. It is not written into `instruction.md`.
- A missing ground-truth file, a missing API key, a judge error, or an empty verdict exits non-zero and does not write `/logs/verifier/reward.txt`. Harbor 0.31.0 leaves that trial out of the mean. Harbor 0.23.0 counted it as 0. Use 0.31.0. A missing, empty, or oversized reply (over 1,000,000 bytes) is a real miss and scores 0. Replies are truncated only past 100,000 characters. The longest published reply is 19,111 characters. `test.sh` deletes any reward file before grading.
- Upstream scores a failed judge call as axis `NA`, which adds a zero to the four-axis average. Rerun those tasks before comparing scores.
- The parity subset has 11, 7, 5, and 4 tasks per axis. One versioned-editing task moves that axis, and the overall score, by 6.25 points. One inference-memory task moves the overall score by about 2.3 points. Report the spread of the three runs with that in mind.
- OpenAI lists `gpt-4o-2024-08-06` for shutdown on 14 Jan 2027. The pinned judge is that model. The current Scale leaderboard uses Gemini 2.5 Pro, and the Hugging Face refresh `ScaleAI/MultiChallenge` at `670fd81` drops 7 of these 273 tasks and rewrites 47 rubrics. That refresh is CC-BY-4.0. This adapter still pins the 273-row GitHub release until the maintainers choose.
- Upstream `Evaluator` passes `max_tokens=4096` into `OpenAIModel`, whose constructor does not accept that argument. Grading uses `OpenAIModel.generate`, which sets the model, temperature 0, and the structured verdict. This adapter follows that generate call.
- The judge prompt is filled by splitting the two template placeholders. The text matches `str.format` when the reply and rubric contain no braces, and it still grades replies that contain braces.
- Published replies are not labeled as accepted. They have not been confirmed at reward 1.0 against the judge.
- The pinned commit has no license file.
- This adapter pins the 273-row GitHub release, not the later Hugging Face refresh.

## Installation / Prerequisites

```bash
cd src/multi-challenge
uv sync
```

The agent image is Python only. The verifier image installs `openai==1.68.2` and `pydantic==2.10.6`. Export `OPENAI_API_KEY` before an oracle or agent run. Harbor itself is installed separately, for example `uv tool install harbor`.

## Troubleshooting

- `Could not download Multi-Challenge`: pass `--data-file` pointing at `benchmark_questions.jsonl` from the pinned commit.
- Judge errors about `OPENAI_API_KEY`: export the key in the environment Harbor passes into the verifier. The run config already forwards it.
- Oracle reward stays below 1: the published reply may have failed the original judge. `ground_truth.json` records `oracle_source`. Inspect `/logs/verifier/grading_details.json`.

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
