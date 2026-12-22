# ClassEval → Harbor Adapter

## Overview

This adapter emits ClassEval's Python class-generation tasks for Harbor. It pins
upstream commit `eaeac44d0d5dcd8a95feec50726d66fedc73a98f` and verifies SHA-256
checksums before using its data or evaluator. This is a local contribution
prototype: maintainer acceptance/claim, parity and registry publication are pending.

## What is ClassEval?

[ClassEval](https://github.com/FudanSELab/ClassEval) contains 100 manually written
Python class-level tasks and 410 methods. Each task provides a skeleton,
reference implementation, original unit tests and a list of test classes.
[Paper](https://arxiv.org/abs/2308.01861).

Upstream software is MIT licensed. **The dataset is CC BY-NC 4.0**, as explicitly
stated in the upstream README. Using this converter does not grant broader data
rights. Confirm Harbor's acceptance of that data license before publication.

## Adapter Features

- Generates all 100 upstream tasks with `--split full` for diagnosis.
- Adapts the holistic class-generation setting only. Upstream incremental and
  compositional generation strategies are outside this adapter's scope.
- The default `verified` split excludes six documented upstream problem tasks,
  producing 94 tasks. `--split parity` currently selects the same 94 tasks.
- Preserves original skeletons, assertions, reference implementations and test
  class lists. Executes the pinned upstream `AutoTest` code for
  five-second test-class timeouts and success classification.
- Reward is binary class-level pass@1: every upstream-declared test class must
  be successful, including nonzero tests. Upstream-provided imports are available; a submitted
  Python module is compiled without rewriting its source.
- Keeps references and tests outside the agent build context. The agent sees
  only the skeleton, instructions and environment dependencies.
- Downloads only five checksum-pinned upstream files when no local checkout is
  supplied. No generated benchmark data is checked into the adapter repository.
- Pins Python runtime dependencies and four NLTK resources. No model API is
  used for conversion or Oracle verification.

## Generated Task Structure

```text
classeval-<id>/
├── task.toml
├── instruction.md
├── NOTICE.md
├── provenance.json
├── environment/
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── install_nltk_data.py
│   ├── nltk_resources.json
│   └── solution.py             # original skeleton only
├── solution/
│   ├── solve.sh
│   └── solution.py             # original reference, mounted for oracle only
└── tests/
    ├── Dockerfile              # isolated verifier build
    ├── DATA_LICENSE.txt
    ├── test.sh
    ├── grade.py
    ├── task_data.json
    ├── test_code.txt           # original assertions
    └── upstream/              # original evaluator and MIT license
```

## Run Evaluation / Harness

**Registry status:** unpublished. No registry command is available until the
team accepts the license, approves the contribution and publishes the dataset.

From the adapter repository root, after generating tasks:

```bash
harbor run -c src/classeval/run_classeval.yaml
# One task:
harbor run -p datasets/classeval/classeval-1 -a oracle -n 1
# Negative control (unchanged skeletons must not pass):
harbor run -p datasets/classeval -a nop -n 2
```

Use Docker or a team-provided environment. The reference YAML defaults to
Oracle. No model credentials are needed for Oracle or nop.

## Usage: Create Task Directories

From `src/classeval/`:

```bash
uv sync --locked
uv run --locked pytest -q
uv run classeval --output-dir ../../datasets/classeval
# Offline generation using a checkout at the pinned commit:
uv run classeval --upstream-dir /path/to/ClassEval --output-dir ../../datasets/classeval
# Individual task/debugging:
uv run classeval --task-ids ClassEval_1 --output-dir /tmp/classeval-one
# Diagnostic conversion including excluded upstream tasks:
uv run classeval --split full --output-dir /tmp/classeval-all-100
# Same 94-task scope proposed for parity (not yet approved):
uv run classeval --split parity --output-dir /tmp/classeval-parity
```

Use `--limit N` for a small development run, `--cache-dir PATH` to control
download storage, and `--overwrite` to replace selected generated task folders.
Unknown or excluded IDs cause an error. Existing output is preserved unless
overwrite is explicitly requested.

## Comparison with Original Benchmark (Parity)

**Not run.** No agent/model plan has been approved and no paid inference has
been started. `parity_experiment.json` is intentionally an empty array; the
final-review validator correctly reports this as incomplete evidence.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| Pending approval | Pending approval | Class-level pass@1 | 0 | Proposed: 94 | Not run | Not run |

Original scoring reproduction uses the pinned upstream
`classeval_evaluation/test_pipeline.py`. The file verifier uses the same upstream assertions and success criteria,
but does not apply chat-output extraction or implicit decorator rewriting to
an already-saved Python file. For the live-agent comparison, both sides must
use this same file handling. `scripts/score_original.py` accepts the upstream
JSON schema, but each `predict[0]` must contain the contents of a single Python
submission file, not a raw chat completion or Markdown-wrapped answer. Do not
use it to reproduce chat evaluation; use the pinned upstream chat evaluator
for that. The scorer does not modify the upstream checkout.

Saved-prediction scoring reproduction (this does not run an agent or constitute
an original-side parity experiment):

```bash
PYTHONPATH=src uv run python scripts/score_original.py \
  --predictions /path/to/predictions.json \
  --upstream-dir /path/to/ClassEval \
  --output-dir /path/to/original-rescoring \
  --python /path/to/evaluation-venv/bin/python
```

The evaluation interpreter must contain the pinned dependencies from
`src/classeval/task-template/environment/requirements.txt` and use the same
checksum-pinned NLTK resources as the container.

Original-side agent integration is Scenario 2: the original project has LLM
generation scripts, but no native Codex/Claude-Code agent runner. Before parity,
add the selected, pinned CLI agent to an upstream fork and match its prompt,
tools, installation, working directory, network policy, timeout and budget with
the Harbor side. Tell the agent on both sides that only the self-contained
`/app/solution.py` is graded and that any added helpers must live in that file.

Proposed execution, subject to team approval: sanity on 5–10 identical tasks on
both sides, then one full 94-task run on each side, then expand symmetrically to
three runs per side. Report raw run scores, mean and **sample SEM**. Ranges must
overlap under the adapter contract. No parity scores, PR URLs or approvals are
fabricated in this prototype.

## Notes & Caveats

Exclusions are encoded in `src/classeval/exclusions.json`, with original tests
left unchanged:

| Task | Class | Reason |
|------|-------|--------|
| ClassEval_17 | CalendarUtil | A test expects a fixed January 2024 event to be in the future. |
| ClassEval_48 | IpUtil | An assertion expects an external hostname specific to the author's machine. |
| ClassEval_51 | KappaCalculator | Exact-float equality assertions differ at machine precision. |
| ClassEval_58 | MinesweeperGame | Random placement can put two mines in one cell; original reference failed one probe and passed another. |
| ClassEval_69 | PDFHandler | Declared base test class has zero tests; upstream classifies that as an error. |
| ClassEval_97 | Words2Numbers | A declared test-class name has leading whitespace. |

The full diagnostic split is convertible but is **not** claimed Oracle-clean.
This subset must be disclosed in every result; its scores are not the original
100-task benchmark score.

Original starter skeletons for tasks 22, 43 and 46 have quote/syntax defects.
They remain unedited in the instruction and starter file; implementing the
described class includes correcting starter syntax. Reference code and test
assertions remain unedited.

Python 3.11.13 and the pinned runtime dependencies differ from the historical
upstream recommendation of Python 3.8. Both parity sides must use the same
recorded environment. Four NLTK resources are installed at image-build time;
runtime evaluation is offline. The verifier runs as an ordinary user (the
`nobody` account when launched as root), so upstream read-only file assertions
retain their meaning. Both parity sides must use the same privilege policy.
The unmodified ClassEval_52 reference is retained; its Oracle-only input
drops the three download calls that upstream chat extraction previously
removed, using the same resources already bundled in the offline image.
Submitted files do not go through this Oracle preparation.
The revised task runs verification in a separate, offline image; Harbor
transfers only the submitted `/app/solution.py`. Both images pin the
same Python base manifest and use identical grader dependency pins.
Generated tasks keep attribution in `NOTICE.md` and the verifier's
`tests/DATA_LICENSE.txt`, not in the agent image. A wrong or absent answer
writes a zero reward; verifier setup or input failures exit with no reward.

The local authoring run uses Harbor 0.26.0 and adapter-contract checkout
`7b4df9deb2381ae32f26e6cebec06aaa2975dc56`. Local upstream probes are
separate from Harbor container Oracle evidence. Historical (before verifier separation) local Harbor container
Oracle: **94/94 passed, 0 exceptions, 2,102 original tests**. Final nop negative
control: **2/2 starters scored 0, 0 exceptions**. An earlier root-privileged
attempt scored 93/94 because root bypassed the read-only-file assertions in task
50; it is retained separately. The final complete regression uses ordinary-user
grading for every task. These results establish reference/verifier execution,
not agent parity. See the accompanying delivery report for raw job paths.

For the verifier-isolation revision, the grading entry point was retested
outside Harbor with pinned Python 3.11.13 and the exact runtime dependencies:
94/94 reference solutions passed (2,102 original tests), and both unchanged
skeleton controls scored zero. The eight adapter regression tests passed,
including missing verifier inputs leaving no reward. Harbor 0.26.0 accepted
the separate-verifier configuration for all 94 generated tasks. End-to-end
A subsequent Docker run with the separate-verifier configuration at
`d3a8fafd17da456a16f2d32ed548d5ff4f6ae98a` (December 20, 2026) completed
**94/94 reference tasks with reward 1.0**, executing 2,102 upstream tests
with zero runtime exceptions or retries in 18m 47s. A separate ClassEval_1
nop control scored zero. See [validation](validation/README.md#december-20-separate-verifier-docker-regression)
for the run details. This establishes reference execution and artifact transfer
with the configured offline verifier, not an adversarial isolation test or model parity.
The prompt and local verification/score scripts were clarified in the later
`ff42637` revision; those changes were checked with 12 local tests rather
than attributed to the earlier Docker run.

## Installation / Prerequisites

- Python 3.11+ and uv for task conversion.
- Harbor CLI; authoring run used 0.26.0.
- Docker with Compose and Buildx, or an approved cloud environment, for Harbor.
- Internet access during dependency/image preparation and initial source
  download. Existing checksum-valid local sources work offline.
- Noncommercial-use compliance with upstream data terms.

The converter has no third-party runtime dependencies. The task environment
installs only pinned evaluation dependencies; no GPU or inference stack is
required.

From the adapter directory, run the regression tests with:

```bash
uv run --locked python -m unittest discover -s tests -v
```

The default test run fetches and checksum-verifies the pinned upstream inputs
on first use, then reuses the cache. An existing verified checkout can be
selected with `CLASSEVAL_UPSTREAM`; it is not required.

## Troubleshooting

- Checksum mismatch: obtain the exact pinned upstream commit; do not disable
  checks or silently accept changed upstream data.
- Existing task error: choose an empty output or explicitly use `--overwrite`.
- Oracle failure: read `verifier/details.json` and `unittest.log`; a zero-test
  class is a failure, never a successful solution.
- Docker resolution/build failure: verify the container runtime's DNS and
  outbound access before interpreting benchmark scores.
- Cold-import five-second timeout: preserve the failure and check the exact
  environment; do not silently increase upstream test-class timeout.

## Citation

```bibtex
@misc{du2023classeval,
  title={ClassEval: A Manually-Crafted Benchmark for Evaluating LLMs on Class-level Code Generation},
  author={Xueying Du and Mingwei Liu and Kaixin Wang and Hanlin Wang and Junwei Liu and Yixuan Chen and Jiayi Feng and Chaofeng Sha and Xin Peng and Yiling Lou},
  year={2023},
  eprint={2308.01861},
  archivePrefix={arXiv},
  primaryClass={cs.CL}
}
```

## Authors & Contributions

Adapter: Wenyan LI (GitHub: @anonymousguestme-ctrl).

Original benchmark and task authors: Xueying Du, Mingwei Liu, Kaixin Wang,
Hanlin Wang, Junwei Liu, Yixuan Chen, Jiayi Feng, Chaofeng Sha, Xin Peng and
Yiling Lou. The adapter preserves their attribution in generated task metadata.
