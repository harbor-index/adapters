# SSI-Bench for Harbor

> Live model results and registry publication are pending.

## Overview

This adapter converts all **1,000 SSI-Bench ranking questions** into Harbor tasks. Each task shows a structure and several highlighted components. The agent writes a list of labels to `/app/answer.txt`. Harbor awards 1 for the exact order and 0 otherwise. A second metric records how many pairs are in the right order.

[Adapter source](https://github.com/KeyuZHU19/adapters/tree/b905abdea7f4fd796bc03ffda0783236ae6be192/src/ssi-bench) · [Pinned dataset](https://huggingface.co/datasets/cyang203912/SSI-Bench/tree/e9c027c1347999a6182f23a30e0fc65fe1af641c) · [Adapter PR #182](https://github.com/harbor-index/adapters/pull/182)

## What is SSI-Bench?

[SSI-Bench](https://proceedings.mlr.press/v306/yang26ar.html) tests whether a vision-language model can infer three-dimensional relationships from annotated views of structures. Its ten task types cover geometry, such as area and height, and topology, such as hop distance and cycle length.

For example, question `37` shows an original structure and four views with individual members highlighted in yellow. The model must rank the four members by the height of their centroids above the ground, from lowest to highest. The prompt breaks ties by the smaller label. A component can be partly hidden, so the visible region alone may give a misleading height.

## Adapter Features

- The converter checks the source TSV against its SHA-256 digest. It preserves the original JPEG bytes, view order, annotation color and source index. It expands the question using the [authors’ 11 prompt templates and taxonomy](https://github.com/PIER-Lab/SSI-Bench/tree/c996dccb94ad422c1994d9fb90e3eb67e251e463/vlmeval/dataset/ssi_bench_assets).
- `ssi_bench.agent:SSIAgent` reproduces the [VLMEvalKit image preparation](https://github.com/PIER-Lab/SSI-Bench/blob/c996dccb94ad422c1994d9fb90e3eb67e251e463/vlmeval/api/gpt.py). It saves and reopens each JPEG, fits it within 512 × 512 pixels and encodes it again. It sends the images at low detail followed by the question, in one user message without tools or a system prompt. Temperature is 0, with one completion and a 2,048-token limit.
- The grader takes the last valid permutation of all labels. There are 694 three-label questions and 306 four-label questions. Pairwise accuracy is the fraction of label pairs in the same relative order as the reference. For a reference of `[1, 2, 3]`, the response `[2, 1, 3]` earns reward **0** and pairwise accuracy **2/3**. Only the first pair is reversed.

## Generated Task Structure

TSV index `37` becomes `ssi-bench/ssi-0037`. Its metadata retains the index and the task type `ground_height`.

```text
ssi-0037/
├── task.toml
├── instruction.md
├── LICENSE-SSI-Bench.txt
├── environment/
│   ├── Dockerfile
│   ├── docker-compose.yaml
│   ├── question.txt
│   ├── view_count.txt
│   └── view1.jpg … view5.jpg
├── solution/solve.sh
└── tests/
    ├── expected.txt
    ├── grade.py
    └── test.sh
```

Each task has four to six JPEGs. Read `/app/view_count.txt` for the number of files and `/app/question.txt` for the ranking direction. The verifier writes exact credit to `/logs/verifier/reward.txt` and pairwise accuracy to `/logs/verifier/pairwise.json`.

The agent runs as a non-root user in a container with networking disabled. Harbor transfers only `/app/answer.txt` to a separate verifier. The reference and grading code stay outside the agent image.

## Run Evaluation / Harness

Registry publication is pending. To run one local task, start in `src/ssi-bench` with Docker running. The generator downloads the pinned source files. The Oracle writes the reference answer without calling a model.

```bash
uv sync --locked --extra parity
source .venv/bin/activate
ssi-bench --task-ids 37 --output-dir datasets/smoke
harbor run -p datasets/smoke -a oracle -n 1
```

Expect reward `1`. After generating the full dataset below, run `harbor run -c run_ssi-bench.yaml`. The configuration runs up to five Oracle trials at a time and removes the containers afterwards.

The [full Oracle run](https://github.com/KeyuZHU19/adapters/blob/61854a655658c9ac0f4f41301438dc1423188b2b/result.json) passed **1,000/1,000** with mean reward **1.000**, no exceptions and no retries. Each of the [10 no-op trials](https://github.com/KeyuZHU19/adapters/blob/61854a655658c9ac0f4f41301438dc1423188b2b/nop-result.json) scored zero. These controls test the task and verifier. [Per-trial results](https://github.com/KeyuZHU19/adapters/blob/61854a655658c9ac0f4f41301438dc1423188b2b/trials.jsonl) include the checksums.

## Usage: Create Task Directories

Keep the virtual environment active. For an offline build, point `DATA` at a snapshot containing `SSI_Bench.tsv` at its root. To fetch that snapshot first, run the following once.

```bash
DATA="$PWD/source-data"
hf download cyang203912/SSI-Bench --repo-type dataset \
  --revision e9c027c1347999a6182f23a30e0fc65fe1af641c \
  --local-dir "$DATA" --include 'SSI_Bench.tsv'
```

```bash
ssi-bench --source-dir "$DATA" --output-dir datasets/ssi-bench
ssi-bench --source-dir "$DATA" --split parity --output-dir datasets/parity
```

Both `--split full` and `--split test` select all 1,000 questions. Use `--task-ids 37 ssi-0008` to select individual indices or directory names. The `--limit` option caps the result after selection.

## Comparison with Original Benchmark (Parity)

**No live pairs have been run.** The table describes the proposed experiment. The model snapshot still needs approval. Dataset registration and a public parity record are pending.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
| --- | --- | --- | --- | --- | --- | --- |
| `ssi-ranking@1.0.0` | DeepSeek V4.1 Flash (proposed) | Exact ranking accuracy | 3 planned | 100 of 1,000 (10%) | Pending | Pending |

The original side uses the pinned [SSI-Bench loader and evaluator](https://github.com/PIER-Lab/SSI-Bench/blob/c996dccb94ad422c1994d9fb90e3eb67e251e463/vlmeval/dataset/ssi_bench.py). The Harbor side uses the packaged prompts and an independent standard-library grader. Both paths use the same OpenAI SDK for transport.

The sample allocates 100 questions across the ten task types by largest remainder. It includes 9 `hop_distance` questions, 11 `multi_view_geometric` questions and 10 from each other type. Within a type, questions are ranked by the SHA-256 digest of `ssi-bench:<task_directory>`, for example `ssi-bench:ssi-0037`.

The [offline audit](https://github.com/KeyuZHU19/adapters/blob/61854a655658c9ac0f4f41301438dc1423188b2b/audit.log) checked all 4,710 JPEGs. Request hashes agreed on all 1,000 questions. Exact and pairwise grades agreed on 2,646 cases, including malformed lists. [Ten local HTTP tests](https://github.com/KeyuZHU19/adapters/blob/61854a655658c9ac0f4f41301438dc1423188b2b/loopback-only.json) used fixed responses. The audit loaded the pinned upstream modules with their required imports only.

**Offline check.** Build a small control set of ten questions, one per task type. Extract the raw IDs from both generated sets so the two runners read the same questions. Set `SSI_PYTHON` as described under [Installation](#installation--prerequisites) before invoking the original runner. The original-side script writes request hashes by default.

```bash
mkdir -p runs
ssi-bench --source-dir "$DATA" --output-dir datasets/sanity \
  --task-ids 1 8 17 24 39 40 52 59 64 69
python - <<'PY'
from pathlib import Path
import tomllib

for split, size in [("sanity", 10), ("parity", 100)]:
    tasks = sorted(Path("datasets", split).glob("*/task.toml"))
    ids = [tomllib.loads(t.read_text("utf-8"))["metadata"]["source_id"] for t in tasks]
    assert len(ids) == len(set(ids)) == size
    Path("runs", split + ".ids").write_text("\n".join(ids) + "\n", encoding="utf-8")
PY
"$SSI_PYTHON" parity/original.py --source-dir "$DATA" \
  --task-ids-file runs/parity.ids --model offline-input-check --output runs/inputs.jsonl
```

To repeat the no-op control, run `harbor run -p datasets/sanity -a nop -n 5`. All 10 rewards should be zero.

Compare the ID set with the [published sample](https://github.com/KeyuZHU19/adapters/blob/61854a655658c9ac0f4f41301438dc1423188b2b/parity-ids.txt) and the request hashes with the [offline audit](https://github.com/KeyuZHU19/adapters/blob/61854a655658c9ac0f4f41301438dc1423188b2b/input-checks.jsonl). The dry-run model name is part of each hash.

**Live evaluation incurs charges.** After approval, set `MODEL` to the exact vision snapshot and configure `OPENAI_API_KEY` and `OPENAI_BASE_URL` on the host. Both paths use five concurrent requests, a 300-second timeout per request and up to three retries. Run this Bash block for the control set first.

```bash
SPLIT=sanity
RUN=sanity-1
"$SSI_PYTHON" parity/original.py --source-dir "$DATA" --live \
  --task-ids-file "runs/$SPLIT.ids" --model "$MODEL" --output "runs/$RUN.jsonl" &&
harbor run -p "datasets/$SPLIT" -a ssi_bench.agent:SSIAgent \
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

Compare exact and pairwise scores separately. Inspect the per-task breakdown and the count of exact-match disagreements. For each side, the comparison reports the mean of the three run scores and their sample standard deviation divided by √3 (SEM). It also reports range overlap and the mean squared difference between paired runs.

## Notes & Caveats

- **Answer parsing.** The [upstream evaluator](https://github.com/PIER-Lab/SSI-Bench/blob/c996dccb94ad422c1994d9fb90e3eb67e251e463/vlmeval/dataset/ssi_bench.py) also accepts lists embedded in prose and quoted integer labels. A later invalid list does not replace an earlier valid one. Without a valid permutation, both scores are zero.
- **Image handling.** The task stores the source JPEGs unchanged. Re-encoding happens only when constructing the model request. Skipping either JPEG step can change the transmitted pixels and request digest.
- **Scope.** All rows were retained. The converter leaves the source annotations unchanged. The verifier rejects non-regular files, symlinks, invalid UTF-8 and submissions larger than 64 KiB.

## Installation / Prerequisites

The tested setup uses Python 3.12, `uv`, Harbor 0.31.0 and Docker on Linux/amd64 with Compose v2. Conversion needs no Docker daemon. The `parity` extra installs Harbor and the OpenAI SDK. Run `python -m pytest -q` in the activated environment to repeat the 40 offline tests.

**Original runner only.** Use a separate Python 3.12 environment for the [authors’ checkout](https://github.com/PIER-Lab/SSI-Bench/tree/c996dccb94ad422c1994d9fb90e3eb67e251e463). At commit `c996dccb94ad422c1994d9fb90e3eb67e251e463`, install the checkout with `pip install -e .` in that environment. Ensure `vlmeval` imports from this checkout, with Pillow 13.1.0 and OpenAI 3.77.0 to match the adapter lockfile. The live evaluator also needs pandas and openpyxl for its score workbook. While the upstream environment is active, run `export SSI_PYTHON="$(python -c 'import sys; print(sys.executable)')"`. Return to `src/ssi-bench` and reactivate the Harbor environment with `source .venv/bin/activate`.

## Troubleshooting

- **Unexpected upstream version.** Run `"$SSI_PYTHON" -c 'import vlmeval; print(vlmeval.__file__)'` and check the checkout. The script verifies the hashes of the loader, prompt assets, wrapper and image utility.
- **Request hashes differ.** Check Pillow versions and the order of the numeric view files. Compare the expanded question, especially its highlight color and sort direction.
- **Exact score is zero but pairwise is high.** Check for a single transposition. Any misplaced label loses exact credit.
- **Existing output.** Use a fresh dataset directory and a unique run name. Keep previous JSONL files and Harbor jobs together for comparison.

## Citation

Cite the [ICML 2026 paper](https://proceedings.mlr.press/v306/yang26ar.html) when reporting results.

```bibtex
@inproceedings{pmlr-v306-yang26ar,
  author = {Chen Yang and Guanxin Lin and Youquan He and Peiyao Chen and
            Guanghe Liu and Yufan Mo and Zhouyuan Xu and Linhao Wang and
            Guohui Zhang and Zihang Zhang and Shenxiang Zeng and Chen Wang and Jiansheng Fan},
  title = {Thinking in Structures: Evaluating Spatial Intelligence in Constraint-Governed Spaces},
  booktitle = {Proceedings of the 43rd International Conference on Machine Learning},
  series = {Proceedings of Machine Learning Research},
  volume = {306},
  pages = {145388--145423},
  publisher = {PMLR},
  year = {2026},
  url = {https://proceedings.mlr.press/v306/yang26ar.html}
}
```

## Authors & Contributions

Chen Yang and coauthors created SSI-Bench. The [dataset](https://huggingface.co/datasets/cyang203912/SSI-Bench) is available under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Each generated task includes the MIT notice for the upstream template and taxonomy assets. The adapter expands the templates and adds local file instructions, an Oracle solution and a verifier.

[Keyu Zhu](https://github.com/KeyuZHU19) is the adapter contributor.
