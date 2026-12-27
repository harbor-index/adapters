## NMRArena → Harbor Adapter

## Overview

NMRArena tests whether a model can work out the structure of an organic molecule from its NMR spectra.
Each problem gives the experimental ¹H and ¹³C peak lists of one molecule; the answer is a best-first
list of up to ten candidate structures as SMILES. A problem is solved when the rank-1 candidate is the
true structure after RDKit canonicalization, ignoring stereochemistry.

- **Source**: "Can AI Help Chemists To Solve NMR?" (Kliuev, Smirnov, Losev, Afanasyev and Chusov,
  ChemRxiv [10.26434/chemrxiv.15006195](https://doi.org/10.26434/chemrxiv.15006195)), code and data at
  [odanchem/NMRArena](https://github.com/odanchem/NMRArena), pinned at commit
  `47e6431b3d486e278d91638651b5770fb624e2d5`, MIT.
- **Original size**: 105 molecules, five per class across 21 functional-group classes, one per molecular
  complexity quintile within each class.
- **This adapter**: 105 tasks, one per molecule. None are left out.
- **Changes to the original**: the system prompt and the user prompt become one `instruction.md`, with one
  added sentence that says which file the response goes to. Prompt text, reference structures, response
  parsing and structure matching are the original's code, copied out of the pinned notebooks unmodified.

## What is NMRArena?

NMRArena compares general-purpose LLMs and specialized NMR models on structure elucidation. The
molecules and their spectra come from the OdanChem spectral database, curated to one clean ¹H/¹³C pair
per molecule and balanced across functional-group classes and the full complexity range. No molecular
formula or mass is given.

The LLM track (`dataset/llm_track.ipynb`) sends each molecule to a model in one chat-completions call
(temperature 1.0, 24,576 max tokens) and parses the reply's JSON `candidates` list into canonical,
de-duplicated SMILES. The analysis (`analysis/data_analysis.ipynb`) finds the rank of the first
candidate equal to the true structure and reports Top-1 and Top-10 accuracy over the 105 molecules,
averaged over three runs. The best general-purpose LLM in the paper, Gemini 3.1 Pro, reaches
27.6% Top-1; the best specialized model, NMRPeak, 54.3%.

## Adapter Features

- **The original's own code builds the tasks.** NMRArena ships its prompt and scoring logic only inside
  two notebooks. The adapter reads the pinned notebooks and executes their code cells (prompt
  construction, chemistry helpers, response parsing) and two functions of the analysis notebook
  (`canonical`, `hit_rank`), so every instruction is the text the original sends.
- **The original code scores the tasks.** Each task's `tests/upstream/` holds those cells and functions as
  `llm_track_parsing.py` and `analysis_matching.py`, unmodified, with a `SOURCE` file naming the cells.
  `score.py` parses `/app/response.md` with the notebook's `parse_candidates` and ranks the result with
  the analysis's `hit_rank`.
- **Reward.** 1 when the rank-1 candidate is the true structure (Top-1), else 0. `/logs/verifier/report.json`
  also records the parse status, the parsed candidates, the hit rank and Top-10.
- **Separate verifier.** Grading runs in its own container, built from `tests/Dockerfile` with RDKit pinned
  to 2026.9.3. Only `/app/response.md` moves from the agent's container to the verifier's, so the agent
  never has RDKit or the reference structure.
- **No network for the agent.** The original model has no tools, and the source publications are public,
  so the agent phase runs with `network_mode = "no-network"`.
- **Oracle.** `solution/solve.sh` writes the reference SMILES as a one-candidate answer in the prompt's
  JSON format. The generator checks that this answer scores on every molecule before writing the task.
- **Parity agent** (`nmrarena.parity_agent:OriginalLLMTrackAgent`). It recovers the original system and
  user prompts from `instruction.md`, sends them through the notebook's own `call_openrouter_meta` with
  the client pointed at Harbor's endpoint, and writes the reply to `/app/response.md`. The request equals
  the original's, temperature 1.0 and 24,576 max tokens included.
- **Original-side runner** (`python -m nmrarena.original`). It runs the notebook's sweep code
  (`run_and_log`, the same call) for one model against an OpenAI-compatible endpoint, logs one JSON line
  per molecule as the notebook does, and scores the log with the analysis's `hit_rank`.

## Generated Task Structure

```
nmrarena/
├── alkenes-q3/
│   ├── task.toml                  # separate verifier, agent phase without network, artifact /app/response.md
│   ├── instruction.md             # original system prompt, original user prompt, response-file sentence
│   ├── environment/
│   │   └── Dockerfile             # python:3.12-slim, nothing from the benchmark
│   ├── solution/
│   │   └── solve.sh               # writes the reference SMILES to /app/response.md
│   └── tests/
│       ├── Dockerfile             # verifier image: RDKit 2026.9.3 and this folder
│       ├── test.sh
│       ├── score.py               # parses and ranks the response, writes reward.txt and report.json
│       ├── reference.json         # compound id and reference SMILES
│       └── upstream/              # notebook cells and functions, LICENSE, SOURCE
```

Task names are `nmrarena/nmrarena__<class>-q<n>`, with `<class>` the original class key without its
`cls_` prefix and with hyphens (for example `alkanes-haloalkanes`), and `<n>` the molecule's entry key in
that class, 1 (lowest complexity within the class) to 5. `task.toml` records the class, the complexity
score and the original compound id.

## Run Evaluation / Harness

### Running with Datasets Registry

```bash
# Oracle
harbor run -d nmrarena/nmrarena

# An agent and model
harbor run -d nmrarena/nmrarena -a <agent_name> -m "<model_name>"
```

### Using Job Configurations

```bash
# From the repository root, after generating the tasks into datasets/nmrarena
harbor run -c src/nmrarena/run_nmrarena.yaml
harbor run -c src/nmrarena/run_nmrarena.yaml -a <agent_name> -m "<model_name>"

# Or without the configuration file
harbor run -p datasets/nmrarena -a <agent_name> -m "<model_name>"
```

### Running Individual Trial

```bash
harbor trial start -p datasets/nmrarena/alkenes-q3
harbor trial start -p datasets/nmrarena/alkenes-q3 -a <agent_name> -m "<model_name>"
```

## Usage: Create Task Directories

```bash
cd src/nmrarena
uv sync
uv run nmrarena --output-dir ../../datasets/nmrarena
```

The first run clones the original repository at the pinned commit into `~/.cache/harbor-nmrarena/`.
Flags:

- `--output-dir` (required), `--limit`, `--overwrite`, `--task-ids` (for example `alkenes-q1 esters-q5`).
- `--upstream-dir`: an existing checkout of the original at the pinned commit (also
  `NMRARENA_UPSTREAM_DIR`). A checkout at another commit, or with changed files, is rejected.

## Comparison with Original Benchmark (Parity)

The original harness sends each molecule to a model in one chat-completions call, so the original side
is that call made by the notebook's own code (`nmrarena.original`), and the Harbor side is the parity
agent above, which makes the same call. Parity used one model, all 105 molecules, three runs per side,
with Top-1 as the metric.

One run is one sweep on both sides: one call per molecule, scored as the Top-1 of that single call. The
paper's table averages three sweeps per molecule, so the three runs per side here are three single-sweep
estimates, and their mean is what compares to the paper.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| nmrarena-original@47e6431 | x-ai/grok-4.3-20260430 | Top-1 (%) | 3 | 105 (100%) | 8.8889 ± 0.8399 | 7.9365 ± 0.8399 |
| nmrarena-original@47e6431 | x-ai/grok-4.3-20260430 | Top-10 (%) | 3 | 105 (100%) | 11.4286 ± 0.0000 | 11.4286 ± 0.5499 |

Per-run Top-1 was 8, 9 and 11 of 105 on the original side and 10, 7 and 8 on Harbor; the ranges
(7.62–10.48 and 6.67–9.52) overlap. Within each run, the molecules solved on one side only were 1, 3 and 4
original-only and 3, 1 and 1 Harbor-only. The paper reports 11.7 ± 1.5 Top-1 for Grok 4.3 (`x-ai/grok-4.3`;
mean ± SD over its three runs, not SEM); both sides here score below that.

Run details: OpenRouter, the notebook's request settings (temperature 1.0, max_tokens 24576), 4 calls at a
time on each side (`--max-workers 4` and `-n 4`), Harbor 0.28.0. A 5-molecule sanity run on both sides
came first, then the rounds alternated: original 1, Harbor 1, original 2, and so on. Every call was scored on
both sides. All 630 calls asked for `x-ai/grok-4.3-20260430` and came back served as `x-ai/grok-4.3`.
Cost: $4.45.

Parity ran on tasks generated at commit `fcb4365`. After review, the verifier container was also set to start
offline and `tests/test.sh` now removes old reward and report files before scoring; the agent's instruction and
the scoring are unchanged. The oracle scores 105/105 (reward 1, no errors) on the tasks from both versions.

**Standard agent.** A Harbor-only check that the tasks work with a standard CLI agent, kept out of the
parity table and `parity_experiment.json` because it has no original-side counterpart: Harbor's `codex`
agent 0.179.0 with the same model through OpenRouter, one run over all 105 tasks generated at `0cb1e4a`,
4 trials at a time. It solved 6 of 105 at Top-1 (5.7143%) and 8 at Top-10 (7.6190%). Codex used the shell in 103
of the 105 trials. Three trials scored 0 without an answer being judged: on alcohols-q2 the agent printed
its answer instead of writing `/app/response.md`; on heterocycles-q1 it said it had written the file but
had not; on azides-q1 Docker failed to build the verifier image ("parent snapshot … does not exist") and
the trial raised. These count as 0 here; Harbor's own job mean leaves the raised trial out (6 of 104).
The run used a separate Linux machine with Docker 29.1.3. A first attempt on the local machine failed:
on all 5 sanity trials the agent's setup timed out after 360 s while apt-get installed its system
packages, before the npm install of codex and before any model call.
A 5-task sanity run (0 of 5, every trial wrote an answer) came first. Cost: $3.78, sanity included.

Original side, from `src/nmrarena`, once per run with a new runs path each time (repeating a path resumes
that run):

```bash
uv sync --extra parity
uv run --extra parity python -m nmrarena.original --model <model-id> \
  --base-url "$OPENAI_BASE_URL" --max-workers 4 --runs-path parity/original_run1.jsonl
```

It prints Top-1 and Top-10 over the molecules it scored and writes them, with per-task outcomes, to
`parity/original_run1.score.json`. With `--task-ids` it runs and scores only those tasks, for the sanity
step on a few tasks.

**Failed calls.** A call that ends in an API error or an empty reply is not scored as a miss on either
side. The notebook's sweep reruns such calls; `nmrarena.original` lists them under `unfinished`, writes no
Top-1 or Top-10 until none are left, and runs them again when the same command is repeated, and the parity agent raises, so Harbor records a failed
trial to rerun. A run is complete when no call is unfinished on either side.

Harbor side:

```bash
cd src/nmrarena
uv sync --extra parity
uv run nmrarena --output-dir ../../datasets/nmrarena
uv run --extra parity harbor run -p ../../datasets/nmrarena \
  -a nmrarena.parity_agent:OriginalLLMTrackAgent -m openai/<model-id> \
  --base-url "$OPENAI_BASE_URL" --api-key-name OPENAI_API_KEY -n 4
```

The mean reward of the Harbor job, times 100, is the run's Top-1.

Standard agent (codex), Harbor side only:

```bash
uv run --extra parity harbor run -p ../../datasets/nmrarena -a codex --ak version=0.179.0 \
  -m openai/<model-id> --base-url "$OPENAI_BASE_URL" --api-key-name OPENAI_API_KEY -n 4
```

`--base-url` must serve the OpenAI Responses API. A trial that raises is left out of Harbor's job mean;
the standard-agent result above counts it as 0.

Fidelity checks already done without new model calls:

- **Scorer against the published results.** Rescoring the original's three raw LLM logs
  (`results/LLM_results/llm_rep{1,2,3}_raw.jsonl`, 6 models × 105 molecules × 3 runs) with the task's
  verifier code gives the README's Top-1 means exactly for five models (Gemini 27.6, GPT-5.5 14.9,
  Claude 9.2, DeepSeek 2.9, Qwen 2.2) and 11.4 against 11.7 for Grok. Of the 1,890 Top-1 outcomes, one
  differs from the published predictions file (see Notes & Caveats). `tests/test_adapter.py` checks this.
- **Smoke test.** On two molecules, the original-side runner and the parity agent each sent one call to
  the same model (DeepSeek V4 Flash through an OpenAI-compatible gateway), and both sides solved the same
  molecule. This checks the plumbing only.

Links:

- [Original benchmark](https://github.com/odanchem/NMRArena/tree/47e6431b3d486e278d91638651b5770fb624e2d5)
  (the original side needs no fork; `nmrarena.original` runs the notebook code)
- [Adapter PR](https://github.com/harbor-index/adapters/pull/84)
- [Dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/398)
- [Parity PR](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/394)

## Notes & Caveats

- **The published runs were parsed by a different version of the parser than the pinned notebook's.**
  The analysis reads `results/combined_predictions_105_final.json`, whose candidate lists keep invalid and
  stereo-bearing SMILES in place and are non-empty for 23 replies where the notebook's `parse_candidates`
  finds no JSON answer. The `status` field that `run_and_log` wrote when the runs were made also disagrees
  with the pinned `parse_candidates` on 12 of the 1,890 replies, in both directions. The adapter, and both
  sides of parity, use the pinned parser, which drops invalid candidates and duplicates before ranking.
  Over the published replies this changes one Top-1 outcome (a Grok reply in run 3) and one Top-10 outcome.
- **A backslash breaks the whole answer.** The prompt forbids stereochemistry, but a reply that writes an
  E/Z bond as an unescaped `\` inside the JSON string is not valid JSON; the parser then finds no answer
  and the response scores 0. This is the original's behaviour and is kept.
- **Top-1 is the reward.** The paper reports Top-1 and Top-10; Top-10 is in `report.json` but is not the
  reward. Top-1 is the headline metric.
- **One trial is one call.** The original averages three sweeps; with one trial per task, Harbor's mean
  reward is the Top-1 of one sweep.
- **Difficulty labels** are the adapter's: thirds of the original complexity score over all 105 molecules
  (35 `easy`, 35 `medium`, 35 `hard`). `task.toml` keeps the score itself.
- **Output budget.** The paper notes that DeepSeek-V4-Pro and Qwen3.7-Max often spend the 24K-token
  budget on reasoning and return no answer. The parity agent keeps that limit, as the original does.
- **Agent timeout.** The original call has no overall limit (the OpenAI client waits 600 s per attempt,
  and the notebook makes up to three attempts). The agent phase allows 5,400 s so a slow 24K-token reply
  is not cut off on the Harbor side only.
- **`schema_version = "1.4"`.** The tasks use the newer task-config schema, as FukuyamaBench does, because
  the separate verifier environment and per-phase network policy need it.
- **RDKit version.** RDKit decides which SMILES parse and how they canonicalize. The adapter's environment
  and the verifier image pin 2026.9.3; use the same version on the original side.
- **The prompt asks for JSON only.** The parser reads the last `"candidates"` object in the reply and
  ignores any text around it.
- **Network.** With an installed agent, Harbor keeps the agent's model endpoint open during the agent
  phase and the agent's shell can reach it. Give the agent a key that serves only the model under test.
- **Harbor version.** The tasks use a separate verifier image and a per-phase network policy; they were
  built and run with Harbor 0.28.0. Parity also ran on 0.28.0; the latest release on PyPI on
  2026-12-21 is 0.30.0.

## Installation / Prerequisites

- Docker, and Harbor 0.28.0 or newer (`uv tool install harbor`).
- `uv sync` in `src/nmrarena` installs the generator's dependency (RDKit 2026.9.3);
  `uv sync --extra parity` adds Harbor 0.28.0 or newer (`uv.lock` keeps 0.28.0, the version parity ran on) and the OpenAI client for the parity agent and the
  original-side runner.
- `git` and access to GitHub for the first generation, or `--upstream-dir`.
- For parity: an OpenAI-compatible chat-completions endpoint and its key.

## Troubleshooting

- **"… is at <commit>, expected the pinned commit" or "… differs from the pinned commit"**: the checkout
  given by `--upstream-dir` or `NMRARENA_UPSTREAM_DIR` is not the pinned revision. Remove the option to let
  the adapter clone its own copy.
- **"Functions not found in the analysis notebook"**: the notebook layout changed; the adapter only
  supports the pinned commit.
- **The first verifier build is slow**: it installs RDKit. Later tasks reuse that layer.

## Citation

```bibtex
@article{nmr_arena_benchmark,
  title   = {Can AI Help Chemists To Solve NMR?},
  author  = {Kliuev, Fedor and Smirnov, Ivan and Losev, Mikhail A. and Afanasyev, Oleg I. and Chusov, Denis},
  year    = {2026},
  doi     = {10.26434/chemrxiv.15006195/v1},
}
```

## Authors & Contributions

This adapter is developed and maintained by [Ruoke Zhang](https://github.com/RuokeZhang).

**Issues and Contributions:**
- Submit Issues and Pull Requests to the main repository
- Follow the project's coding style and commit guidelines
