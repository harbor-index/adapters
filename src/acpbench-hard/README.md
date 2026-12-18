# ACPBench-Hard → Harbor


## Overview

The generative test split of ACPBench-Hard: eight reasoning categories, each containing 130 questions across thirteen planning domains (1,040 total). Boolean and multiple-choice ACPBench questions and development examples are not evaluation tasks.

Source: [https://github.com/IBM/ACPBench](https://github.com/IBM/ACPBench), pinned at `c93f61c31efb63fa662bcc24d27c15556d319710`. License: CDLA-Permissive-2.0.
The adapter generates all 1040 released test tasks with stable IDs. It adds a file-output instruction for terminal agents and runs grading in a separate container.

## What is ACPBench-Hard?

Prompts use the upstream `configs/tasks/acp_gen_chat` templates and their first two few-shot examples. The upstream generative parser, evaluator classes, grammar, and planning utilities are copied verbatim under `tests/upstream/`. Each task scores one answer with the original evaluator; overall accuracy is the mean of task rewards. Reference answers are rendered from annotations; justification answers remove the annotated single action occurrence or consecutive pair from the original plan.

## Adapter Features

- Required CLI flags: `--output-dir`, `--limit`, `--overwrite`, and `--task-ids`.
- `--source-dir` accepts a local checkout at the pinned revision; otherwise the adapter checks out that revision in a temporary directory.
- `--split parity` selects every tenth source instance (104 tasks), preserving upstream order within every reasoning category.
- Agent images contain no hidden labels or solutions. Harbor collects only `/app/answer.txt` for the independent verifier.
- Oracle scripts copy the generated reference answer into the same output file agents use.

## Generated Task Structure

```text
acpbench-hard/
  <task-id>/
    instruction.md
    task.toml
    environment/Dockerfile
    solution/solve.sh
    solution/answer.txt
    tests/Dockerfile
    tests/test.sh
    tests/verify.py
```

Tests also contain the trusted upstream problem data and evaluator source.

## Run Evaluation / Harness

After the Harbor team publishes the dataset, the registry command will be:

```bash
harbor run -d ibm/acpbench-hard -a oracle
```

This dataset is not yet published. During development, run from the adapters repository root:

```bash
harbor run -p datasets/acpbench-hard -a oracle
harbor run -p datasets/acpbench-hard -a nop
```

From this adapter directory, `harbor run -c run_acpbench-hard.yaml` runs the local oracle dataset.

## Usage: Create Task Directories

```bash
cd src/acpbench-hard
uv sync --locked
uv run acpbench-hard --output-dir ../../datasets/acpbench-hard
uv run acpbench-hard --split parity --output-dir ../../datasets/acpbench-hard-parity
```

Use `--source-dir /path/to/upstream` to avoid a download, `--limit 5` for a smoke test, and `--task-ids <id> ...` for particular tasks. Existing task directories are only replaced with `--overwrite`.

## Comparison with Original Benchmark (Parity)

The formal experiment uses Codex CLI 0.118.0 and the provider model ID `gpt-6-luna`, with low reasoning effort, disabled web search, and a 1,800-second task timeout on both sides. The cohort contains 104 tasks, with three independent runs per side.

Both sides receive byte-identical task prompts, including the file-output instruction, and use the same CLI flags. Original-side preparation and scoring run independently of the adapter, using the pinned upstream data and evaluator. Agent containers have one CPU and 2 GiB memory, and cannot access reference answers or verifier data. Formal runs use the same preinstalled Codex image on both sides. Experiment-only task copies specify this image; the contributed task prompts, graders, and resource limits are unchanged. Harbor checks the installed Codex version before skipping installation. Initial sanity runs used separate installation paths and are not formal results.

[Original-side runner and reproduction instructions](https://github.com/Chenghao-Zhang/ACPBench/tree/2ec9486daf4747444832aa952aaee2935e9260e1/harbor_parity).

Prepare the independent original cohort and build the shared image from the linked runner revision:

```bash
git clone https://github.com/Chenghao-Zhang/ACPBench.git acpbench-parity
cd acpbench-parity
git checkout 2ec9486daf4747444832aa952aaee2935e9260e1
python harbor_parity/prepare.py --split parity --output-dir inputs
docker build --build-arg CODEX_VERSION=0.118.0 \
  -t planning-parity-codex:0.118.0-matched harbor_parity
python harbor_parity/run_codex.py --inputs inputs/inputs.json \
  --output-dir original-run-1 --image planning-parity-codex:0.118.0-matched \
  --codex-version 0.118.0 --model gpt-6-luna --reasoning-effort low \
  --web-search disabled --answer-file answer.txt --timeout 1800
```

Input preparation requires `jinja2==3.1.6` and `PyYAML==6.0.2`. Set `OPENAI_API_KEY` and, for a custom endpoint, `OPENAI_BASE_URL` in the process environment. Use a fresh output directory for each round. The command above illustrates one original-side round; the evidence bundle includes the serial driver, its 65-second task pacing, and the exact Harbor configuration. Score saved answers with the linked runner's `score.py` and its documented evaluator dependencies.

Execution proceeds from paired sanity checks to one full run per side, then three runs per side. API-consuming trials run serially with a 65-second gap between tasks. A normal completion with an incorrect or missing answer scores zero. Execution failures, timeouts, and verifier failures remain unscored until investigated; each retried attempt retains its own artifacts. Confirmed API rate-limit failures are retried and excluded from the accuracy denominator; a completed replacement is required for each affected task and round. Successfully scored answers are not retried to improve scores.

### Formal results

All 104 tasks completed three runs per side (624 scored trials). Original correct counts were 42/104, 43/104, and 38/104; Harbor counts were 40/104, 43/104, and 41/104.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
| --- | --- | --- | --- | --- | --- | --- |
| Codex CLI 0.118.0 | gpt-6-luna (low) | Accuracy | 3 per side | 104 of 1040 | 39.42% ± 1.47 pp | 39.74% ± 0.85 pp |

Harbor's mean is 0.32 percentage points higher. Run-score ranges overlap (original 36.54–41.35%; Harbor 38.46–41.35%), meeting the documented range criterion. Original trials saved 305/312 answer files; Harbor saved 307/312. Normal missing-file completions score zero and were not retried.

Two API rate-limit attempts were retained as unscored infrastructure failures, then replaced by completed retries for the same task and round. There are 624 unique scored trials and 626 retained attempts. All 312 Harbor scores matched independent upstream regrading. All 312 paired initial sessions matched apart from automatically injected dates in 93 pairs. Per-task results and disagreements are retained in the evidence bundle; aggregate parity does not imply identical answers on every task.

[Published parity and oracle evidence](https://huggingface.co/datasets/oBluemist/acpbench-hard-parity-evidence/tree/46e52155bb12775434ad97b390c302cb065fe2d6/adapters/acpbench-hard) · [Adapter PR](https://github.com/harbor-index/adapters/pull/55) · [Dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/317)

## Notes & Caveats

- Sessions span UTC midnight: some first-round pairs have different automatically injected current-date context (2026-11-30 versus 2026-12-01). The raw session comparison retains these differences. The audit of completed pairs has found no remaining differences after normalizing only the injected date; the final audit covers all 312 pairs, with 93 date-only differences. Task prompts and configured agent settings are unchanged.

- In the first original-side formal run, all 13 areach answers included both few-shot example answers in addition to the final answer and received zero from the unchanged upstream scorer. Files were saved for all 13. In the complete first Harbor areach round, all 13 saved answers and 12 also copied both example answers; all 13 scored zero. In the second round, both sides again saved all 13 areach answers and scored zero; 12 original-side answers and 11 Harbor answers included both example answers. The third round also scored 0/13 on both sides, with all files saved. Across all three rounds, both sides saved 39/39 areach answers and scored 0/39. These category-level comparisons do not establish cross-harness equivalence and are not a reason to rewrite submitted answers.

- Some normally completed sessions return an answer in chat without writing `/app/answer.txt`; these receive zero and are not retried. This occurred on both sides in round one. In Harbor round two, `acpbench-hard-land-2708267893979694827` returned `(clear tile_7)` with no tool calls and no answer file. The session did not report an infrastructure error. In original round three, `acpbench-hard-land-n2409802757353088814` likewise completed normally, returned `None` in chat, and made no tool calls or answer file. It scored zero without a retry. In Harbor round three, `acpbench-hard-nexta-n8286349639687507820` returned `(go_to_location agent1 location5 location6 sinkbasin1)` in chat without tool calls or an answer file; it likewise scored zero without a retry. Across all three rounds, seven original and five Harbor trials completed without saving an answer; all scored zero.

- No test tasks are excluded.
- The verifier pins `kstar-planner==1.6.0`. Version 1.4.1 lacks the `planner_error` and `unsolvable` result fields required by the current upstream scoring utilities. The newer compatible version fixes both valid planner fallbacks and malformed goals without changing the upstream scorer.
- The added instruction is `Save your answer to /app/answer.txt.` It follows the final question; apply it identically on the original side during parity.
- The two-shot benchmark prompt is retained; terminal-agent performance is not directly comparable to a single model-call paper result. Planner fallback and parser behavior remain upstream behavior.
- Reference solutions and all grading dependencies are unavailable during ordinary agent execution.
- The December 1 Harbor oracle run used the final prompt and passed all 1,040 tasks with zero exceptions. All 1,040 instructions match the regenerated dataset. The subsequent verifier update scores invalid UTF-8 answers as incorrect.

## Installation / Prerequisites

Python 3.12+, `uv`, Git, Docker with Compose, and Harbor 0.27.0 (the development runtime). Run `uv tool install harbor` if needed. Docker builds require network access to install dependencies.

## Troubleshooting

- A revision mismatch means `--source-dir` is not checked out at the revision above.
- An existing output task requires `--overwrite` or a fresh output directory.
- A missing answer receives reward zero. Build failures and verifier crashes must be investigated as infrastructure errors.
- Inspect `jobs/<job>/<trial>/verifier/` and the trial exception when a run fails.

## Citation

See the upstream repository for the original BibTeX citation. Kokel, Katz, Srinivas, and Sohrabi. ACPBench Hard: Unrestrained Reasoning about Action, Change, and Planning. ICLR 2026.

```bibtex
@inproceedings{kokel2026acphard,
  author       = {Harsha Kokel and
                  Michael Katz and
                  Kavitha Srinivas and
                  Shirin Sohrabi},
  title        = {{ACPBench Hard}: Unrestrained Reasoning about Action, Change, and Planning},
  booktitle    = {{ICLR}},
  publisher    = {OpenReview.net},
  year         = {2026}
}
```

## Authors & Contributions

Original benchmark authors are credited in each generated `task.toml`.
Harbor adaptation: Chenghao Zhang.
