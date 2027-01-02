# ZeroBench → Harbor Adapter

## Overview

ZeroBench is a set of 100 very hard visual reasoning questions. Each one has one or more images and a short answer that has to match exactly. This adapter turns them into Harbor tasks.

- **Code:** [jonathan-roberts1/zerobench](https://github.com/jonathan-roberts1/zerobench/tree/0debbe43deddfe54f9965a6fdfd4f70a20d8ab62) at commit `0debbe43deddfe54f9965a6fdfd4f70a20d8ab62` (MIT).
- **Data:** [jonathan-roberts1/zerobench](https://huggingface.co/datasets/jonathan-roberts1/zerobench) at revision `8fcdfd9138c802cac52b774b36946e70f738f500`. The dataset is gated and states no license.
- **Size:** 100 tasks, one per main question. The 334 easier subquestions are a separate split, `--split zerobench_subquestions`. Nothing is left out of either.
- **Names:** `zerobench/zerobench__12` for main question `12`, `zerobench/zerobench__12_3` for subquestion `12_3`. The numbers are upstream's `question_id`.
- **Reward:** 1 if the answer matches the reference, otherwise 0.
- **Main change:** upstream sends the images and the question in one chat message and grades the reply. Here the images are files that the agent opens, and the agent writes its answer to a file.

> [!IMPORTANT]
> ZeroBench's terms ask people not to share its answers publicly and not to train on its questions. The generated tasks contain both, so keep them private.

## What is ZeroBench?

ZeroBench ([Roberts et al., ICML 2026](https://arxiv.org/abs/2502.09696)) was made to stay difficult for longer than other visual benchmarks. Its questions were written by hand and kept only if the best models of the time could not answer them. When it came out, every model scored 0% with one try per question. On the [official leaderboard](https://zerobench.github.io/), the best model now reaches 43.2% pass@1, 52% pass@5 and 35% pass^5 (GPT-6 Astra).

The metrics use five samples per question:

- **pass@1:** the mean score of a single sample.
- **pass@5:** the share of questions answered correctly at least once.
- **pass^5:** the share of questions answered correctly all five times.

## Adapter Features

- **Data:** the split's file is downloaded from the pinned revision with your Hugging Face login and checked by SHA-256. `--data-dir` uses a local copy, with the same check.
- **Prompt:** the question, followed by upstream's instruction word for word. Around it, the task only says where the images are and where to save the answer.
- **Images:** the dataset's image files, unchanged and in upstream's order, as `/app/image_1.png`, `/app/image_2.jpg` and so on.
- **Grading:** `tests/verify.py` treats `/app/answer.txt` as the model's reply and grades it with the code from upstream's README.
- **Two containers per task:** the agent's container has the images and nothing else. Grading runs in a container of its own, which only receives `/app/answer.txt`.
- **No internet for the agent:** `task.toml` sets `network_mode = "no-network"` while the agent works, so it can't look anything up. Harbor still lets it reach its model's API.
- **Oracle:** `solution/solve.sh` writes the reference answer in curly braces.

## Generated Task Structure

```
zerobench/
└── zerobench__12/
    ├── task.toml
    ├── instruction.md
    ├── environment/
    │   ├── Dockerfile
    │   └── zerobench__12/
    │       └── image_1.png         # one file per image
    ├── solution/
    │   └── solve.sh
    └── tests/
        ├── Dockerfile              # the verifier's container
        ├── LICENSE-ZeroBench
        ├── test.sh
        ├── verify.py               # writes reward.txt and result.json
        └── zerobench__12/
            └── task_data.json      # the reference answer
```

The adapter itself:

```
src/zerobench/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_zerobench.yaml
├── uv.lock
└── src/zerobench/
    ├── __init__.py
    ├── adapter.py
    ├── main.py
    └── task-template/
```

## Run Evaluation / Harness

### Running with Datasets Registry

ZeroBench is not in the registry. Publishing the tasks there would share the answers, so it needs the authors' permission first (see Notes & Caveats). Until then, generate the tasks yourself (see Usage) and run them from disk.

### Using Job Configurations

From the repository root:

```bash
# Oracle on the 100 main questions
harbor run -c src/zerobench/run_zerobench.yaml

# An agent and a model of your choice, with five samples per question as upstream does
harbor run -p datasets/zerobench -a <agent> -m <model> -k 5
```

With five samples, Harbor's `Mean` is ZeroBench's pass@1 and Harbor's `Pass@5` is ZeroBench's pass@5. Harbor does not compute pass^5. This prints how many questions were solved in all five samples:

```bash
python3 - jobs/<job-name>/result.json <<'EOF'
import collections, json, sys

for name, stats in json.load(open(sys.argv[1]))["stats"]["evals"].items():
    solved = collections.Counter(
        trial.rsplit("__", 1)[0]
        for trial in stats["reward_stats"]["reward"].get("1.0", [])
    )
    print(name, "pass^5:", sum(count == 5 for count in solved.values()), "questions")
EOF
```

### Running Individual Trial

```bash
harbor trial start -p datasets/zerobench/zerobench__12 -a <agent> -m <model>
```

## Usage: Create Task Directories

1. Log in to Hugging Face and accept the terms on the [dataset page](https://huggingface.co/datasets/jonathan-roberts1/zerobench). Access is granted right away.
2. Set `HF_TOKEN` to a token of that account, or run `hf auth login`.
3. Generate the tasks:

```bash
cd src/zerobench
uv run zerobench                                   # 100 tasks in datasets/zerobench
uv run zerobench --split zerobench_subquestions    # 334 tasks in datasets/zerobench_subquestions
```

| Flag | Meaning |
|------|---------|
| `--split NAME` | `zerobench` (default) or `zerobench_subquestions` |
| `--output-dir DIR` | Write the tasks to another directory |
| `--limit N` | Generate only the first N tasks |
| `--task-ids ID ...` | Generate only these tasks, for example `12` or `zerobench__12` |
| `--overwrite` | Replace tasks that already exist. Without it they are kept |
| `--data-dir DIR` | Use a local copy of the dataset, for example from `hf download` with `--local-dir`, instead of downloading it |

## Comparison with Original Benchmark (Parity)

**Parity has not been run yet.** The agent, the model and the number of runs will be agreed with the Harbor team first.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
|-------|-------|--------|----------------|--------------|----------------------|--------------------|
| pending | pending | pass@1 (%) | pending | 100 | pending | pending |

Upstream has no agent and no evaluation script. Its README has a code example that builds the prompt and grades the reply, and the model call is left to the user. The script for that side will be added together with the results. The Harbor side is:

```bash
harbor run -p datasets/zerobench -a <agent> -m <model> -k 5
```

Checked so far:

- **Oracle:** all 100 main questions and all 334 subquestions have reward 1.0, without exceptions (Harbor 0.32.0, Docker).
- **Same data:** the question, prompt, images and answer of every generated task match the dataset.
- **Same scores as upstream:** `verify.py` and the code in upstream's README agree on 400,000 random replies.
- **Wrong answers:** a wrong answer, a missing file and an agent that writes its own reward file all score 0.

## Notes & Caveats

### Keep the generated tasks private

The dataset's terms say: "please do not post, repost, redistribute, or disclose ZeroBench answers publicly, and please do not use any part of ZeroBench for training." The usual last step for an adapter, a pull request with the generated tasks to a public repository, would do exactly that. It needs the authors' permission or a private place for the tasks. This repository has only code: no question, image or answer.

ZeroBench marks its data with a canary string so that it can be filtered out of training data. The adapter puts it next to the answer in each task's `task_data.json`. It is not in the template files, because this repository doesn't allow canary strings there.

### Grading

- **Format counts.** As upstream, the grader compares the text in the last pair of curly braces with the reference, character by character and ignoring case. `{ 11.90 }`, `{$11.90}` and `11.90` without braces are all wrong if the reference is `11.90`.
- **A newer protocol is not public.** In August 2026, ZeroBench changed its evaluation protocol, which corrected 0.71% of its gradings. No code for it has been released. The adapter uses the published code, so its scores can differ slightly from the leaderboard.
- **Special cases.** A missing answer file, a link in its place and a file over 256 KiB score 0.

### Differences from upstream

- Upstream sets a temperature and other sampling options per model. An agent uses its own settings.
- Upstream's results use the images at full resolution. Some agents shrink large images when they open them. Of the 108 images in the main questions, 73 are more than 1,568 pixels wide or high, and the largest has 5,559 × 4,070 pixels.

### Limits

- The offline setting needs an environment that can change its network rules during a run. We used Docker. Harbor also supports this on Daytona, E2B and Modal, which we did not test. If yours can't do it, see Troubleshooting.
- The agent has to be able to look at an image file. A text-only agent can only guess.
- ZeroBench has no difficulty rating per question, so every task is marked `hard`.

## Installation / Prerequisites

- [Harbor](https://github.com/harbor-framework/harbor): `uv tool install harbor`. The adapter was tested with 0.32.0.
- Docker, or another environment that can cut off the network while the agent runs.
- `uv` and Python 3.11 or newer to generate the tasks. `uv run` installs the two packages that the adapter needs, `huggingface-hub` and `pyarrow`.
- A Hugging Face account that has accepted ZeroBench's terms.
- A 95 MB download per split.

## Troubleshooting

- **`ZeroBench is a gated dataset and this account has no access to it yet`:** follow the two steps in the message. The token has to belong to the account that accepted the terms.
- **`SHA-256 is ..., expected ...`:** the data file is damaged or from another revision. Delete it and download it again.
- **Reward 0 for an answer that looks right:** see `verifier/result.json` in the trial's directory. `extracted` is the text that was compared with `reference`.
- **The environment can't change its network rules:** use Docker, or let the agent use the internet by changing the generated tasks. The agent could then look things up, which upstream's models could not.

  ```bash
  sed -i 's/^network_mode = "no-network"$/network_mode = "public"/' datasets/zerobench/*/task.toml
  ```
- **Docker can't create another network:** every running trial needs its own, and Docker's default settings allow about 30. Run fewer trials at a time with `-n`, or set `default-address-pools` in Docker's `daemon.json`.

## Citation

```bibtex
@article{roberts2025zerobench,
  title={ZeroBench: An Impossible Visual Benchmark for Contemporary Large Multimodal Models},
  author={Roberts, Jonathan and Taesiri, Mohammad Reza and Sharma, Ansh and Gupta, Akash and Roberts, Samuel and Croitoru, Ioana and Bogolin, Simion-Vlad and Tang, Jialu and Langer, Florian and Raina, Vyas and others},
  journal={arXiv preprint arXiv:2502.09696},
  year={2025}
}
```

## Authors & Contributions

This adapter is developed and maintained by [sankalpjajee](https://github.com/sankalpjajee).

Issues and pull requests are welcome in the [adapters repository](https://github.com/harbor-index/adapters).
