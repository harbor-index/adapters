# OlymMATH → Harbor Adapter

## Overview

This adapter packages 396 of 400 pinned OlymMATH records as Harbor tasks. The benchmark covers olympiad mathematics in English and Chinese, with easy and hard strata. The source and its license are in [RUCAIBox/OlymMATH](https://github.com/RUCAIBox/OlymMATH/tree/94e19ffb8b7b7abe0f10f0015620c2e1eb57bf67). See Notes & Caveats for the four excluded records.

## What is OlymMATH?

[OlymMATH](https://github.com/RUCAIBox/OlymMATH) is a bilingual, short-answer olympiad benchmark. The model places its final answer in a LaTeX box. The original evaluator extracts the last boxed answer and checks mathematical equivalence; an individual correct completion receives one point.

## Adapter Features

- Upstream dataset files, scorer source, and license are checked against pinned SHA-256 digests.
- Bilingual prompts and answers come from the same upstream release. Task identifiers remain stable across regenerated datasets.
- The verifier runs in a separate, network-disabled Docker environment and uses pinned symbolic-scoring dependencies.
- The stock mini-swe-agent CLI receives the full task instruction in Docker and is responsible for writing the answer file. The separate Luna experiments use a host-side single-completion wrapper with the native prompt and no tools.

## Generated Task Structure

```text
datasets/olymmath/<task-id>/
├── task.toml
├── instruction.md
├── environment/Dockerfile
├── solution/{solve.sh,oracle.txt}
└── tests/{Dockerfile,test.sh,grade.py,upstream_helpers.py,answer.json,LICENSE.olymmath}
```

## Run Evaluation / Harness

With Linux/Docker and Harbor 0.29.0, generate the dataset and run the Oracle from the repository root:

```bash
harbor run -p datasets/olymmath -a oracle --n-concurrent 4
```

The [Oracle job](https://github.com/2018cx/adapters/actions/runs/50428305472) obtained reward 1 on all 396 tasks with no exceptions. Registry commands do not apply until the dataset is registered.

## Usage: Create Task Directories

From the repository root:

```bash
ROOT="$PWD"
cd src/olymmath
uv run olymmath --split full --output-dir "$ROOT/datasets/olymmath"
uv run olymmath --split parity --output-dir "$ROOT/datasets/olymmath-parity"
```

`--upstream-dir` accepts a local checkout of the pinned source. `--task-ids` selects exact identifiers; `--limit` bounds generation. Use fresh output directories to avoid mixing scopes.

## Comparison with Original Benchmark (Parity)

[Adapter PR #121](https://github.com/harbor-index/adapters/pull/121)

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|---|---|---|---:|---:|---:|---:|
| mini-swe-agent@2.4.7 | gpt-5.4-mini-2026-03-17 (Low) | pass@1 | 2 | 396 | 63.38% ± 0.25 pp | 61.87% ± 1.26 pp |
| mini-swe-agent@2.4.7 | gpt-5.4-mini-2026-03-17 (Low) | pass@1 | 3 | 40 | 53.33% ± 3.00 pp | 53.33% ± 3.00 pp |
| olymmath-luna-single-completion@1.0.0 | gpt-6-luna (Low) | pass@1 | 3 | 40 | 41.67% ± 3.00 pp | 40.83% ± 5.46 pp |
| olymmath-luna-single-completion@1.0.0 | gpt-6-luna (Low) | pass@1 | 2 | 396 | 54.55% ± 2.78 pp | 52.65% ± 1.64 pp |

**Stock CLI and dated model (40 tasks).** Harbor 0.29.0 launched its built-in `mini-swe-agent` CLI 2.4.7 with `gpt-5.4-mini-2026-03-17` (requested ID, low effort). Each arm scored **23/40, 19/40, 22/40** across the three rounds. Both ranges span 47.5–57.5%. At the paired trial level, 52 were correct on both sides, 44 on neither, 12 only on the original side and 12 only on Harbor.

Both arms used independent CLI sessions in the same Docker setup with the agent preinstalled. The original arm used the pinned native problems and prompts plus the same answer-file instruction, with Harbor verification disabled and upstream scoring on the host. The Harbor arm used generated instructions and the separate offline Docker verifier. All 120 prompt pairs matched byte for byte, including the instruction to write `/logs/artifacts/answer.txt`. All 120 Harbor verdicts agreed with upstream rescoring.

The primary run produced 11 complete paired shards. We used both arms of a replacement run for round 2, shard 3 (10 tasks per arm) after the original arm failed. One empty Harbor submission in round 2 (`olymmath-easy-53-zh`) counted as zero. A separate replay confirmed all 240 scores. [HF archive: CLI, Luna and Oracle](https://huggingface.co/datasets/daodandaodan/olymmath-harbor-parity/tree/ef6b0835b5283949e75b374b8669f850c50c1e2e/adapters/olymmath) · [All three rounds, receipts and replay instructions](https://github.com/2018cx/adapters/tree/010e9b893fb56c4fdf54a8d0c9ee37b06ec8890f/b2/evidence) · [CLI runner](https://github.com/2018cx/adapters/blob/010e9b893fb56c4fdf54a8d0c9ee37b06ec8890f/b2/paired.py).

**Luna, 40-task subset:** original 16/40, 15/40, 19/40 (37.50–47.50%); Harbor 18/40, 12/40, 19/40 (30.00–47.50%). The observed ranges overlap. All 120 prompt hashes and Harbor-response cross-grades matched; no caps or execution exceptions. The 8-task preflight is excluded. The subset includes both languages of ten hash-selected problems per difficulty. [Rounds 1–2 Low per-task records](luna_results.json) (the file also preserves a separately labeled diagnostic, excluded from all Low results) · [Round 3 artifact](https://github.com/2018cx/adapters/actions/runs/50442251693/artifacts/17290578905).

**Luna, 396-task release:** original 227/396, 205/396 (51.77–57.32%); Harbor 215/396, 202/396 (51.01–54.29%). The observed ranges overlap at 51.77–54.29%. Each round covers the full released set exactly once per arm. Verification checked eight artifact digests, 1,584 distinct completion IDs, 792 matched prompt pairs, and 792 same-response cross-grades. The sole cap (Harbor round 1, `olymmath-hard-94-zh`) was retained and scored. [Paired workflow](https://github.com/2018cx/adapters/blob/c09db6befc9bf29783b8fe212daab7f6af08f6e1/.github/workflows/olymmath-luna-low-full396.yml) · [Actions run and artifacts](https://github.com/2018cx/adapters/actions/runs/50444051926) · [Verified result summary](luna_low_full396_results.json).

**Stock CLI and dated model (396 tasks).** With the same CLI protocol as the subset above, the original arm scored 250/396 and 252/396, and Harbor scored 250/396 and 240/396. The observed ranges meet at 250/396. The mean difference was 1.52 percentage points in favor of the original arm. Two rounds do not establish statistical equivalence.

The [full run](https://github.com/2018cx/adapters/actions/runs/50771720435) used the adapter from f3026c9. DNS failures left both arms empty in round 1 shard 23 and round 2 shard 19. Only those two jobs were rerun. Two empty Harbor answers (round 1 hard-41-en and round 2 easy-56-en) scored zero. All 1,584 trial IDs were distinct; all 792 prompt pairs and Harbor cross-grades matched. Offline replay with the revised grader at 6580985 reproduced all 1,584 scores. [Runner, raw receipts and summary](https://github.com/2018cx/adapters/tree/7a83010a855403625424b2aab9822ad10145a0d2/b2/full396-evidence). For the replay command below, use the full archive's receipts directory and replace `parity 3` with `full 2`. [HF full-release scores](https://huggingface.co/datasets/daodandaodan/olymmath-harbor-parity/tree/ef6b0835b5283949e75b374b8669f850c50c1e2e/adapters/olymmath/results_collection/cli396) · [Original receipts](https://huggingface.co/datasets/daodandaodan/olymmath-harbor-parity/tree/ef6b0835b5283949e75b374b8669f850c50c1e2e/adapters/olymmath/original_parity/cli396) · [Harbor receipts](https://huggingface.co/datasets/daodandaodan/olymmath-harbor-parity/tree/ef6b0835b5283949e75b374b8669f850c50c1e2e/adapters/olymmath/harbor_parity/cli396).

The scopes are reported separately in [parity metadata](parity_experiment.json). No results are pooled. Estimated inference cost for the two Luna Low comparisons was $1.47 (205,634 input and 2,906,655 output tokens, zero cached input, using [OpenAI public standard pricing](https://developers.openai.com/api/docs/models/gpt-6-luna#pricing); excludes the preflight and other diagnostics). The [CLI model estimate](https://developers.openai.com/api/docs/models/gpt-5.4-mini#pricing) adds $7.05 for the 240 included trials (4,761,058 input tokens including 2,500,096 cached, and 1,147,131 output). The full CLI comparison adds $43.74 (25,029,988 input tokens including 12,042,240 cached, and 7,355,559 output). The combined estimate is $52.26, excluding preflights and the discarded shard.

The [local paired runner](luna_paired.py) includes the exact Luna agent protocol and both scoring arms. On Linux with Docker, from the repository root, set `OPENAI_API_KEY` securely and use a fresh working directory. These commands make billable requests; omit the full-release loop for a subset-only run.

```bash
adapter="$PWD/src/olymmath"
export PYTHONPATH="$adapter:$adapter/src"
export HARBOR_TELEMETRY_ENABLED=false
python -m pip install harbor==0.29.0 'math-verify[antlr4_13_2]==0.8.0' latex2sympy2-extended==1.10.2 antlr4-python3-runtime==4.13.2 sympy==1.14.0 mpmath==1.3.0
mkdir olymmath-replay && cd olymmath-replay
git clone https://github.com/RUCAIBox/OlymMATH.git upstream
git -C upstream checkout 94e19ffb8b7b7abe0f10f0015620c2e1eb57bf67
for r in 1 2 3; do python "$adapter/luna_paired.py" --round "$r"; done
for r in 1 2; do
  for s in 0 1 2 3; do python "$adapter/luna_paired.py" --round "$r" --shard "$s"; done
done
```

Each directory under `report/` contains both arms and a summary. For each full round, sum the four correct counts per arm and divide by 396. The pinned workflows below document the original execution.

Reproduce both arms of the 40-task Luna Low comparison with the [pinned paired workflow](https://github.com/2018cx/adapters/blob/3e6c787808ed2abe65ceeb51bf6bb431f9b7aba8/.github/workflows/olymmath-luna-low.yml). Its first step fetches the exact adapter and upstream commits; its run step embeds the complete Python runner for both arms. With the documented dependencies installed and `OPENAI_API_KEY` supplied securely, execute that step on Linux/Docker with the same `PYTHONPATH`.

The paired workflow's two shell steps can also be executed locally in a fresh directory; set `OPENAI_API_KEY` through your environment before running this. This example replays only the 40-task workflow. The separately pinned full-release workflow linked above runs two rounds in four shards per round.

```bash
mkdir olymmath-parity-replay
cd olymmath-parity-replay
curl -fLsS https://raw.githubusercontent.com/2018cx/adapters/3e6c787808ed2abe65ceeb51bf6bb431f9b7aba8/.github/workflows/olymmath-luna-low.yml -o workflow.yml
python -m pip install 'PyYAML==6.0.3'
python - <<'PYTHON'
import os, subprocess, yaml
with open("workflow.yml") as f:
    steps = yaml.safe_load(f)["jobs"]["pilot"]["steps"]
os.environ["PYTHONPATH"] = os.getcwd() + ":" + os.getcwd() + "/adapter/src/olymmath/src"
os.environ["HARBOR_TELEMETRY_ENABLED"] = "false"
for step in steps[:2]:
    env = dict(os.environ)
    if step is steps[0]:
        env.pop("OPENAI_API_KEY", None)
        env.update(step["env"])
    subprocess.run(["bash", "-eo", "pipefail", "-c", step["run"]], env=env, check=True)
PYTHON
```

The workflow records per-request model IDs, prompt hashes and output token usage. [Low run and artifacts](https://github.com/2018cx/adapters/actions/runs/50438533463).

## Notes & Caveats

- To replay the archived CLI scores offline, run `python local_checks/replay_cli.py UPSTREAM GENERATED_FULL RECEIPTS parity 3` from this adapter directory with its package and the verifier dependencies installed. Use the pinned upstream checkout, freshly generated tasks and the CLI archive's `b2/evidence/receipts` directory, including the replacement shard. This checks all 240 prompt hashes and recomputes each score.

- If Math-Verify raises, upstream's substring fallback can accept an empty normalized answer (including a bare LaTeX command) because every string contains the empty string. Harbor rejects those answers and returns zero if the comparison itself fails. The recorded Harbor verdicts agreed with upstream on the same responses: 120 CLI subset, 792 CLI full-release, 120 Luna subset and 792 Luna full-release trials.

- Both languages of EASY-29 and HARD-96 are excluded from the release and parity sets. The EASY-29 key omits a valid mirrored answer; HARD-96's stated strict bound conflicts with the key. Included prompts and keys are unmodified.
- The generic Harbor instructions append an artifact destination; only the Luna single-turn parity wrapper removes only that sentence before calling the model, so the model-facing prompt is byte-identical to the direct side.
- OpenAI [first released GPT-6 Luna on 2026-09-22](https://developers.openai.com/api/docs/changelog#:~:text=Released%20GPT%2D6%20Sol). The [model catalog](https://developers.openai.com/api/docs/models/gpt-6-luna#snapshots) lists only `gpt-6-luna`, the ID returned by the API for these runs. The release date is provenance, not an immutable snapshot ID. The 40-task estimates are subset results. The Luna comparison exercises the host-side wrapper and the separate Docker verifier, not a stock CLI agent.
- Companion submissions: [Harbor dataset registration PR #384](https://github.com/harbor-framework/harbor-datasets/pull/384) · [Hugging Face raw parity and Oracle archive PR](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/382) · [Pinned public evidence mirror](https://huggingface.co/datasets/daodandaodan/olymmath-harbor-parity/tree/ef6b0835b5283949e75b374b8669f850c50c1e2e/adapters/olymmath). The official archive repository rejected new files because its repository-wide file limit was exceeded; the submission links to this immutable mirror.

## Installation / Prerequisites

Install Linux/Docker, Python 3.12, uv, and Harbor 0.29.0. Run `uv sync --locked` in `src/olymmath`. Generating tasks requires the pinned upstream files; running the paired model comparison additionally requires a Responses API key.

## Troubleshooting

If an upstream file fails validation, use the documented source commit rather than a moving branch. If generation finds an excluded legacy record, use a fresh output directory. If Docker has insufficient resources, reduce Harbor concurrency and rerun; do not count execution exceptions as wrong predictions.

## Citation

Cite [OlymMATH and its upstream paper](https://github.com/RUCAIBox/OlymMATH#citation). The benchmark authors are credited in each generated `task.toml`.

```bibtex
@misc{sun2025olymmath,
  title = {Challenging the Boundaries of Reasoning: An Olympiad-Level Math Benchmark for Large Language Models},
  author = {Sun, Haoxiang and Min, Yingqian and Chen, Zhipeng and Zhao, Wayne Xin and Liu, Zheng and Wang, Zhongyuan and Fang, Lei and Wen, Ji-Rong},
  year = {2025},
  eprint = {2503.21380},
  archivePrefix = {arXiv},
  url = {https://arxiv.org/abs/2503.21380}
}
```


## Authors & Contributions

Adapter contributor: [Xiao Cui (@2018cx)](https://github.com/2018cx). Original benchmark and grader: the [OlymMATH authors](https://github.com/RUCAIBox/OlymMATH#citation).
