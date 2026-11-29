# Offline reproduction

Use Linux with Docker and Compose. The checked execution used Harbor 0.27.0,
Python 3.12.3 on the WSL host, and Python 3.12.12 in the pinned container image.
Use Linux-native storage for generated tasks and Docker data. No API key is needed.

## Inputs and installation

From this repository's root, choose clean paths for the released source and data:

```bash
git clone https://github.com/microsoft/WTM-Bench.git ../WTM-Bench
git -C ../WTM-Bench checkout 83d45ae601f3241ac7246613c67b765e48f93c06
curl -fL https://huggingface.co/datasets/prose-ms/wtm-bench/resolve/c565125154df4a197611847d4a3197909f75d9b4/enronfuse_bench.parquet -o ../wtm-bench.parquet
uv venv --python 3.12 .venv-wtm
uv pip install --python .venv-wtm/bin/python -e src/wtm-bench \
  harbor==0.27.0 openai==3.60.0 pandas==3.1.1 numpy==2.5.5 \
  openpyxl==3.1.5 formulas==1.3.4
export PATH="$PWD/.venv-wtm/bin:$PATH"
export HARBOR_TELEMETRY=0
export BUILDX_NO_DEFAULT_ATTESTATIONS=1
export PYTHONUTF8=1
```

The generator verifies the parquet SHA-256
`1961714a5f0f1fc20ecee864325fa2e0ad4a22e57665888938f998631235c882`,
all 150 Level 5 IDs, the executor/grader/harness source hashes, and each workbook
hash against `src/wtm_bench/source-lock.json`. It does not regenerate the corpus.

The adapter alone can also be installed with `cd src/wtm-bench && uv sync --locked`.
The additional dependencies above are needed for the native offline checks and
Harbor CLI, not for task generation.

## Generate and run

Start with the chart/pivot prototype, then generate all tasks in a clean directory:

```bash
wtm-bench --upstream-dir ../WTM-Bench --bench-parquet ../wtm-bench.parquet \
  --task-ids Backward_EnronFuse.2320 Backward_EnronFuse.2638 \
  --output-dir datasets/wtm-prototype
harbor run -p datasets/wtm-prototype -a oracle -n 2 --no-delete --job-name wtm-prototype

wtm-bench --upstream-dir ../WTM-Bench --bench-parquet ../wtm-bench.parquet \
  --output-dir datasets/wtm-bench
python src/wtm-bench/scripts/audit_tasks.py --tasks-dir datasets/wtm-bench \
  --upstream-dir ../WTM-Bench --bench-parquet ../wtm-bench.parquet
harbor run -p datasets/wtm-bench -a oracle -n 6 --no-delete --job-name wtm-full
python src/wtm-bench/scripts/summarize_oracles.py --tasks-dir datasets/wtm-bench \
  --jobs-dir jobs/wtm-full --output oracle-results.json
```

The last command deliberately exits nonzero unless all 150 expected tasks have
reward exactly 1.0, no exceptions, successful recorded oracle operations, and a
checksum matching the final generated task. The pinned source issues remain
failures of this gate; they are not removed or treated as passing.

`--limit`, `--task-ids`, and guarded `--overwrite` support local debugging. Task
names are `microsoft/wtm-bench-<number>` and map directly to
`Backward_EnronFuse.<number>`. Preserve the generated manifest with the run.

## Generate the proposed parity sample

The installed CLI reads the single packaged
[parity-subset.json](../src/wtm_bench/parity-subset.json), including when run from
outside this checkout. With the pinned inputs, choose a clean directory:

```bash
wtm-bench --split parity --upstream-dir /path/to/pinned/WTM-Bench \
  --bench-parquet /path/to/pinned/enronfuse_bench.parquet \
  --output-dir /tmp/wtm-parity
```

