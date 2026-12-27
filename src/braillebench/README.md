# BrailleBench: Grade-2 transcription

## Overview

This adapter covers the 44 Grade-2 images in [BrailleBench](https://arxiv.org/abs/2610.36195).
It uses each photograph once and scores the entire transcription. The remaining 215
Grade-1 photographs use a different writing convention and are outside this split.
No synthetic images or book-dataset extras enter the evaluation.

## What is BrailleBench?

The task is to read photographed Braille. In Grade 2, cells can encode contractions
whose meaning depends on context. Each image has an English reference in the upstream label file.

## Adapter Features

- Pinned [upstream checkout](https://github.com/Kartik0806/BrailleBench/tree/04a075a3cea8a72d635e5ea9dbe142c0673ebb1f).
  The generator checks SHA-256 for the label file and each image before use.
- Stable task names of the form `braillebench/grade-2-<id>`.
- Separate verifier. The agent image contains one photograph with a neutral filename.
- The original side is a direct runner over upstream images, not an execution
  of the upstream local model harness. [original.py](src/braillebench/original.py)
  and the Harbor host agent use the same [Responses client](src/braillebench/vision.py).
  For parity, only the host contacts the model API. The sandbox has an empty host allowlist.
- Both paths use the adapter prompt: "Decode the Braille text shown in the image
  and output the transcription." The [upstream defaults](https://github.com/Kartik0806/BrailleBench/blob/04a075a3cea8a72d635e5ea9dbe142c0673ebb1f/run-evals/eval_common.py#L14-L63)
  are "Identify the Braille cells and translate them into plain text." and
  1,024 new tokens. We kept the screening prompt and left the API output limit
  unset on both sides. These runs compare delivery paths under one configuration.

## Generated Task Structure

| Path | Use |
| --- | --- |
| instruction.md, task.toml | Goal, artifact contract and resource limits |
| environment/Dockerfile, environment/image.png | Isolated input at /workspace/image.png |
| solution/solve.sh, solution/oracle.txt | Writes the public reference as an answer-file control |
| tests/Dockerfile, tests/test.sh, tests/grade.py, tests/target.txt | Offline comparison in a separate verifier |

## Run Evaluation / Harness

Run from `src/braillebench` after generating the local tasks below.

```bash
harbor run -c run_braillebench.yaml --jobs-dir "$PWD/jobs"
harbor run -p "$PWD/datasets/smoke" -a nop -e docker --jobs-dir "$PWD/jobs"
```

The oracle copies the public reference, so its reward tests the artifact path
and scoring contract. It measures no recognition ability. The verifier compares
UTF-8 bytes, allowing one optional terminal LF or CRLF. Any other change to
letter case, punctuation or spacing scores zero. Missing answers score zero.
This is stricter than the partial-credit metrics in the [upstream OCR scorer](https://github.com/Kartik0806/BrailleBench/blob/04a075a3cea8a72d635e5ea9dbe142c0673ebb1f/run-evals/ocr_eval.py).
A run can earn zero exact matches while decoding some characters correctly.

The [oracle run](https://github.com/2018cx/adapters/actions/runs/51968753228)
scored 44/44 with zero exceptions. A separate [negative control](https://github.com/2018cx/adapters/actions/runs/51969258882)
submitted an incorrect answer and scored zero.

## Usage: Create Task Directories

```bash
uv run --frozen braillebench --output-dir datasets/braillebench
uv run --frozen braillebench --task-ids grade-2-5 --output-dir datasets/smoke
uv run --frozen braillebench --limit 2 --output-dir datasets/demo --overwrite
uv run --frozen python checks/check.py datasets/braillebench
```

For offline generation add `--upstream-dir /absolute/path/to/BrailleBench` pointing at
the pinned checkout. `--split parity` is an alias for `--split grade-2`: parity
uses all 44 images. Existing task files must match the current template, image
hash and labels before reuse. Inspect a mismatch before using `--overwrite`.
Use an empty directory when switching subsets. The upstream repo has no explicit
dataset redistribution license at this revision. The adapter retrieves source
files on demand. The [dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/414)
uses checksum-pinned build inputs instead of redistributing images and labels.
[checks/export_registry.py](checks/export_registry.py) writes `prepare_oracle.py`
beside the registry's `dataset.toml`. Run `python3 prepare_oracle.py` there before
using the registry oracle. Locally generated tasks already include oracle files. The [Docker regression run](https://github.com/2018cx/adapters/actions/runs/51978473796)
passed 44/44 for both the local and registry layouts. A [repeat at 0159e62](https://github.com/2018cx/adapters/actions/runs/52036166831) also scored 44/44 on each layout. With a stale reward of 1
and no submitted answer, the verifier wrote 0.

## Comparison with Original Benchmark (Parity)

The same `braillebench-vision@0.1.0` client called `gpt-5.4-2026-03-05` on all 44 images per run.
Each call used a fresh context, one image at high detail, medium reasoning, no tools,
the API defaults for temperature and generation length, and a 600 s HTTP timeout.
Five pilot pairs are separate from the runs below.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
| --- | --- | --- | --- | --- | --- | --- |
| braillebench-vision@0.1.0 | gpt-5.4-2026-03-05 | exact_match | 4 | 44 (100%) | 0.022727 ± 0.000000 | 0.011364 ± 0.006561 |
| braillebench-vision@0.1.0 | gpt-5.4-2026-03-05 | normalized_edit_similarity | 4 | 44 (100%) | 0.211620 ± 0.002485 | 0.198024 ± 0.005901 |
| braillebench-vision@0.1.0 | gpt-5.4-2026-03-05 | normalized_cer | 4 | 44 (100%) | 0.896844 ± 0.021074 | 0.938392 ± 0.010275 |
| braillebench-vision@0.1.0 | gpt-5.4-2026-03-05 | cer | 4 | 44 (100%) | 0.912226 ± 0.022459 | 0.953853 ± 0.008887 |
| braillebench-vision@0.1.0 | gpt-5.4-2026-03-05 | capped_macro_cer | 4 | 44 (100%) | 0.829078 ± 0.002973 | 0.851510 ± 0.008928 |
| braillebench-vision@0.1.0 | gpt-5.4-2026-03-05 | normalized_capped_macro_cer | 4 | 44 (100%) | 0.814839 ± 0.002158 | 0.832691 ± 0.006352 |

**All six run ranges overlap across four complete rounds.** The direct runner
scored 1/44 in each round. Harbor scored 0/44, 1/44, 0/44 and 1/44. The paired
run-level MSE is 0.00025826. All six exact matches were on grade-2-221,
so exact match alone has limited resolution here.

We added round 3 after the two corpus character error rates (CERs) had
disjoint ranges in rounds 1 and 2. Raw CER overlapped after round 3.
The closest normalized CER endpoints still differed by one edit over
3,153 characters. We then ran one final full round with the same configuration.
The [per-run values](checks/ocr_results.json) retain all four rounds.

| Corpus metric | Direct range | Harbor range | Intersection |
| --- | --- | --- | --- |
| CER | 0.868379 to 0.962892 | 0.934665 to 0.977482 | 0.934665 to 0.962892 |
| Normalized CER | 0.855376 to 0.944497 | 0.919759 to 0.967650 | 0.919759 to 0.944497 |

### Where the errors occur

Exact match is the task reward. We also applied the upstream OCR scorer to
all 352 saved predictions. Normalized edit similarity gives each image equal
weight: one minus normalized-string edit distance divided by the longer string
length. Corpus CER divides total edits by total reference characters. A long
explanation can add more edits than the reference has characters. The two
post-hoc capped rows instead average `min(1, edits / reference characters)`
over images, before and after normalization. Each image contributes at most
1/44 per run.

| Across four runs | Direct | Harbor |
| --- | ---: | ---: |
| Output characters | 11,531 | 11,934 |
| Abstention prefixes | 28 | 34 |
| Introductions to a proposed reading | 8 | 10 |
| Raw edits / reference characters | 11,505 / 12,612 | 12,030 / 12,612 |
| Normalized edits / reference characters | 11,311 / 12,612 | 11,835 / 12,612 |

The [per-image table](checks/per_image.csv) accounts for the higher Harbor
mean CER. In the 59 pairs with an abstention or preamble on either side,
Harbor had 682 more raw edits and 678 more normalized edits. In the other
117 pairs it had 157 fewer raw edits and 154 fewer normalized edits. These
[prefix flags](checks/ocr_metrics.py) describe output style, not API refusal
codes. All text contributes to scoring.

Request hashes agreed in all 176 pairs, and all 352 response-ID hashes were
distinct. Both clients apply the same `strip()`. We replayed each saved
prediction with padded whitespace through both paths using a mocked API.
All 352 replays returned identical answer bytes. Scoring fixed predictions
against the original labels or the Harbor targets gave identical OCR metrics.

### Repeated-image check

Image 182 accounted for 318 of the 424 extra raw edits in the first two
rounds. A separate check on this image reversed the direction of the
abstention difference: the direct and Harbor counts went from 0/2 and 2/2
to 6/10 and 4/10 in ten fresh pairs. The input digest, model snapshot
and prefix rule were unchanged. Both paths scored 0/10 exact. This shows
that the same input can elicit both a transcription attempt and an abstention
on either path. We kept these targeted repeats separate from all full rounds.

[Per-call diagnostics](checks/repeat_182.csv) |
[Runner](https://github.com/2018cx/adapters/blob/6e660da538a00be691fbd3011fe92ab6cb1f9034/repeat182.py) |
[Five two-pair shards](https://github.com/2018cx/adapters/actions/runs/52035182821)

### Records and reproduction

[Adapter PR](https://github.com/harbor-index/adapters/pull/157) |
[Hugging Face results](https://huggingface.co/datasets/harbor-index/parity-experiments-1/discussions/12) |
[Tracking PR](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/408) |
[Pinned archive and metrics](https://huggingface.co/datasets/harbor-index/parity-experiments-1/tree/c88cf832c4255f6b1213bedce2d00f51c6a7104c/adapters/braillebench) |
[Rounds 1 and 2](https://github.com/2018cx/adapters/actions/runs/51971348347) |
[Round 3](https://github.com/2018cx/adapters/actions/runs/52038229335) |
[Round 4](https://github.com/2018cx/adapters/actions/runs/52039999890) |
[Runner](https://github.com/2018cx/adapters/blob/fb4ef00/braille_full.py) |
[Download the run records](https://huggingface.co/datasets/harbor-index/parity-experiments-1/resolve/c88cf832c4255f6b1213bedce2d00f51c6a7104c/adapters/braillebench/BrailleBench-G2-audit.zip)

Archive SHA-256: `4c68826a7354e9a4e50bbb046e78e846a66000028e964294529a92da76d79bde`.

The [workflow runner](https://github.com/2018cx/adapters/blob/fb4ef00/braille_full.py#L69-L128)
split each round into eight shards and ran the two paths concurrently.
The [local direct runner](src/braillebench/original.py) processes the same
44 pinned PNGs serially. Both pass the original bytes to
[`vision.transcribe`](src/braillebench/vision.py) and compare the stripped
text to the unchanged ground truth. The manifest and the Python syntax trees
of `vision.py`, `original.py` and `agent.py` match the workflow revision
`fb4ef00`. The scheduling and receipt formats differ.

To check the records offline, unzip the bundle and pass the extracted adapter directory:

```bash
uv run --frozen python checks/verify_runs.py datasets/braillebench /path/to/adapters/braillebench
```

To reproduce the continuous metrics offline, point `upstream` at the pinned
checkout below. Install the scorer dependency once before working offline.

```bash
uv run --no-project --with sacrebleu python checks/ocr_metrics.py /path/to/adapters/braillebench datasets/braillebench upstream --runs 4 --breakdown /tmp/per_image.csv
diff checks/per_image.csv /tmp/per_image.csv
uv run --no-project --with harbor==0.29.0 python checks/test_transport.py datasets/braillebench /path/to/adapters/braillebench
```

To repeat the calls, check out the pinned source, set OPENAI_API_KEY on the host,
and use a fresh directory for each run. The two commands inside the loop incur
API charges. Both use the same prompt and source image bytes.

```bash
git clone https://github.com/Kartik0806/BrailleBench.git upstream
git -C upstream checkout 04a075a3cea8a72d635e5ea9dbe142c0673ebb1f
uv run --frozen braillebench --split parity --output-dir datasets/parity --upstream-dir upstream
for i in 1 2 3 4; do
  uv run --frozen python -m braillebench.original --upstream-dir upstream --run-dir runs/direct-$i --execute &
  direct=$!
  PYTHONPATH="$PWD/src" harbor run -p "$PWD/datasets/parity" -e docker --jobs-dir "$PWD/jobs" --job-name g2-$i --agent-import-path braillebench.agent:BrailleAgent -m openai/gpt-5.4-2026-03-05 -n 2 --max-retries 0
  wait "$direct"
done
```

## Notes & Caveats

The direct path reads the PNG from the original dataset. The Harbor path downloads
the same bytes from the task environment. The parity agent uses the first line of the
instruction as its prompt. Neither parity path sends the remaining lines about
file handling, spelling, punctuation or the ban on explanations. Both strip
surrounding whitespace and score all other prose, including preambles and
abstentions. A model given the full instruction may respond differently.
The parity client makes a single HTTP request with a 600 s timeout and no retry.
An API failure produces no score. The retained records include the response-ID hash,
input hash, prediction, usage and score for every completed call.

**GPT-6.3 Astra Medium achieved 27.27% exact match (12/44)** in a separate
host-side Codex CLI difficulty screen. Each `codex exec` ran in a new temporary
directory with only `image.png`, the adapter prompt and an instruction to use
only the attachment. We disabled shell tools, web search, memory reads and
subagents. Each accepted session had one completed turn and no tool events.
Replaying the raw final messages against the verifier reproduced 12/44.
The screening script also removed trailing notes from ten messages. This left
strict accuracy unchanged; normalized match on extracted text was 15/44.

The Astra screen is informational. The following experiment tests a standard
CLI inside Harbor.

### Standard Harbor agent: OpenCode

Harbor 0.29.0 ran its built-in `-a opencode` agent (OpenCode 1.19.6) with
`openai/gpt-5.4-2026-03-05`, medium reasoning, the full task instruction,
local tools and a 900 s agent deadline. Each of the 44 images had at least
nine completed model steps. **OpenCode produced 15 exact transcriptions**
across 15 distinct images, compared with just one distinct exact hit in
the single-turn experiments. The CLI has tools and a different prompt, so
these observations are separate from the paired comparison.

| Coverage | Scored | Exact | Other scored | Unscored |
| --- | ---: | ---: | ---: | ---: |
| First execution per image | 32 | 15 | 17 | 12 |
| Including recovery of unscored attempts | 34 | 15 | 19 | 10 |

The first execution for each image starts at its first trial with model steps.
Twelve reached the time limit. We kept every scored result, including a zero
for a completed turn with no answer file. Recovery added two verified scores.
The [attempt ledger](checks/opencode.csv) includes startup errors, timeouts
and API quota interruptions with empty rewards. The table reports verified counts and keeps the full 44-image denominator visible.

For this test only, the [runner](https://github.com/2018cx/adapters/blob/5a4ba08a32e67150c2eba7bc0c0f301f3c36f87d/standard_g2.py)
preinstalled the checksum-pinned CLI at build time and changed the agent
allowlist from empty to `api.openai.com` in temporary copies. Web search,
automatic updates and model discovery were disabled. The photos, task text,
reference files and separate verifier stayed unchanged. The default tasks
keep their empty allowlist.

[First image](https://github.com/2018cx/adapters/actions/runs/52035994084) |
[Other 43 images](https://github.com/2018cx/adapters/actions/runs/52037912288) |
[Recovery runner](https://github.com/2018cx/adapters/blob/090ec02/standard_g2.py).
Each ledger run ID resolves under `https://github.com/2018cx/adapters/actions/runs/<run>`.
Recheck the 44-image coverage and every awarded score offline by comparing
the answer SHA-256 with the three accepted byte strings for each target:

```bash
uv run --frozen python checks/verify_cli.py datasets/braillebench
```

## Installation / Prerequisites

Use Python 3.12+, uv, Harbor and Docker Compose. Run the commands below from
`src/braillebench`. Task generation uses only the Python standard library.

```bash
uv sync --frozen
uv tool install harbor==0.29.0
```

## Troubleshooting

If an upstream hash check fails, verify the revision and download the file again.
On older Harbor releases pass an absolute jobs directory to keep Docker Compose
from resolving artifact paths relative to the verifier build directory.
The verifier script delegates the reward write to grade.py at /logs/verifier/reward.txt.

## Citation

```bibtex
@article{jangra2026braillebench,
  title={Learning to Read Braille: Benchmarking and Improving Braille Recognition Capabilities of VLMs},
  author={Jangra, Kartik and Gawane, Atharva and Pulipaka, Siddharth and Karah, Hemachandran and Dabre, Raj},
  journal={arXiv preprint arXiv:2610.36195},
  year={2026}
}
```

## Authors & Contributions

Kartik Jangra, Atharva Gawane, Siddharth Pulipaka, Hemachandran Karah and Raj Dabre
created the original benchmark. Xiao Cui developed the Harbor adapter with AI assistance.
