# WTM-Bench Harbor Adapter

<!-- Required README scaffold. Final prose is reserved for the contributor. -->

## Overview

<!-- Describe the public bench split: 150 Level 5 tasks, stable upstream IDs, no exclusions. -->

## What is WTM-Bench?

<!-- Describe the benchmark and link https://github.com/microsoft/WTM-Bench. -->

## Adapter Features

<!-- Explain generation, executable edit oracles, native grader, separate verifier, and Python replay path. -->

## Generated Task Structure

```text
datasets/wtm-bench/
  generation-manifest.json
  wtm-bench-<upstream-number>/
    task.toml
    instruction.md
    environment/
    solution/
    tests/
```

## Run Evaluation / Harness

```bash
harbor run -p datasets/wtm-bench -a oracle -n 3 --no-delete
```

<!-- This dataset has not been registered or published. Add measured results after verification. -->

## Usage: Create Task Directories

```bash
cd src/wtm-bench
uv sync --locked
uv run wtm-bench --upstream-dir /path/to/pinned/WTM-Bench --bench-parquet /path/to/pinned/bench.parquet --output-dir ../../datasets/wtm-bench
```

<!-- Document --limit, --task-ids, and guarded --overwrite; input pins are in src/wtm_bench/source-lock.json. -->

## Comparison with Original Benchmark (Parity)

<!-- Parity has not run. Add both-side reproduction commands and measured mean +/- sample SEM after team approval. -->

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|----------------|--------------|--------------------------------|----------------------------|
| Pending team approval | Pending | cell_grade and score | 0 | 0 | Not measured | Not measured |

```bash
# Offline grading comparison only; this is not model parity.
python scripts/check_grading.py --upstream-dir /path/to/pinned/WTM-Bench --output-dir /path/to/check-output
```

## Notes & Caveats

<!-- Document source issues, workbook metric versus rollout score, path adaptation, and Linux Docker Compose fixture mounts. -->

## Installation / Prerequisites

<!-- Python >=3.12, uv, Harbor 0.27.0, Linux Docker with Compose; no model API key is needed for oracle validation. -->

## Troubleshooting

<!-- Include relevant observed failures and recovery commands. -->

## Citation

<!-- Citation copied from the pinned upstream README. Contributor to review final prose. -->

```bibtex
@inproceedings{uniyal2026back,
  title     = {Back to the Future: A Workbook Time Machine for Spreadsheet Creation Benchmarks},
  author    = {Mansi Uniyal and Agamdeep Singh and Ananya Singha and Priyanshu Gupta
               and Mukul Singh and Gust Verbruggen and Vu Le and Sumit Gulwani},
  booktitle = {Third Conference on Language Modeling (COLM)},
  year      = {2026},
  url       = {https://openreview.net/forum?id=7COs0aR7ra}
}
```

## Authors & Contributions

<!-- Contributor to finalize attribution and acknowledgements. -->