This generates exactly the 15 proposed IDs. `--split parity` rejects `--task-ids`
and `--limit`. Omitting `--split`, or using `--split bench`, retains the 150-task
default and the existing custom-ID/limit behavior. The [plan](parity-plan.md)
describes selection and the separate per-metric run-range matching rule. Generation
does not run a model. See [installed-wheel validation](parity-cli-validation.md)
for the actual commands and results from this update.

## Native grading and Harbor controls

```bash
python src/wtm-bench/scripts/check_grading.py --upstream-dir ../WTM-Bench \
  --output-dir checks/native
python src/wtm-bench/scripts/reproduce_source_issues.py --upstream-dir ../WTM-Bench \
  --output-dir checks/source-issues
python src/wtm-bench/scripts/check_harbor_controls.py prepare \
  --tasks-dir datasets/wtm-bench --native-dir checks/native \
  --output-dir datasets/wtm-controls
harbor run -p datasets/wtm-controls -a oracle -n 1 --no-delete --job-name wtm-controls
python src/wtm-bench/scripts/check_harbor_controls.py inspect \
  --tasks-dir datasets/wtm-controls --jobs-dir jobs/wtm-controls \
  --output harbor-control-results.json
python -m unittest discover -s scripts/tests
python scripts/validate_adapter.py src/wtm-bench --output validator-report.md
uv build src/wtm-bench --out-dir /tmp/wtm-build
```

The controls are separate diagnostic tasks, not additions to or exclusions from the
150-task split. Native checks script only chat responses; the upstream loop executes
every tool and supplies its own success flags. They cover nine execution cases.
The six Harbor controls reuse those executed programs and their measured workbook
expectations, including missing and invalid output.

The structural validator currently reports missing `parity_experiment.json` because
no parity experiment exists. Its reward-writer warning is a static scan limitation:
`test.sh` calls `verify.py`, which writes `/logs/verifier/reward.txt`. These findings
must remain explicit rather than adding invented parity results to satisfy a scan.

## Layout and security scope

The original structured prompt, sheet context, and input workbook remain unchanged.
The generic Harbor instruction adds only the working-file location/alias. Agent
containers receive read-only input/prompt mounts and work on a copy. The image
contains the pinned executor and replay code, not reference workbooks. Private
initial/target workbooks are mounted only in the separate verifier. Harbor restores
the submitted workbook at its original artifact source path in that verifier.

Oracle operations are actual workbook edits, with 40 minimized public replay
programs, 82 locally developed formula/chart/formatting programs, 27 input-derived
pivot programs, and one retained failing public candidate for `.1419`. Published
rollout paths/line numbers are development provenance, not a claim that every final
program is verbatim from that rollout. Recipe `status` fields preserve the pre-run
development snapshot; the final per-task report records actual validation results.
The generated `solution/` is supplied only
to the oracle agent; it is not in the agent image. No oracle reads targets, embeds
a whole answer workbook, or writes a reward. Reference fixtures supplied layout
and formula definitions during development; the `.1682` missing constant is
explicitly documented in the source-issue report.

Runtime validation covers local Linux Docker Compose. Relative fixture bind mounts
need equivalent support before using a different provider. Network access is public,
as with the unrestricted upstream executor; this does not prevent a network-capable
agent from independently fetching public benchmark answers. No claim of resistance
to internet-based answer retrieval is made.

The MIT code notice and CDLA-Permissive-2.0 data license accompany the reused assets.
Generated workbooks, full prompts/traces, and cached datasets are kept out of this PR.

Text hashes use the canonical LF bytes in the pinned Git commit. The generator
normalizes CRLF checkout line endings when checking/copying text, without changing
code, prompts, or binary workbook files. Generated text is LF on both Windows and
Linux. The `.gitattributes` file preserves this convention in the contribution.

Local Docker 29.1.3/Compose 2.40.3 encountered a layer-export race when Harbor's
default cleanup pruned images concurrently with another build. `--no-delete` uses
Harbor's supported cleanup path that removes containers/networks but retains cached
images; it changes no submitted workbook or grading behavior. The final run uses
that option. Earlier failed/interrupted diagnostic jobs remain local and do not
contribute to its denominator.
