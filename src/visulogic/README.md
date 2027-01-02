# VisuLogic → Harbor Adapter

## Overview

VisuLogic tests visual reasoning with 1,000 logic puzzles. Each one is an image with a multiple-choice question and the options A to D. This adapter turns all 1,000 into Harbor tasks.

- **Code:** [VisuLogic-Benchmark/VisuLogic-Eval](https://github.com/VisuLogic-Benchmark/VisuLogic-Eval/tree/00fba6ddafdc0d6805a4b9455c8df36502aeda2a) at commit `00fba6ddafdc0d6805a4b9455c8df36502aeda2a` (Apache-2.0).
- **Data:** [VisuLogic/VisuLogic](https://huggingface.co/datasets/VisuLogic/VisuLogic) at revision `3e483f8cca0bc766ecc5f70299f2b8a34b5035ca` (Apache-2.0).
- **Size:** 1,000 tasks, one per question. Nothing is left out.
- **Categories:** quantitative reasoning 353, spatial 231, positional 136, other 108, stylistic 90, attribute 82.
- **Names:** `visulogic/visulogic__00012`, where `00012` is upstream's `id`.
- **Reward:** 1 if the chosen option is the reference answer, otherwise 0. The mean reward is VisuLogic's accuracy.
- **Main change:** upstream sends the image and the question in one chat message and grades the reply. Here the image is a file that the agent opens, and the agent writes its answer to a file.

## What is VisuLogic?

VisuLogic ([Xu et al., ICLR 2026](https://arxiv.org/abs/2504.15279)) has questions that are hard to solve from a text description of the image, so that a model has to reason about the picture itself. The questions come from public online sources and are sorted into six categories by the reasoning they need. The metric is accuracy, overall and per category.

In the paper, people score 51.4%, random guessing 24.9%, and the best model without extra training 28.1% (Doubao-1.5-Vision-Pro-32k). Newer models do better. The highest published score we found is 47.4%, for [Seed2.0 Pro](https://arxiv.org/pdf/2607.00248).

## Adapter Features

- **Data:** the two data files are downloaded from the pinned revision, checked by SHA-256 and cached in `~/.cache/harbor-visulogic/`. `--data-dir` uses local copies, with the same check.
- **Prompt:** the question, followed by upstream's chain-of-thought prompt word for word. Around it, the instruction only says where the image is and where to save the answer.
- **Grading:** `tests/verify.py` treats `/app/answer.txt` as the model's reply and takes the option out of it in upstream's three steps. The third step asks a model and needs an API key, but only for answers that don't follow the requested format (see [The judge](#the-judge)). `tests/upstream_extract.py` is a copy of upstream's code for this.
- **Two containers per task:** the agent's container has the image and nothing else. Grading runs in a container of its own, which only receives `/app/answer.txt`.
- **No internet for the agent:** the reference answers are public, so `task.toml` sets `network_mode = "no-network"` while the agent works. Harbor still lets the agent reach its model's API.
- **Oracle:** `solution/solve.sh` writes the reference answer in the format the prompt asks for.

## Generated Task Structure

```
visulogic/
└── visulogic__00012/
    ├── task.toml
    ├── instruction.md
    ├── environment/
    │   ├── Dockerfile
    │   └── visulogic__00012/
    │       └── image.png           # or image.jpg
    ├── solution/
    │   └── solve.sh
    └── tests/
        ├── Dockerfile              # the verifier's container
        ├── LICENSE-VisuLogic-Eval
        ├── test.sh
        ├── upstream_extract.py     # upstream's extraction rules and judge prompt
        ├── verify.py               # writes reward.txt and result.json
        └── visulogic__00012/
            └── task_data.json      # the reference answer
```

The adapter itself:

```
src/visulogic/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_visulogic.yaml
├── uv.lock
└── src/visulogic/
    ├── __init__.py
    ├── adapter.py
    ├── main.py
    └── task-template/
```

## Run Evaluation / Harness

### Running with Datasets Registry

Once the dataset is published:

```bash
harbor run -d visulogic/visulogic -a <agent> -m <model>
```

It is not in the registry yet. Until then, generate the tasks (see Usage) and run them from disk.

### Using Job Configurations

From the repository root:

```bash
# Oracle on all 1,000 tasks
harbor run -c src/visulogic/run_visulogic.yaml

# An agent and a model of your choice
export OPENAI_API_KEY=...    # for the judge, see Notes & Caveats
harbor run -p datasets/visulogic -a <agent> -m <model>
```

Before a run starts, Harbor asks whether the tasks may read `OPENAI_API_KEY` and `OPENAI_BASE_URL` from your environment. `-y` answers yes. The oracle needs neither.

### Running Individual Trial

```bash
harbor trial start -p datasets/visulogic/visulogic__00012 -a <agent> -m <model>
```

## Usage: Create Task Directories

```bash
cd src/visulogic
uv run visulogic    # writes to datasets/visulogic in the repository root
```

| Flag | Meaning |
|------|---------|
| `--output-dir DIR` | Write the tasks to another directory |
| `--limit N` | Generate only the first N tasks |
| `--task-ids ID ...` | Generate only these tasks, for example `00012` or `visulogic__00012` |
| `--overwrite` | Replace tasks that already exist. Without it they are kept |
| `--data-dir DIR` | Use `data.jsonl` and `images.zip` from this directory instead of downloading them |

## Comparison with Original Benchmark (Parity)

**Parity has not been run yet.** The agent, the model and the number of runs will be agreed with the Harbor team first.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
|-------|-------|--------|----------------|--------------|----------------------|--------------------|
| pending | pending | Accuracy (%) | pending | 1,000 | pending | pending |

Upstream has no agent: it sends one chat request per question. Its evaluator needs four one-line fixes before it runs (see Notes & Caveats). The judge model is an option there too, so both sides can use the same one. The scripts for both sides will be added together with the results. The Harbor side is:

```bash
harbor run -c src/visulogic/run_visulogic.yaml -a <agent> -m <model>
```

Checked so far:

- **Oracle:** 1,000 of 1,000 tasks have reward 1.0, without exceptions (Harbor 0.32.0, Docker).
- **Same scores as upstream:** upstream's evaluator, with the four fixes, ran on all 1,000 questions against a local stand-in for the model and the judge. `verify.py` gave each of the 1,000 replies the same score.
- **Wrong answers:** a wrong letter, a missing file, an agent that does nothing and one that writes its own reward file all score 0.
- **Judge:** tested through Harbor with a local stand-in: with a key, without one, and with the key added afterwards. No real model has been asked yet.
- **Standard agent:** Claude Code 2.1.358 installs in a task's container and reaches its model's API while the rest of the internet is blocked. This used an invalid key, so no model has answered a question yet.

## Notes & Caveats

### The judge

Upstream takes the option from a reply in three steps. It looks for `\boxed{...}`, then for phrases such as "Answer: C". If both find no option, it asks a model which option the reply chose. The adapter does the same and sends the same messages.

- **When it is needed:** never for an answer in the requested format, and so not for the oracle. An answer such as "I choose option C because the shapes rotate" needs it.
- **Key:** Harbor passes `OPENAI_API_KEY` from your environment to the verifier, and `OPENAI_BASE_URL` if you use another OpenAI-compatible API. Set the key before you run an agent.
- **Without a key:** an answer that needs the judge is not graded. The verifier fails with a message, writes no reward, and Harbor reports an exception. The same happens if the API fails four times in a row. This command grades the trials again without running the agent:

  ```bash
  harbor job regrade <job directory> -p datasets/visulogic
  ```
- **Model:** upstream uses `gpt-4o-mini`, which [OpenAI shuts down](https://developers.openai.com/api/docs/deprecations) on January 14, 2027. The adapter uses the replacement that OpenAI names, `gpt-6-luna`. `--ve JUDGE_MODEL=<model>` selects another one.

### Other differences from upstream

- **Answers in a file.** White space around the answer is ignored, and an empty file scores 0 without asking the judge. `\boxed` is also recognised if a shell turned its `\b` into a backspace character, which `echo` in `sh` does.
- **Prompt.** The adapter uses the chain-of-thought prompt because the paper's main results (Table 1) use it. Upstream's script has a shorter prompt as its default, which the paper reports separately.

### Problems in the released evaluator

At the pinned commit, upstream's `evaluation/eval_model.py` stops before it prints a score. We ran it and found these causes:

1. The judge's API key is read from a misspelled attribute, `judege_api_key`.
2. The reference is read from `answer`, but the data calls it `label`.
3. `get_model_name()` is called and not defined.
4. The API wrappers save each image as JPEG. That fails for 760 of the 1,000 images, which have transparency or a palette, and the error text is then graded as the model's reply.

None of this affects the adapter, which only copies the extraction rules and the judge's messages.

### Images

- The images are the released files, byte for byte. 67 of them are JPEGs with a `.png` name, and the adapter names those `image.jpg`.
- In `00040` and `00518` the letters A to D are drawn on a transparent background. In an image viewer that ignores transparency they are black on black.
- The agent has to be able to look at an image file. A text-only agent can only guess.

### Limits

- The offline setting needs an environment that can change its network rules during a run. We used Docker. Harbor also supports this on Daytona, E2B and Modal, which we did not test. If yours can't do it, see Troubleshooting.
- VisuLogic has no difficulty rating per question, so every task is marked `hard`.
- We did not solve the questions again to check upstream's reference answers.

## Installation / Prerequisites

- [Harbor](https://github.com/harbor-framework/harbor): `uv tool install harbor`. The adapter was tested with 0.32.0.
- Docker, or another environment that can cut off the network while the agent runs.
- An OpenAI API key for the judge. The oracle doesn't need one.
- `uv` and Python 3.11 or newer to generate the tasks. The adapter has no other dependencies.
- A 36 MB download from Hugging Face the first time the tasks are generated.

## Troubleshooting

- **`SHA-256 is ..., expected ...`:** a data file is damaged or from another revision. Delete it and run again.
- **`RewardFileNotFoundError`:** if `verifier/test-stdout.txt` in the trial's directory says `Not graded`, the answer needs the judge and no key is set. See [The judge](#the-judge).
- **Reward 0 for an answer that looks right:** see `verifier/result.json` in the trial's directory. `extracted` is the option that was found, and `step` says how: `box` and `lang` are upstream's two rules, and `judge` is the model. `no-answer` means that the file is missing, empty or too large.
- **The environment can't change its network rules:** use Docker, or let the agent use the internet by changing the generated tasks. The agent could then look up the published answers.

  ```bash
  sed -i 's/^network_mode = "no-network"$/network_mode = "public"/' datasets/visulogic/*/task.toml
  ```
- **Docker can't create another network:** every running trial needs its own, and Docker's default settings allow about 30. Run fewer trials at a time with `-n`, or set `default-address-pools` in Docker's `daemon.json`.

## Citation

```bibtex
@article{xu2025visulogic,
  title={VisuLogic: A Benchmark for Evaluating Visual Reasoning in Multi-modal Large Language Models},
  author={Xu, Weiye and Wang, Jiahao and Wang, Weiyun and Chen, Zhe and Zhou, Wengang and Yang, Aijun and Lu, Lewei and Li, Houqiang and Wang, Xiaohua and Zhu, Xizhou and Wang, Wenhai and Dai, Jifeng and Zhu, Jinguo},
  journal={arXiv preprint arXiv:2504.15279},
  year={2025},
  url={https://arxiv.org/abs/2504.15279}
}
```

## Authors & Contributions

This adapter is developed and maintained by [sankalpjajee](https://github.com/sankalpjajee).

Issues and pull requests are welcome in the [adapters repository](https://github.com/harbor-index/adapters).
