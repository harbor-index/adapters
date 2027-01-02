## FukuyamaBench → Harbor Adapter

## Overview

FukuyamaBench tests whether a model can write out the complete mechanism of an organic reaction. Each
problem gives the atom-mapped starting materials and the reaction conditions; the answer is the list of
elementary steps, each with the SMILES of what it produces, up to the final product.

- **Source**: "Learning Mechanistic Reasoning for Chemical Reactions with Large Language Models"
  ([arXiv:2607.12771](https://arxiv.org/abs/2607.12771)), code and data at
  [HaCTang/ReactionMechanismReasoning](https://github.com/HaCTang/ReactionMechanismReasoning), pinned at
  commit `3a09d358d59e788b9364e4832803069626c517f9`, Apache-2.0.
- **Original size**: 319 problems from the workbook *Advanced Organic Reaction Mechanism* (Set A 78,
  Set B 131, Set C 110).
- **This adapter**: 314 tasks (A 78, B 129, C 107), one per problem. Five problems are left out because
  no answer can pass the original evaluator on them (see Notes & Caveats).
- **Changes to the original**: the system prompt and the user prompt become one `instruction.md`, with one
  added sentence that says which file the response goes to. Prompt text, reference data and scoring code
  are the original's, byte for byte.

## What is FukuyamaBench?

FukuyamaBench is a benchmark of 319 reaction mechanisms with 1,997 elementary steps, taken from a
problem book of the Society of Synthetic Organic Chemistry, Japan. Set A holds fundamental reactions,
Set B graduate-level problems and Set C problems collected from research laboratories. The adapter covers
the paper's *pathway & product prediction* task (its Table 2), the one the released evaluation harness
runs: the model sees reactants and conditions and must predict every intermediate and the product.

A predicted pathway is scored against *checkpoints*, the key intermediates of the reference mechanism.
The predicted steps must hit every checkpoint in order; a step hits a checkpoint when its products,
as RDKit-canonical SMILES without atom maps, contain the checkpoint step's required species and nothing
outside that step's reference products. Products that RDKit cannot parse are dropped before this
comparison. The metric is the exact-match rate (pass@1). The paper's best top-1 result on this task is
Gemini-3.0-Pro with 22.3% / 7.8% / 1.0% on Sets A / B / C.

## Adapter Features

- **The original's own code builds the tasks.** The generator imports the original loader and prompt
  functions (`eval/run_infer_pathway.py`) from a checkout at the pinned commit, so the prompt of every
  task is the text the original harness sends.
- **The original evaluator scores the tasks.** Each task's `tests/` holds `eval/eval_infer_pathway.py`
  and `eval/matching.py` unmodified, the problem's `mechanism.json` and `ckpt.txt`, and a short
  `score.py` that passes the response to the original `evaluate_results`.
- **Separate verifier.** Grading runs in its own container, built from `tests/Dockerfile` with RDKit
  pinned to 2026.9.3. Only `/app/response.md` moves from the agent's container to the verifier's, and
  the verifier does not read it if it is a symlink.
- **No network for the agent.** The original model has no tools and the references are public, so the
  agent phase runs with `network_mode = "no-network"`.
- **Oracle.** `solution/solve.sh` writes the reference pathway in the prompt's output format. It
  reaches reward 1.0 on all 314 tasks
  ([job](https://huggingface.co/datasets/wannabeyourfriend-hf/fukuyamabench-parity-experiments/tree/main/adapters/fukuyamabench/oracle/oracle-1f9fa74)).
- **Unscorable problems are found, not listed.** The generator runs every reference pathway through the
  original evaluator and leaves out the problems it cannot pass.
- **Parity agent** (`fukuyamabench.parity_agent:OriginalPathwayAgent`). It recovers the original system
  and user prompt from `instruction.md`, sends them through `call_vllm_api`, the OpenAI-compatible route
  of the original's `call_model` (temperature 0 and `max_tokens` 14000, as the original's first sample), and
  writes the reply to `/app/response.md`. The request equals the original's. It takes the endpoint and
  key from Harbor's `--base-url` and `--api-key-name`; `--ak temperature=0.7` gives the setting of the
  original's later samples.

## Generated Task Structure

```
fukuyamabench/
├── a001/
│   ├── task.toml                  # separate verifier, agent phase without network, artifact /app/response.md
│   ├── instruction.md             # original system prompt, original user prompt, response-file sentence
│   ├── environment/
│   │   └── Dockerfile             # python:3.12-slim pinned by digest, nothing from the benchmark
│   ├── solution/
│   │   └── solve.sh               # writes the reference pathway to /app/response.md
│   └── tests/
│       ├── Dockerfile             # verifier image: RDKit 2026.9.3 and this folder
│       ├── test.sh
│       ├── score.py               # calls the original evaluate_results, writes reward.txt and report.json
│       ├── reference.json         # ground-truth pathway as the original loader builds it
│       ├── mechanisms/A001/       # the original mechanism.json and ckpt.txt
│       └── upstream/              # the original eval_infer_pathway.py and matching.py, LICENSE, SOURCE
```

Task names are `fukuyamabench/fukuyamabench__<id>`, with `<id>` the original problem ID in lower case
(`a001` to `c110`). The reward is 1 for an exact pathway match and 0 otherwise.
`/logs/verifier/report.json` holds the per-checkpoint comparison.

## Run Evaluation / Harness

### Running with Datasets Registry

```bash
# Oracle
harbor run -d fukuyamabench/fukuyamabench

# An agent and model
harbor run -d fukuyamabench/fukuyamabench -a <agent_name> -m "<model_name>"
```

### Using Job Configurations

```bash
# From the repository root, after generating the tasks into datasets/fukuyamabench
harbor run -c src/fukuyamabench/run_fukuyamabench.yaml
harbor run -c src/fukuyamabench/run_fukuyamabench.yaml -a <agent_name> -m "<model_name>"

# Or without the configuration file
harbor run -p datasets/fukuyamabench -a <agent_name> -m "<model_name>"
```

### Running Individual Trial

```bash
harbor trial start -p datasets/fukuyamabench/a001
harbor trial start -p datasets/fukuyamabench/a001 -a <agent_name> -m "<model_name>"
```

## Usage: Create Task Directories

```bash
cd src/fukuyamabench
uv sync
uv run fukuyamabench --output-dir ../../datasets/fukuyamabench
```

The first run clones the original repository at the pinned commit into
`~/.cache/harbor-fukuyamabench/`. Flags:

- `--output-dir` (required), `--limit`, `--overwrite`, `--task-ids` (for example `a001 c013`).
- `--upstream-dir`: an existing checkout of the original at the pinned commit (also
  `FUKUYAMABENCH_UPSTREAM_DIR`). A checkout at another commit, or with changed files, is rejected.
- `--include-unscorable`: also write the five problems the default dataset leaves out (319 tasks).

## Comparison with Original Benchmark (Parity)

The original harness sends each problem to a model in one chat-completions call, so the original side
is that harness, unmodified, and the Harbor side is the parity agent above, which makes the same call.
Both sides use one sample per problem at temperature 0 (the original's first sample), the same 314
problems, and RDKit 2026.9.3. A failed model call (an API error, not a reply) is run again on both
sides.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| fukuyamabench-original@3a09d35 | deepseek-v4.1-flash-1017 | pass@1 exact match (%) | 3 | 314 (100%) | 2.23 ± 0.37 | 2.87 ± 0.18 |
| terminus-2@2.0.0 | deepseek-v4.1-flash-1017 | pass@1 exact match (%) | 1 | 314 (100%) | N/A | 9.87 |

The run ranges overlap: original 2.23, 1.59, 2.87 (7, 5 and 9 tasks solved), Harbor 2.55, 2.87, 3.18
(8, 9 and 10 tasks solved). Per set, the three runs give 7.7 / 6.4 / 7.7 on the original side and
9.0 / 9.0 / 9.0 on the Harbor side for Set A, 0.8 / 0.0 / 2.3 and 0.8 / 1.6 / 2.3 for Set B, and 0.0 on
both sides for Set C.

The terminus-2 row is one run of Harbor's terminus-2 agent with the same model, to show that a standard
agent works on the tasks; the original has no agent, so the row has no original side. It solves 31 of
the 314 tasks: 23.1 / 9.3 / 0.9 on Sets A / B / C. 151 trials reach the task's 30-minute agent limit:
146 of them score 0, and 5 score 1 with the answer they had written by then. Over its turns terminus-2
writes a median of about 94,000 output tokens per task, where the original makes one call of at most
14,000. The
[job](https://huggingface.co/datasets/wannabeyourfriend-hf/fukuyamabench-parity-experiments/tree/main/adapters/fukuyamabench/standard_agent/terminus2-full)
holds every trial's trajectory, response and verifier report.

The endpoint does not return the same reply twice at temperature 0, so every run is a new sample:

- No reply is identical between any two of the six runs, within a side or across sides. Two replies to
  one problem share a median of about 60 characters before they diverge.
- 15 tasks are solved in at least one run and 3 of them in all six. Two runs of one side share 31 of the
  65 tasks solved in either, two runs of different sides 49 of 95.
- Every Harbor trial sent the request the original harness builds for that problem, and the original
  evaluator gives all 942 Harbor replies the verdict the verifier gave.

Original side, from a checkout of the original at the pinned commit:

```bash
pip install rdkit==2026.9.3 pyyaml openai
python eval/run_infer_pathway.py -m vllm \
  --vllm_base_url "$OPENAI_BASE_URL" --vllm_api_key "$OPENAI_API_KEY" \
  --vllm_model deepseek-v4.1-flash-1017 --sample_size 1 --workers 8 --tag run1 \
  --output_dir "$PWD/outputs/parity" \
  --cases $(ls fukuyama_bench/mechanisms | grep -vE '^(B042|B127|C069|C081|C093)$')
python eval/eval_infer_pathway.py --top_k 1 \
  --result_file "$PWD"/outputs/parity/vllm_run1_s1_*.json --output_path "$PWD/outputs/parity/report_run1.txt"
```

Harbor side:

```bash
cd src/fukuyamabench
uv sync --extra parity
uv run --extra parity fukuyamabench --output-dir ../../datasets/fukuyamabench
uv run --extra parity harbor run -p ../../datasets/fukuyamabench \
  -a fukuyamabench.parity_agent:OriginalPathwayAgent -m openai/deepseek-v4.1-flash-1017 \
  --base-url "$OPENAI_BASE_URL" --api-key-name OPENAI_API_KEY --api-format openai_chat_completions \
  -n 10 -r 3
```

One invocation is one run over the 314 tasks; the three runs are three invocations. `-r 3`
(`--max-retries`) runs a trial again when its model call fails with an API error. The mean reward of
the Harbor job, times 100, is the run's score; the original side's score is `pass@1` under
"EXACT MATCH" in the evaluation report.

Standard agent, from the same directory:

```bash
uv run --extra parity harbor run -p ../../datasets/fukuyamabench -a terminus-2 \
  -m openai/deepseek-v4.1-flash-1017 --base-url "$OPENAI_BASE_URL" --api-key-name OPENAI_API_KEY \
  --api-format openai_chat_completions -n 20 -r 3
```

The job configs in the uploaded results name `mirrored_docker:MirroredDockerEnvironment`. The run
host's Docker daemon cannot reach Docker Hub, and that subclass of Harbor's Docker environment takes
the same digest-pinned images from a registry mirror. Elsewhere, use Harbor's default `docker`
environment.

Links:

- [Original benchmark](https://github.com/HaCTang/ReactionMechanismReasoning/tree/3a09d358d59e788b9364e4832803069626c517f9)
  (the original side needs no fork)
- [Adapter PR](https://github.com/harbor-index/adapters/pull/83)
- [Dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/349)
- [Parity PR](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/348). That
  repository is over its file limit and refuses uploads, so the results are mirrored at
  [wannabeyourfriend-hf/fukuyamabench-parity-experiments](https://huggingface.co/datasets/wannabeyourfriend-hf/fukuyamabench-parity-experiments).

## Notes & Caveats

- **Five problems are left out: B042, B127, C069, C081 and C093.** A checkpoint of each has only
  candidate steps whose reference species RDKit cannot parse: transition-metal complexes whose carbonyl
  ligands are written `C#O` or `[O-]#[C+]`, which gives oxygen a valence of 3 (B042, B127, C069, C093),
  and a silicon atom with five bonds (C081). The original evaluator returns `both_invalid` for such
  a step whatever the answer is, so no pathway, the reference included, can pass. On the original side
  these five score 0 for every model. `--include-unscorable` generates them. Reported as
  [issue #7](https://github.com/HaCTang/ReactionMechanismReasoning/issues/7) of the original repository.
- **Reference entries that hold several molecules.** In six problems (B043, B123, C030, C060, C068,
  C108) one reference "species" is a SMILES of several molecules, such as `[K+].[Br-]`. The original
  splits a `product_smiles` answer on `.`, so the parts never equal that single entry. Where the entry
  is a by-product, an answer passes the step by leaving it out. In B043 and C060 the entry is the
  required intermediate, and only an answer that gives the step's products as a list can pass that
  checkpoint. The original's extraction accepts a list under `product_smiles` or `products`; the oracle
  uses `products` for such steps. This is the original's behaviour and is kept.
- **One trial is one sample.** The original draws 8 samples per problem (the first at temperature 0, the
  others at 0.7) and reports pass@1/3/5/8. With one sample per problem, pass@1 is the exact-match rate
  and equals Harbor's mean reward. Over several samples the two can differ: the original's estimator
  drops a problem's unparseable replies from that problem's sample count, Harbor's mean counts them as 0.
- **Malformed responses.** The original evaluator raises on some responses, such as a step list that
  mixes step objects with other JSON values or JSON nested too deeply to parse. `score.py` gives such a
  response reward 0. Any other exception in the verifier, such as a missing or corrupt reference file,
  writes no reward, and Harbor reports the trial as a verifier error.
- **Scorer revision.** The pinned commit matches steps with label-aware rules that are stricter than the
  evaluator behind the paper's tables; the original's `results/README.md` gives both (base
  Qwen3-30B-A3B, Set A top-1: 6.9% then, 5.8% now).
- **RDKit version.** RDKit decides which SMILES parse and how they canonicalize. The generator's
  environment and the verifier image pin 2026.9.3; use the same version on the original side.
- **No RDKit in the agent image.** The original model answers without tools, so the agent image leaves
  RDKit out on purpose. An agent that tries to import it gets `ModuleNotFoundError`.
- **Only the JSON steps are scored.** The prompt asks for a reasoning section before the result; the
  evaluator reads the step list and ignores the rest.
- **Network.** With an installed agent, Harbor keeps the agent's model endpoint open during the agent
  phase and the agent's shell can reach it. Give the agent a key that serves only the model under test.
- **Harbor version.** The tasks use a separate verifier image and a per-phase network policy; they were
  built and run with Harbor 0.28.0.

## Installation / Prerequisites

- Docker, and Harbor 0.28.0 or newer (`uv tool install harbor`).
- `uv sync` in `src/fukuyamabench` installs the generator's dependencies (RDKit 2026.9.3, PyYAML);
  `uv sync --extra parity` adds Harbor 0.28.0 and the OpenAI client for the parity agent.
- `git` and access to GitHub for the first generation, or `--upstream-dir`.
- For the parity agent: an OpenAI-compatible chat-completions endpoint and its key.

## Troubleshooting

- **"… is at <commit>, expected the pinned commit" or "… differs from the pinned commit"**: the
  checkout given by `--upstream-dir` or `FUKUYAMABENCH_UPSTREAM_DIR` is not the pinned revision. Remove
  the option to let the adapter clone its own copy.
- **The trial is rejected for its network policy**: the environment cannot switch network access between
  phases. Docker needs nftables support in the host kernel; see Harbor's network-policy documentation
  for the other providers.
- **The first verifier build is slow**: it installs RDKit. Later tasks reuse that layer.

## Citation

```bibtex
@misc{dang2026mechanistic,
  title         = {Learning Mechanistic Reasoning for Chemical Reactions with Large Language Models},
  author        = {Xingyu Dang and Haocheng Tang and Junmei Wang and Yanjun Li},
  year          = {2026},
  eprint        = {2607.12771},
  archivePrefix = {arXiv},
  url           = {https://arxiv.org/abs/2607.12771}
}
```

## Authors & Contributions

This adapter is developed and maintained by [Zixuan Wang](https://github.com/wannabeyourfriend).

**Issues and Contributions:**
- Submit Issues and Pull Requests to the main repository
- Follow the project's coding style and commit guidelines
