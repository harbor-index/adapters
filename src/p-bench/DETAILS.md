# P-Bench adapter: implementation and parity details

This file was written by an AI agent (Claude Code) working for the adapter's
author. It holds the technical detail behind the short [README](README.md).

## Scope and sources

- Published scope: the 222 Hard tasks, which cover 10 of the full benchmark's 17
  method categories. The 203 Easy tasks are excluded, following the
  Harbor-Index organizers' guidance.
- Paper: [arXiv:2608.07437](https://arxiv.org/abs/2608.07437).
- Data: [May2222/P-Bench](https://huggingface.co/datasets/May2222/P-Bench) at
  revision `402205db5904b45b3f1f0aca895980f712fd61d3` (CC BY 4.0). Files are
  downloaded one by one at that revision, and each `dataset.csv` is
  byte-identical to upstream.
- Code: [jmu27/FisherR1](https://github.com/jmu27/FisherR1) at `968dd38`.

## Generated tasks

- **Image:** `rocker/r-ver:4.4.3`; upstream asks for R 4.4. The Dockerfiles
  differ only in the final `COPY`, so the R package layer is built once and
  reused. The build fails if any listed R package cannot be loaded.
- **Prompt:** `instruction.md` contains upstream's research question, the
  dataset path, the installed packages and the answer format. Agents write
  `/workspace/answer.json` instead of ending with upstream's `<answer>` tag. The
  parity agent does not use this file; it sends upstream's own prompt.
- **Limits:** 1 CPU, 2 GB of memory and 1,800 s for the agent.
- **Task names** are derived from upstream's `<category>/<task_name>`.

## Grading

- Strict is the reward. Raw is written to `metrics.json`.
- A missing or invalid `answer.json` gets reward 0 and the reason is recorded.
  Invalid means malformed JSON, a `p_value` that is not a number from 0 to 1, an
  unknown `decision`, or a file that is a symlink, hard link or FIFO. Numeric
  strings such as `"0.012"` are accepted. If only the `p_value` is unusable, Raw
  still counts a correct decision.
- A broken answer key raises a verifier error. It is never scored as an agent
  failure.
- The verifier uses `environment_mode = "separate"`. It starts a fresh container
  that receives only `answer.json`, so the answer key never exists where the
  agent ran.

## Parity agent

`pbench_parity_agent.py` reproduces the loop in Fisher-R1's
`evaluation/run_benchmark.py`: the same system prompt and bare question, one
persistent R session per task, the same R error wrapper and the same
final-answer parsing.

- `--ak api_mode=completions` (the default) renders the model's chat template for
  `/v1/completions`, as upstream does. It needs `transformers` and a tokenizer.
- `--ak api_mode=chat` sends the same messages to `/v1/chat/completions`.
- Upstream's prompt and tool schema are read from a local Fisher-R1 checkout
  (`--ak fisher_r1_dir=...`) and hash-checked, so they are not copied here.

## Parity protocol

- **Tasks:** 22 of the 222 Hard tasks (9.9%), allocated across categories by
  largest remainder with seed 42, and fixed before any model call.
- **Original side:** `evaluation/run_benchmark.py` at `968dd38` with a small
  `--api-mode chat` patch, one container per task, on the same R image and
  packages.
- **Settings on both sides:** temperature 0.3, top_p 0.9, max_tokens 4096, stop
  at `</code>` and `</answer>`, 20 turns, 120 s per R call, 600 s client timeout
  with 3 retries, 1 CPU and 2 GB per task.
- **Request check:** before the paid runs, both sides ran all 22 tasks against
  the same mock server. All 154 request bodies were identical.
- **Order:** a 5-task sanity check, then runs 1, 2 and 3, both sides each time.
- **Scoring:** `score_parity_subset.py` scores both sides on the same 22 task
  IDs. A finished attempt without a usable answer scores 0. If any attempt did
  not finish, the script lists it and exits without scores. Upstream's
  `evaluate.py` is not used, because it would divide by all 222 tasks.
- **Replaced run:** the first original-side run 1 was discarded before any
  formal score was viewed. Its tasks shared 6 CPUs, so R ran faster than under
  Harbor's 1-CPU limit.

## Parity results in more detail

| Run | Strict, original | Strict, Harbor | Raw, original | Raw, Harbor |
|---|---:|---:|---:|---:|
| 1 | 63.64 | 68.18 | 86.36 | 90.91 |
| 2 | 68.18 | 63.64 | 90.91 | 86.36 |
| 3 | 54.55 | 63.64 | 77.27 | 86.36 |

- The run-score ranges overlap for both metrics, which is Harbor-Index's
  matching criterion.
- Strict over the 66 paired attempts: 40 solved by both sides, 1 by the original
  only, 3 by Harbor only, 22 by neither.
- Strict agreement over all run pairs is 91.9% across sides. Within one side it
  is 87.9% (original) and 93.9% (Harbor).
- Total API cost: $0.82, including the sanity check, the discarded run and the
  Claude Code run below.

**Standard agent, Harbor only:** Claude Code 2.1.358 with the same model solved
16 of the 22 tasks on Strict and 19 on Raw, in one run. One task reached the
1,800 s agent limit and counts as a failure. This is not parity evidence.

## Caveats in more detail

1. **Chat mode.** Upstream calls `/v1/completions`, where the API used here does
   not serve this model. On both sides, the same messages go to
   `/v1/chat/completions`, R output is sent back as user turns, thinking is off
   (`reasoning_effort="none"`, the counterpart of upstream's
   `enable_thinking=False`) and no tool schema is sent.
2. **No internet.** P-Bench's public manifest on Hugging Face contains every
   question, p-value and decision, so agents run with
   `network_mode = "no-network"`. Harbor still allows an installed agent's own
   model endpoint. Environments that do not support network policies cannot run
   these tasks as they are.
3. **Oracle.** `solve.sh` writes the known answer and runs no R code. The 222/222
   oracle result shows that task generation, the answer key and the verifier
   agree. It does not show that every task can be solved in the image.
4. **120-second R limit.** On `v10_simpsons__dfeep__paper_157__task_6` the model
   often fits `lm()` with a 7,839-level factor. On `dfeep__paper_187__task_5` it
   sometimes adds a fixed effect for every firm. Neither fit finishes in 120 s.
   Upstream stops such an attempt without a result and asks for a rerun, so both
   sides reran them until they finished. No attempt was rerun because of its
   score.

   | Attempts needed for 3 runs | Original | Harbor |
   |---|---:|---:|
   | `v10_simpsons__dfeep__paper_157__task_6` | 27 | 24 |
   | `dfeep__paper_187__task_5` | 4 | 10 |

   Scores on these two tasks therefore depend on the model avoiding slow fits.
   If a timed-out first attempt counts as a failure instead, Strict is 57.58 on
   both sides.
5. **License.** Fisher-R1's repository has no license file, and its authors have
   not yet confirmed the terms. Nothing from it is copied into this adapter; the
   grader is written from the paper's metric definitions. The public fork does
   contain its code.

Two more points:

- Generating a different `--split` into an existing output directory does not
  remove the old tasks. Use a new `--output-dir` when switching.
- Each trial creates its own Docker networks, and Docker's default address pools
  hold about 30 per host. Keep `-n` well below that on a shared machine.

## Generator options and package layout

`uv run p-bench` accepts `--output-dir`, `--limit`, `--overwrite`, `--task-ids`
(upstream ID, folder name or full Harbor name) and
`--split {full,easy,hard,parity}`. The default is `hard`; `full` and `easy` are
for local use only.

```
src/p-bench/
├── README.md
├── DETAILS.md
├── adapter_metadata.json
├── parity_experiment.json
├── run_p-bench.yaml            # reference job config
├── pyproject.toml, uv.lock
├── pbench_parity_agent.py      # parity agent
├── score_parity_subset.py      # Raw and Strict on the 22 parity tasks
├── tests/
└── src/p_bench/
    ├── adapter.py, main.py
    ├── parity_task_ids.txt
    └── task-template/
```

Run the regression tests from `src/p-bench` with
`uv run --with pytest pytest tests -q`.

Harbor 0.31.0 (commit `15914b6bf3ada75f581c65bcf7c0715e786c13d7`) was used for
the oracle, parity and Claude Code runs. They were not repeated on the adapter
contract's baseline commit, `99218a4611e3bd76e49ce3b5f977e8c8134ad3ac`.
