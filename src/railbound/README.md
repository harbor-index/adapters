# Railbound Hard200

## Overview

This adapter evaluates first-attempt planning on Railbound-Bench Hard200.
[Li et al.](https://arxiv.org/html/2611.28726) report **19.5% first-attempt success
(S@1, 39/200) for GPT-6 Astra** on the full Hard200 split. This published baseline
uses a different model and sample size from the adapter parity study.

[Adapter PR](https://github.com/harbor-index/adapters/pull/158) · [HF files #13](https://huggingface.co/datasets/harbor-index/parity-experiments-1/discussions/13) · [Original HF PR #407](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/407) · [Evidence mirror](https://github.com/2018cx/adapters/tree/6333e3c650a0f6ac06712f0a6fe29dad9b76c33b/railbound-evidence/adapters/railbound) · [Reproduction fork](https://github.com/2018cx/Railbound_Bench/tree/2cab497b2ad0187f11d527d1bb76a3f2c67bd459) · [Harbor dataset PR #413](https://github.com/harbor-framework/harbor-datasets/pull/413) · [Oracle terminal output](https://raw.githubusercontent.com/2018cx/adapters/ee292d427d8e3aedc69dca571d9e05c59412d499/railbound-evidence/oracle-terminal.png).

## What is Railbound-Bench?

Single-turn multimodal planning (S@1), not the five-attempt repair metric.
Source: https://github.com/liaoyanqing666/Railbound_Bench at fc24a7a51d4ca2647fd8df70bb7400988f44061c.
Paper: https://arxiv.org/abs/2611.28726. Upstream code and puzzles: Apache-2.0.

Hard200: 200 tasks. Extended1000 and Controlled180 are separate datasets.
The parity set samples every tenth ID starting at EH-0001 (20 tasks),
before observing model scores. This is a development subset, not an estimate
of the entire leaderboard. Use full for definitive comparisons.

## Adapter Features

The custom host agent sends only the upstream image_rules prompt and rendered PNG,
in that order. It strips the file-transport header from instruction.md before sending. No tools, feedback or extraction. The verifier runs the original
validator on the raw response. The solution copies the upstream additions JSON.
Only the board is copied into the agent image. A separate verifier image
bundles the tests. Both default containers use the same digest-pinned Python base
and have no network access. Harbor transfers the declared /app/answer.txt
artifact. The model API runs on the host.

## Generated Task Structure

Each task contains instruction.md, task.toml, environment/board.png, a Dockerfile,
solution/solve.sh with answer.json, and tests/Dockerfile and tests/test.sh with the validator and input level.

## Run Evaluation / Harness

After registry publication: `harbor run -d railbound/railbound -a oracle`
or `harbor run -t railbound/eh-0001 -a oracle` for a single board.

For local evaluation, generate `full` as below, then run
`uv run --with harbor==0.25.0 harbor run -c run_railbound.yaml`.
Both historical paired experiments, the isolated Oracle run and the final
packaging checks used **Harbor 0.25.0**. This version reads the answer artifact
and supports a separate verifier with networking disabled.
The [isolated Linux Oracle run](https://github.com/2018cx/adapters/actions/runs/51981775086) passed 200/200 with zero exceptions and zero retries.
[Final packaging checks](https://github.com/2018cx/adapters/actions/runs/51984715214) tested
all 200 solutions, empty, malformed, non-UTF-8 and oversized inputs, plus
directory, symlink and FIFO cases on the first board. Docker returned 1 for
Oracle and 0 for nop on EH-0001.
[Permanent per-board results and trace digests](https://github.com/2018cx/adapters/tree/be15d9b3ebc6d14ae5d9a193843a448f775f4659/railbound-evidence/review) include the two validation runs above.
For paired model runs use the dedicated agent with a matching model config, as shown below.

### Separate standard CLI experiment

Codex CLI 0.118.0 with openai.gpt-5.5-2026-04-23 (Bedrock Mantle, medium effort) solved 1/5 boards in a separate tool-enabled experiment.
These were the first five parity boards in order, with one attempt each. Codex
received the board and answer paths and could inspect files and run shell commands.
The board PNGs match the dataset by SHA-256. The offline verifier and puzzle
rules are unchanged. The CLI results are separate from tool-free S@1.

| Board | Input tokens | Output tokens | Answer bytes | Reward | Verdict |
|---|---:|---:|---:|---:|---|
| EH-0001 | 1168232 | 48505 | 190 | 0 | derailment |
| EH-0011 | 134918 | 32533 | 147 | 1 | success |
| EH-0021 | 636871 | 26744 | 190 | 0 | derailment |
| EH-0031 | 1512461 | 38868 | 176 | 0 | derailment |
| EH-0041 | 377224 | 49561 | 193 | 0 | collision |

[Checked run](https://github.com/2018cx/adapters/actions/runs/52036288975) · [Workflow](https://github.com/2018cx/adapters/blob/9d8f0cff18dcab1ecaebc6837becf253200f382d/.github/workflows/rail-cli.yml) · [Per-board receipts](checks/cli-results.json)

Set `AWS_BEARER_TOKEN_BEDROCK` in the runner environment. The optional
Bedrock profile allows only `bedrock-mantle.us-east-1.api.aws` in the agent
container. The verifier has no network access. From this adapter directory:

```bash
uv run railbound --cli --cli-provider bedrock --split parity --limit 5 --output-dir cli
mkdir rest
mv cli/eh-00{11,21,31,41} rest/
for batch in cli rest; do
  uv run --with harbor==0.25.0 harbor run -p "$batch" -a codex \
    -m openai/openai.gpt-5.5-2026-04-23 --agent-kwarg config="$PWD/checks/bedrock.toml" \
    --agent-kwarg version=0.118.0 --agent-kwarg reasoning_effort=medium \
    --agent-kwarg reasoning_summary=none --agent-kwarg web_search=disabled \
    -e docker -n 3 --job-name "$batch" --max-retries 0
done
```

## Usage: Create Task Directories

From this directory, with Python 3.12, uv, Docker and Compose v2:
```bash
uv sync --frozen --python 3.12
git clone https://github.com/liaoyanqing666/Railbound_Bench
git -C Railbound_Bench checkout fc24a7a51d4ca2647fd8df70bb7400988f44061c
uv run railbound --output-dir full
uv run railbound --split parity --output-dir parity
uv run python -B check.py full 200
PYTHONPATH="$PWD/Railbound_Bench:$PWD/src" uv run --with harbor==0.25.0 python checks/transport.py full/eh-0001
uv run --with harbor==0.25.0 harbor run -p full -a oracle -n 6
```
The offline transport test stubs the completion with a reference and an invalid
answer. It checks the prompt, exact output bytes, 1/0 rewards, usage reporting
and four configuration failures before inference. It makes no model calls.

Additional flags: --limit 2, --task-ids eh-0001 eh-0011, --overwrite.

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
|---|---|---|---|---|---|---|
| railbound 0.1.0 | gpt-5.4-mini-2026-03-17 | S@1 | 3 per arm | 20/200 | 0.00 ± 0.00 | 0.00 ± 0.00 |
| railbound 0.1.0 | gpt-5.4-2026-03-05 | S@1 | 2 per arm | 20/200 | 0.00 ± 0.00 | 0.00 ± 0.00 |

Both models scored 0/20 on each complete round. All 200 answers had distinct
completion IDs and ended with `stop`. Rebuilding each request gave an identical
digest across both arms for each model-board pair. The original simulator
reproduced all 200 labels. Low effort, high image detail, no tools; maximum
completion tokens: 16,384 for Mini and 49,152 for GPT-5.4. The paired rounds in this table
cost an estimated $10.59 at list prices, including cached prompts.

| Failure | Mini original | Mini Harbor | GPT-5.4 original | GPT-5.4 Harbor |
|---|---:|---:|---:|---:|
| Derailment | 41 | 39 | 24 | 26 |
| Illegal edit | 16 | 18 | 9 | 8 |
| Invalid schema | 2 | 3 | 3 | 1 |
| Track budget | 1 | 0 | 1 | 4 |
| Collision | 0 | 0 | 2 | 1 |
| Wrong order | 0 | 0 | 1 | 0 |

[GPT-5.4](https://github.com/2018cx/adapters/actions/runs/51973830828) ·
[Mini](https://github.com/2018cx/adapters/actions/runs/51970694832) ·
[Dataset build](https://github.com/2018cx/adapters/actions/runs/51971630225).
The saved fork revision reproduces the historical protocol. The refreshed
adapter here adds separate verification, preflight checks and file I/O notes.
Both experiments in the main table used **1+19** in round one. The preflight pair
(EH-0001) counted regardless of score. The **5+15** split below is for new
runs only. All later rounds used all 20 boards. The workflow fails closed on a repeated request within a trial.
The unit of replication for SEM is one complete round.

To reproduce, start in this adapter directory after generating the tasks above.
Set OPENAI_API_KEY in your shell. Use a clean working directory per experiment.

```bash
set -euo pipefail
export PYTHONPATH="$PWD/Railbound_Bench:$PWD/src"
# Set MODEL=strong before running this block for GPT-5.4.
export RAILBOUND_CONFIG="$PWD/checks/${MODEL:-mini}.json"
snap=$(uv run python -c 'import json,sys;print(json.load(open(sys.argv[1]))["api_model"])' "$RAILBOUND_CONFIG")
rounds=3
if [ "${MODEL:-mini}" = strong ]; then rounds=2; fi
ln -sfn Railbound_Bench upstream
mkdir -p tasks/pilot
cp -r parity tasks/all
cp -r parity tasks/rest
# Five-board sanity stage for new runs. Use only eh-0001 for the historical 1+19 layout.
mv tasks/rest/eh-{0001,0011,0021,0031,0041} tasks/pilot/
for label in r1pilot r1rest $(seq -f 'r%g' 2 "$rounds"); do
  export RUN_LABEL=$label
  case $label in r1pilot) batch=pilot;; r1rest) batch=rest;; *) batch=all;; esac
  uv run python checks/paired.py native "$batch"
  uv run --with harbor==0.25.0 harbor run -p "$PWD/tasks/$batch" \
    --agent-import-path railbound.agent:RailboundAgent -m "openai/$snap" \
    -e docker -n 5 --jobs-dir "$PWD/results/$label/jobs" --max-retries 0
  uv run python checks/paired.py verify "$batch"
done
uv run python checks/replay.py results upstream/levels/extended-hard/hard parity --config "$RAILBOUND_CONFIG" --rounds "$rounds"
```

For offline verification, start in the adapter directory with the pinned
`Railbound_Bench` checkout and the published parity boards in `parity/`.
The commands below use the mirror of the HF `adapters/railbound` directory.
The checker rebuilds each request and verifies hashes, IDs, model snapshot,
finish reasons, original labels and Harbor rewards. No model calls are made.

```bash
export PYTHONPATH="$PWD/Railbound_Bench:$PWD/src"
git clone --no-checkout https://github.com/2018cx/adapters evidence-repo
git -C evidence-repo checkout 6333e3c650a0f6ac06712f0a6fe29dad9b76c33b -- railbound-evidence/adapters/railbound
export EVIDENCE="$PWD/evidence-repo/railbound-evidence/adapters/railbound"
uv run python checks/unpack.py "$EVIDENCE" mini replay-mini
uv run python checks/replay.py replay-mini Railbound_Bench/levels/extended-hard/hard parity
uv run python checks/unpack.py "$EVIDENCE" strong replay-strong
uv run python checks/replay.py replay-strong Railbound_Bench/levels/extended-hard/hard parity --config checks/strong.json --rounds 2
```

### Paired checks on the isolated adapter

The original runner and Harbor 0.25.0 independently requested one image_rules
answer per board at medium effort with tools disabled. Harbor used a separate
offline verifier, a 2.2 agent timeout multiplier and zero automatic retries.

**Hard200.** With `gpt-5.5-2026-04-23` (98,304-token cap) we used the original
parity order in blocks of five, stopping at the first block with a solve or
after three blocks. Both runners scored 0/15. An [earlier high-effort pilot](https://github.com/2018cx/adapters/tree/e75b181f689f4405d4ec2b572539eee10cbaad16/railbound-evidence/excluded-high-52037910326)
yielded no complete pairs: nine calls hit the 49,152-token cap and one answer
was unpaired. All ten were excluded. [Run](https://github.com/2018cx/adapters/actions/runs/52039145003) · [Receipts](https://github.com/2018cx/adapters/tree/e75b181f689f4405d4ec2b572539eee10cbaad16/railbound-evidence/medium-52039145003)

All 15 pairs had matching request hashes. Replaying each of the 30 answers
through both simulators gave identical verdicts and trace hashes. This
checks the scoring of failed attempts. The [standard CLI pilot](#separate-standard-cli-experiment)
also exercised a live positive reward on EH-0011 with tools enabled.

To replay the isolated Hard200 check using the clones and parity tasks above:

```bash
export PYTHONPATH="$PWD/Railbound_Bench:$PWD/src"
git -C evidence-repo fetch origin experiment/railbound-review-evidence
git -C evidence-repo checkout e75b181f689f4405d4ec2b572539eee10cbaad16 -- railbound-evidence/medium-52039145003
uv run python checks/check_pilot.py evidence-repo/railbound-evidence/medium-52039145003 parity Railbound_Bench
```

The [single-provider scoring check](checks/EASY_CONTROLS.md) uses 20 fresh
Extended Easy boards. The original solved 6/20 and Harbor solved 5/20,
counting seven empty responses on each side as unsolved. These boards
are outside Hard200 and do not contribute to its S@1 estimates.

### Simulator progress on the same frozen completions

The two paid runs per side for GPT-5.4 and three for Mini predate container
isolation. The prompt, PNG, completion bytes, validator and S@1 rule are
unchanged. The table below is a post-hoc diagnostic, not an extra reward or
an additional set of model calls. Entries are counts per round out of 20.

| Model | Arm | Entered simulation | Completed first tick | Delivered a car | Solved |
|---|---|---|---|---|---|
| Mini | Original | 14, 15, 12 | 1, 1, 0 | 0, 0, 0 | 0, 0, 0 |
| Mini | Harbor | 17, 10, 12 | 0, 1, 1 | 0, 0, 0 | 0, 0, 0 |
| GPT-5.4 | Original | 13, 14 | 8, 5 | 0, 1 | 0, 0 |
| GPT-5.4 | Harbor | 14, 13 | 7, 4 | 0, 0 | 0, 0 |

The upstream validator returns a nonempty trace for a layout that passes
static checks. A completed first tick requires a tick-1 snapshot without
conflicts. A delivery requires a nonempty delivered list in any snapshot.
The two arms use independent answers. For each individual answer we also
compared the upstream trace against the packaged simulator in separate
Python processes. All 200 matched, including the failure category, full
trace hash, delivery flags and S@1. To reproduce from the same evidence:

```bash
uv run python checks/progress.py "$EVIDENCE" Railbound_Bench parity
```

## Notes & Caveats

Use the dedicated agent for S@1. The optional CLI experiment permits file and shell tools.
The scored file must be regular UTF-8, at most 1 MiB. Invalid submissions score zero.
S@1 measures the initial plan; the five-round feedback experiment is a separate
protocol. Zero successes give little information about performance differences
on easier inputs or with stronger models. All 200 upstream solutions passed. Rotating the answers by one ID
produced 200 rejections with identical error categories in both validators. Aborted DeepSeek endpoint tests were excluded before the paired study.
The verifier writes reward 0 for an incorrect submission; exceptions signal a
broken grader or level. The original prompt, solution and validator are unmodified.
The first GPT-5.4 medium-effort preflight exhausted 16,384 tokens, producing no
answer. It is archived separately and contributes no score.

## Installation / Prerequisites

Python 3.12, uv, Git and Docker with Compose v2 are required. Use Linux for rendering.

## Troubleshooting

If a generation ends with a length error, classify the attempt as incomplete.
Use the same renderer, fonts, Pillow and upstream commit on both arms.

## Citation

```bibtex
@misc{li2026seeing,
  title={Seeing Is Not Planning: Spatiotemporal Planning and Plan Repair in Multimodal LLMs},
  author={Li, Siyuan and Lin, Ethan and Li, Xiang and Liu, Tianming},
  year={2026}, eprint={2611.28726}, archivePrefix={arXiv}
}
```
Siyuan Li, Ethan Lin, Xiang Li and Tianming Liu. Seeing Is Not Planning:
Spatiotemporal Planning and Plan Repair in Multimodal LLMs, 2026.

## Authors & Contributions

Xiao Cui (2018cx): Harbor adaptation, verification and evaluation.
The original authors developed the puzzles, prompts, model interface and validator.
