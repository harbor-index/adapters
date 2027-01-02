# MindEdit-Bench for Harbor

> Live model results and registry publication are pending.

## Overview

This adapter converts all **1,003 multiple-choice questions** in MindEdit-Bench into independent Harbor tasks. Each task presents three photographs in their original order. The agent writes one option letter to `/app/answer.txt`. The reward is 1 for the reference choice and 0 otherwise.

[Adapter source](https://github.com/KeyuZHU19/adapters/tree/1687c00a30b7884f95653ce6579c58ac8dc17e5f/src/mindedit-bench) · [Pinned dataset](https://huggingface.co/datasets/ZODAOfficial/MindEdit-Bench/tree/d7ed49836c5f1d4c80b92ec5ed145ca1721451b9) · [Adapter PR #181](https://github.com/harbor-index/adapters/pull/181)

## What is MindEdit-Bench?

[MindEdit-Bench](https://arxiv.org/abs/2607.00491) asks a vision-language model to reason about objects across camera views and predict what would change after an imagined edit. For example, `L1_0001` identifies four objects across three photos of a room. The model must choose both the closest pair and the interval containing their surface-to-surface distance.

| Category | Full release | Parity sample |
| --- | ---: | ---: |
| L1 · Cross-view object relationships | 135 | 13 |
| L2 · Camera motion | 180 | 18 |
| L3a · Single-view perspective transformation | 167 | 17 |
| L3b · Cross-view perspective transformation | 175 | 17 |
| L4 · Single-view spatial editing | 177 | 18 |
| L5 · Cross-view visibility | 169 | 17 |
| **Total** | **1,003** | **100** |

## Adapter Features

- The converter verifies the SHA-256 digest of each Parquet file. It copies the JPEG bytes, question and options without resizing, shuffling or relabeling them.
- `mindedit_bench.agent:MindEditAgent` follows the answer-only system prompt in [Appendix E](https://arxiv.org/html/2607.00491v1#A5). It sends all three images at automatic detail, then the question and options, in a single turn with no tools. Temperature is 0 and the output limit is 2,048 tokens.
- Write a single uppercase option letter, for example `C`. The pinned release contains 8 to 24 choices per question, with labels starting at A and extending as far as X. The verifier also accepts `(C)`, `[C]` or `Answer: C` on the final nonempty line. Two standalone answers on separate lines receive zero, even if the last letter is correct.

## Generated Task Structure

Source ID `L1_0001` becomes `mindedit-bench/l1-0001`. The original ID remains in `task.toml`.

```text
l1-0001/
├── task.toml
├── instruction.md
├── environment/
│   ├── Dockerfile
│   ├── docker-compose.yaml
│   ├── question.txt
│   └── view1.jpg, view2.jpg, view3.jpg
├── solution/solve.sh
└── tests/
    ├── expected.txt
    ├── grade.py
    └── test.sh
```

Inside the task, `/app/question.txt` contains the choices in source order. The labels in the question refer to the matching files `/app/view1.jpg` through `/app/view3.jpg`. The verifier writes `/logs/verifier/reward.txt`.

The agent runs as a non-root user in a container with networking disabled. Harbor transfers only `/app/answer.txt` to a separate verifier. The reference and grading code stay outside the agent image.

## Run Evaluation / Harness

Registry publication is pending. To run one local task, start in `src/mindedit-bench` with Docker running. The generator downloads the pinned source files. The Oracle writes the reference answer without calling a model.

```bash
uv sync --locked --extra parity
source .venv/bin/activate
mindedit-bench --task-ids L1_0001 --output-dir datasets/smoke
harbor run -p datasets/smoke -a oracle -n 1
```

Expect reward `1`. After generating the full dataset below, run `harbor run -c run_mindedit-bench.yaml`. The configuration runs up to five Oracle trials at a time and removes the containers afterwards.

The [full Oracle run](https://github.com/KeyuZHU19/adapters/blob/85d3e23583f2976f7c104939130672e35ec68428/result.json) passed **1,003/1,003** with mean reward **1.000**, no exceptions and no retries. Each of the [6 no-op trials](https://github.com/KeyuZHU19/adapters/blob/85d3e23583f2976f7c104939130672e35ec68428/nop-result.json) scored zero. These controls test the task and verifier. [Per-trial results](https://github.com/KeyuZHU19/adapters/blob/85d3e23583f2976f7c104939130672e35ec68428/trials.jsonl) include the checksums.

## Usage: Create Task Directories

Keep the virtual environment active. For an offline build, point `DATA` at a snapshot containing the six `data/*.parquet` files. To fetch that snapshot first, run the following once.

```bash
DATA="$PWD/source-data"
hf download ZODAOfficial/MindEdit-Bench --repo-type dataset \
  --revision d7ed49836c5f1d4c80b92ec5ed145ca1721451b9 \
  --local-dir "$DATA" --include 'data/*.parquet'
```

```bash
mindedit-bench --source-dir "$DATA" --output-dir datasets/mindedit-bench
mindedit-bench --source-dir "$DATA" --split parity --output-dir datasets/parity
```

The default split is `full`. Select individual tasks with `--task-ids L1_0001 l3a-0002` or cap the selection with `--limit 5`. Even a single-task conversion checks all six source files.

## Comparison with Original Benchmark (Parity)

**No live pairs have been run.** The table describes the proposed experiment. The model snapshot still needs approval. Dataset registration and a public parity record are pending.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
| --- | --- | --- | --- | --- | --- | --- |
| `mindedit-vqa@1.0.0` | DeepSeek V4.1 Flash (proposed) | Option accuracy | 3 planned | 100 of 1,003 (9.97%) | Pending | Pending |

The original side reconstructs the paper protocol directly from Parquet in `parity/original.py`. No author-provided runner was identified in the paper or dataset release. The Harbor side reads only the generated inputs. For each category, `--split parity` retains the lowest SHA-256 ranks of `mindedit-v1:<source_id>` up to the quota above.

The [offline audit](https://github.com/KeyuZHU19/adapters/blob/85d3e23583f2976f7c104939130672e35ec68428/audit.log) verified 3,009 JPEGs and matched request hashes for every question. [Six local HTTP checks](https://github.com/KeyuZHU19/adapters/blob/85d3e23583f2976f7c104939130672e35ec68428/loopback-only.json) exercised both correct and incorrect fixed answers without a model.

**Offline check.** Build a small control set of six questions, one per category. Extract the raw IDs from both generated sets so the two runners read the same questions. The original-side script writes request hashes by default.

```bash
mkdir -p runs
mindedit-bench --source-dir "$DATA" --output-dir datasets/sanity \
  --task-ids L1_0001 L2_0001 L3a_0001 L3b_0001 L4_0001 L5_0001
python - <<'PY'
from pathlib import Path
import tomllib

for split, size in [("sanity", 6), ("parity", 100)]:
    tasks = sorted(Path("datasets", split).glob("*/task.toml"))
    ids = [tomllib.loads(t.read_text("utf-8"))["metadata"]["source_id"] for t in tasks]
    assert len(ids) == len(set(ids)) == size
    Path("runs", split + ".ids").write_text("\n".join(ids) + "\n", encoding="utf-8")
PY
python parity/original.py --source-dir "$DATA" \
  --task-ids-file runs/parity.ids --model offline-test --output runs/inputs.jsonl
```

To repeat the no-op control, run `harbor run -p datasets/sanity -a nop -n 5`. All 6 rewards should be zero.

Compare the ID set with the [published sample](https://github.com/KeyuZHU19/adapters/blob/85d3e23583f2976f7c104939130672e35ec68428/parity-ids.txt) and the request hashes with the [offline audit](https://github.com/KeyuZHU19/adapters/blob/85d3e23583f2976f7c104939130672e35ec68428/input-checks.jsonl). The dry-run model name is part of each hash.

**Live evaluation incurs charges.** After approval, set `MODEL` to the exact vision snapshot and configure `OPENAI_API_KEY` and `OPENAI_BASE_URL` on the host. Both paths use five concurrent requests, a 300-second timeout per request and up to three retries. Run this Bash block for the control set first.

```bash
SPLIT=sanity
RUN=sanity-1
python parity/original.py --source-dir "$DATA" --live \
  --task-ids-file "runs/$SPLIT.ids" --model "$MODEL" --output "runs/$RUN.jsonl" &&
harbor run -p "datasets/$SPLIT" -a mindedit_bench.agent:MindEditAgent \
  -m "$MODEL" -n 5 --jobs-dir jobs --job-name "$RUN" -y &&
python parity/compare.py --tasks "datasets/$SPLIT" --model "$MODEL" \
  --pair "runs/$RUN.jsonl" "jobs/$RUN"
```

Verify the served snapshot and request hashes. Investigate failed calls or truncated responses before scaling up. Set `SPLIT=parity` and repeat with fresh names `pair-1`, `pair-2` and `pair-3`, inspecting the first pair before continuing. Exclude the control set from the final comparison.

```bash
python parity/compare.py --tasks datasets/parity --model "$MODEL" \
  --pair runs/pair-1.jsonl jobs/pair-1 \
  --pair runs/pair-2.jsonl jobs/pair-2 \
  --pair runs/pair-3.jsonl jobs/pair-3
```

Compute accuracy across all 100 questions in each run. Also inspect errors by category so a change in a smaller group remains visible. For each side, the comparison reports the mean of the three run scores and their sample standard deviation divided by √3 (SEM). It also reports range overlap and the mean squared difference between paired runs.

## Notes & Caveats

- **View selection.** Some questions mention only one or two views. Both paths supply all three because each record contains an ordered triplet. Restricting the images would change the evidence available to the model.
- **Answer extraction.** The paper specifies a final letter but leaves the parser unspecified. The adapter accepts common formatting and rejects ambiguous answers. A missing file, a symlink, invalid UTF-8 or a response larger than 64 KiB scores zero.
- **Scope.** All released questions are included. The local task adds file instructions. The custom agent sends only the benchmark prompt and images to the model. No source labels were changed.

## Installation / Prerequisites

The tested setup uses Python 3.12, `uv`, Harbor 0.31.0 and Docker on Linux/amd64 with Compose v2. Conversion needs no Docker daemon. The `parity` extra installs Harbor and the OpenAI SDK. Run `python -m pytest -q` in the activated environment to repeat the 29 offline tests.

The generator reads Parquet with PyArrow. If you omit `--source-dir`, the Hugging Face client resolves the pinned revision in its cache or downloads it.

## Troubleshooting

- **Checksum failure.** Check that `DATA` points to the parent of `data/` and contains the six complete Parquet files from the pinned revision.
- **Unexpected zero.** Inspect `answer.txt` for a second standalone option, trailing prose or a lowercase letter. For a live run, also check whether the response hit the token limit.
- **Existing output.** Use a fresh dataset directory and a unique run name. Keep previous JSONL files and Harbor jobs together for comparison.

## Citation

Cite the [original paper](https://arxiv.org/abs/2607.00491) when reporting results.

```bibtex
@misc{yu2026mindeditbench,
  author = {Leyuan Yu and Xiao Tang and Minghao Liu and Xinyuan Li and
            Xiaokai Bai and Sheng Zhou and Qunshu Lin and Weihao Xuan and Naoto Yokoya},
  title = {{MindEdit-Bench}: Benchmarking Object-Level Counterfactual Spatial Reasoning
           in {VLMs} from In-the-Wild Photos},
  year = {2026},
  eprint = {2607.00491},
  archivePrefix = {arXiv},
  url = {https://arxiv.org/abs/2607.00491}
}
```

## Authors & Contributions

Leyuan Yu and coauthors created MindEdit-Bench. [ZODAOfficial](https://huggingface.co/datasets/ZODAOfficial/MindEdit-Bench) distributes the data under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The adapter changes the packaging and adds local instructions, an Oracle solution and a verifier.

[Keyu Zhu](https://github.com/KeyuZHU19) is the adapter contributor.
