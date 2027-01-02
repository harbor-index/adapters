# JigShape for Harbor

> Live model results and registry publication are pending.

## Overview

This adapter turns the **1,000 public JigShape evaluation puzzles** into individual Harbor tasks. The agent receives a shuffled board and returns a JSON mapping from piece IDs to grid coordinates. Harbor scores the fraction of pieces in their correct cells. A partly solved puzzle can earn credit.

[Adapter source](https://github.com/KeyuZHU19/adapters/tree/b2f395d46a2491af8eaf2ebd2e9e83b63fb23278/src/jigshape) · [Pinned dataset](https://huggingface.co/datasets/ShawnLi02/JigShape-Train/tree/636aee0513ce75488f455555d1ad8f595c5c5044) · [Adapter PR #183](https://github.com/harbor-index/adapters/pull/183)

## What is JigShape?

[JigShape](https://arxiv.org/abs/2607.27670) tests whether a vision-language model can reconstruct a picture using visual continuity and edge shapes. Piece labels are shuffled. A label tells the model which piece to place, but gives no hint about where it belongs.

The release stores the public evaluation split under `validation/` in the repository named `JigShape-Train`. Each of 250 source images appears at all four grid sizes.

| Grid | Pieces per puzzle | Evaluation puzzles | Parity puzzles |
| --- | ---: | ---: | ---: |
| 4 × 4 | 16 | 250 | 25 |
| 8 × 8 | 64 | 250 | 25 |
| 12 × 12 | 144 | 250 | 25 |
| 16 × 16 | 256 | 250 | 25 |
| **Total** | — | **1,000** | **100** |

## Adapter Features

- The converter verifies the split index and SHA-256 digests for every selected layout and label file. It checks for overlap with the train and test splits. It never fetches the solved image.
- `jigshape.agent:JigShapeAgent` uses the shape-constrained prompts from [Appendix B](https://arxiv.org/html/2607.27670v1#A2). It sends the original PNG at high detail and a question filled in for the grid size. The model gets one turn, no tools, temperature 0 and up to 16,384 output tokens.
- Write one JSON object to `/app/answer.json`. Use the N² piece IDs as decimal strings. On a 4 × 4 board the keys run from `"0"` through `"15"`. Values are integer pairs `[row, column]`, counted from zero at the top left. For example, `{"0": [2, 1]}` places piece 0 in the third row and second column. On a 4 × 4 board, this partial response earns **1/16** if that placement is correct.

The [Appendix D metrics](https://arxiv.org/html/2607.27670v1#A4) use the full puzzle as the denominator.

| Metric | How the verifier scores a puzzle |
| --- | --- |
| Piece accuracy (Harbor reward) | Correctly placed pieces divided by N². |
| Exact match | 1 if every piece is in the right cell, otherwise 0. |
| Adjacency accuracy | Fraction of the original 2N(N − 1) horizontal and vertical neighbor pairs that still have a Manhattan distance of one. |
| Shape compatibility | Fraction of the predicted board’s 2N(N − 1) internal edges where a tab meets a blank. |
| Valid grid | True when each piece occupies a distinct in-bounds cell and the board is full. |

## Generated Task Structure

Source puzzle `grid_4x4/DIV2K_0221` becomes `jigshape/g04-0001`. The suffix is the image’s one-based position in the validation index. It stays the same across grid sizes.

```text
g04-0001/
├── task.toml
├── instruction.md
├── environment/
│   ├── Dockerfile
│   ├── docker-compose.yaml
│   ├── layout.png
│   ├── system.txt
│   └── question.txt
├── solution/solve.sh
└── tests/
    ├── reference.json
    ├── grade.py
    └── test.sh
```

The shuffled image is `/app/layout.png`. The verifier writes piece accuracy to `/logs/verifier/reward.txt` and all five fields to `/logs/verifier/metrics.json`.

The agent runs as a non-root user in a container with networking disabled. Harbor transfers only `/app/answer.json` to a separate verifier. The reference and grading code stay outside the agent image.

## Run Evaluation / Harness

Registry publication is pending. To run one local task, start in `src/jigshape` with Docker running. The generator downloads the pinned source files. The Oracle writes the reference answer without calling a model.

```bash
uv sync --locked --extra parity
source .venv/bin/activate
jigshape --task-ids g04-0001 --output-dir datasets/smoke
harbor run -p datasets/smoke -a oracle -n 1
```

Expect reward `1`. After generating the full dataset below, run `harbor run -c run_jigshape.yaml`. The configuration runs up to five Oracle trials at a time and removes the containers afterwards.

The [full Oracle run](https://github.com/KeyuZHU19/adapters/blob/65f20d76f87e2703099fc86b8b892b532637800c/result.json) passed **1,000/1,000** with mean reward **1.000**, no exceptions and no retries. Each of the [8 no-op trials](https://github.com/KeyuZHU19/adapters/blob/65f20d76f87e2703099fc86b8b892b532637800c/nop-result.json) scored zero. These controls test the task and verifier. [Per-trial results](https://github.com/KeyuZHU19/adapters/blob/65f20d76f87e2703099fc86b8b892b532637800c/trials.jsonl) include the checksums.

## Usage: Create Task Directories

Keep the virtual environment active. For an offline build, point `DATA` at a snapshot containing `split_index.json` and the `layout.png` and `ground_truth.json` files under `validation/grid_NxN/<instance>/`. To fetch that snapshot first, run the following once.

```bash
DATA="$PWD/source-data"
hf download ShawnLi02/JigShape-Train --repo-type dataset \
  --revision 636aee0513ce75488f455555d1ad8f595c5c5044 \
  --local-dir "$DATA" --include 'split_index.json' \
  --include 'validation/grid_*/*/layout.png' \
  --include 'validation/grid_*/*/ground_truth.json'
```

```bash
jigshape --source-dir "$DATA" --output-dir datasets/jigshape
jigshape --source-dir "$DATA" --split parity --output-dir datasets/parity
```

The `full` and `validation` selectors both cover the public evaluation split. Use `--task-ids g04-0001 g08-0001` to compare the same image at two sizes, or pass source IDs such as `grid_4x4/DIV2K_0221`. The `--limit` option caps the selected puzzles.

## Comparison with Original Benchmark (Parity)

**No live pairs have been run.** The table describes the proposed experiment. The model snapshot still needs approval. Dataset registration and a public parity record are pending.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
| --- | --- | --- | --- | --- | --- | --- |
| `jigshape-vlm@1.0.0` | DeepSeek V4.1 Flash (proposed) | Piece accuracy | 3 planned | 100 of 1,000 (10%) | Pending | Pending |

No public reference runner was identified on the dataset card. The original side independently reconstructs the prompts and metrics from the raw files in `parity/original.py`. The Harbor side reads the generated prompt files and uses the task verifier.

The sample keeps 25 images together across all four grid sizes. Within each source family, `--split parity` sorts images by the SHA-256 digest of `jigshape:<image_id>`. It selects 1 DIV2K, 2 DIV8K and 22 Unsplash images. This allows a comparison across sizes on the same underlying pictures.

The [offline audit](https://github.com/KeyuZHU19/adapters/blob/65f20d76f87e2703099fc86b8b892b532637800c/audit.log) verified every PNG and all 120,000 pieces. The two runners produced identical request hashes for all 1,000 puzzles. The graders agreed on 5,000 predictions, covering correct, shuffled, incomplete, colliding and malformed outputs. [Eight local HTTP tests](https://github.com/KeyuZHU19/adapters/blob/65f20d76f87e2703099fc86b8b892b532637800c/loopback-only.json) used fixed replies, including answers with fractional credit.

**Offline check.** Build a small control set of eight puzzles, two per grid size. Extract the raw IDs from both generated sets so the two runners read the same puzzles. The original-side script writes request hashes by default.

```bash
mkdir -p runs
jigshape --source-dir "$DATA" --output-dir datasets/sanity \
  --task-ids g04-0001 g04-0002 g08-0001 g08-0002 g12-0001 g12-0002 g16-0001 g16-0002
python - <<'PY'
from pathlib import Path
import tomllib

for split, size in [("sanity", 8), ("parity", 100)]:
    tasks = sorted(Path("datasets", split).glob("*/task.toml"))
    ids = [tomllib.loads(t.read_text("utf-8"))["metadata"]["source_id"] for t in tasks]
    assert len(ids) == len(set(ids)) == size
    Path("runs", split + ".ids").write_text("\n".join(ids) + "\n", encoding="utf-8")
PY
python parity/original.py --source-dir "$DATA" \
  --task-ids-file runs/parity.ids --model offline-input-check --output runs/inputs.jsonl
```

To repeat the no-op control, run `harbor run -p datasets/sanity -a nop -n 5`. All 8 rewards should be zero.

Compare the ID set with the [published sample](https://github.com/KeyuZHU19/adapters/blob/65f20d76f87e2703099fc86b8b892b532637800c/parity-ids.txt) and the request hashes with the [offline audit](https://github.com/KeyuZHU19/adapters/blob/65f20d76f87e2703099fc86b8b892b532637800c/input-checks.jsonl). The dry-run model name is part of each hash.

**Live evaluation incurs charges.** After approval, set `MODEL` to the exact vision snapshot and configure `OPENAI_API_KEY` and `OPENAI_BASE_URL` on the host. Both paths use five concurrent requests, a 300-second timeout per request and up to three retries. Run this Bash block for the control set first.

```bash
SPLIT=sanity
RUN=sanity-1
python parity/original.py --source-dir "$DATA" --live \
  --task-ids-file "runs/$SPLIT.ids" --model "$MODEL" --output "runs/$RUN.jsonl" &&
harbor run -p "datasets/$SPLIT" -a jigshape.agent:JigShapeAgent \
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

Average each metric over puzzles so that a 16 × 16 board has the same weight as a 4 × 4 board. Inspect each grid size separately and check how often the output was a valid grid. For each side, the comparison reports the mean of the three run scores and their sample standard deviation divided by √3 (SEM). It also reports range overlap and the mean squared difference between paired runs.

## Notes & Caveats

- **Incomplete grids.** The paper leaves some malformed-output cases unspecified. Both paths ignore missing and out-of-bounds coordinates when counting correct placements. Each piece is scored independently even if several claim the same cell. Missing placements never reduce the denominators. An incomplete or colliding grid earns zero exact match and zero shape compatibility.
- **Invalid responses.** A non-object response, malformed JSON, repeated keys or unknown IDs invalidate the whole answer. The verifier also rejects symlinks, non-regular files, invalid UTF-8 and files over 128 KiB.
- **Scope.** All public validation puzzles are included. No training or held-out test instances are used. The adapter adds file instructions to the local task. The custom agent uses only the benchmark prompts and shuffled layout.

## Installation / Prerequisites

The tested setup uses Python 3.12, `uv`, Harbor 0.31.0 and Docker on Linux/amd64 with Compose v2. Conversion needs no Docker daemon. The `parity` extra installs Harbor and the OpenAI SDK. Run `python -m pytest -q` in the activated environment to repeat the 47 offline tests.

The generator needs the Hugging Face client. It fetches only the index and selected layout and label files when `--source-dir` is omitted. A single-task run is a quick way to check the setup before fetching all four grid sizes.

## Troubleshooting

- **File missing.** Check that `DATA` is the directory containing `split_index.json` and `validation/`. Each selected instance needs both `layout.png` and `ground_truth.json`.
- **All scores zero.** Check for a Markdown code fence around the JSON, a repeated key or a label outside the grid’s ID range. Inspect the finish reason for truncation, especially on 256-piece boards.
- **Positive reward with an invalid grid.** Inspect the unique coordinates and the `valid_grid` flag. Correct individual placements still earn credit on a partial board. The last check in `tests/test.sh` exits nonzero for an imperfect solution. Harbor reads the fractional score from `reward.txt`.
- **Existing output.** Use a fresh dataset directory and a unique run name. Keep previous JSONL files and Harbor jobs together for comparison.

## Citation

Cite the [original paper](https://arxiv.org/abs/2607.27670) when reporting results.

```bibtex
@misc{li2026jigshape,
  author = {Shawn Li and Wei Yang and Jike Zhong and Jiate Li and Jiawei Yang and
            You Qin and Ryan Rossi and Franck Dernoncourt and Roger Zimmermann and
            Yue Wang and Zhengzhong Tu and Vicente Ordóñez and Mohit Bansal and Yue Zhao},
  title = {{JigShape}: Evaluating Visual-Geometric Reasoning in {VLMs} through Jigsaw Puzzles},
  year = {2026},
  eprint = {2607.27670},
  archivePrefix = {arXiv},
  url = {https://arxiv.org/abs/2607.27670}
}
```

## Authors & Contributions

Shawn Li and coauthors created JigShape. The [dataset](https://huggingface.co/datasets/ShawnLi02/JigShape-Train) is distributed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The adapter fills in grid-specific prompt values, adds local file instructions and packages the Oracle and verifier separately.

[Keyu Zhu](https://github.com/KeyuZHU19) is the adapter contributor.
