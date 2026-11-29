# Installed parity selector validation

The update was checked using Python 3.12.3, pyarrow 26.0.1, openpyxl 3.1.5,
and Harbor 0.27.0 for comparison with the existing task checksums. A fresh wheel
was installed in a clean virtual environment. The CLI ran outside the source
checkout with `PYTHONPATH` unset.

Results are in [parity-cli-validation.json](parity-cli-validation.json):

- `--split parity`: exactly the 15 recorded upstream IDs, no duplicates or missing
  tasks; five categories with three tasks each.
- Default generation: all 150 original IDs; the generation manifest is identical
  to the existing full manifest.
- Custom IDs with duplicates plus `--limit 1`: one numerically first selected ID,
  preserving the existing filter-then-limit behavior.
- `--split parity` with `--task-ids` or `--limit`: usage error (exit 2), before input
  reads or output creation.
- All 150 generated task checksums match the oracle evidence at
  `6470d9469359107f817b60b33754a3a15eb77372`; all 15 subset tasks match too.
- The wheel contains exactly one `wtm_bench/parity-subset.json`, byte-identical to
  the subset recorded in that commit. There is no second editable copy.

[Test output](parity-update-tests.txt): 12 focused selector tests and 12 repository
contract tests passed. [Validator output](parity-update-validator.md): 27 passed,
one error, one warning. The exact remaining findings are:

- **Required file missing**: Required file `parity_experiment.json` not found.
- **Reward output**: `test.sh` should write reward to the verifier log directory
  (`/logs/verifier/reward.txt` on Linux; `C:\logs\verifier\reward.txt` on Windows).

Parity has not run, so no parity result file was invented. The reward warning is
the existing static scan limitation: `test.sh` calls `verify.py`, which writes the
reward. This update changes selection and plan documentation, not scored behavior.
No new oracle run was needed: generated prompts, fixtures, runtime files, oracles,
and verifier files have the same task checksums as the existing run. Its measured
147 full-credit, two 0.8, and one 0.0 results remain unchanged.

## Actual commands

The following paths record the check as executed. For another machine, substitute
its checkout and clean temporary paths; pinned input installation is described in
[reproduction.md](reproduction.md).

```bash
adapter=/mnt/e/paper/harbor/wtm/adapters/src/wtm-bench
work=/tmp/wtm-parity-cli-approval
uv=/mnt/e/paper/harbor/wtm/.venv-linux/bin/uv
test ! -e "$work"
mkdir -p "$work/outside-checkout"
unset PYTHONPATH
export PYTHONUTF8=1
"$uv" build --wheel "$adapter" --out-dir "$work/wheels"
"$uv" venv --python /tmp/wtm-bench-venv/bin/python "$work/venv"
"$uv" pip install --python "$work/venv/bin/python" "$work"/wheels/*.whl
cd "$work/outside-checkout"
"$work/venv/bin/python" -m unittest discover -s "$adapter/tests" -v

"$work/venv/bin/wtm-bench" --split parity \
  --upstream-dir /mnt/e/paper/harbor/wtm/upstream-wtm \
  --bench-parquet /mnt/e/paper/harbor/wtm/hf-bench.parquet \
  --output-dir "$work/parity"
"$work/venv/bin/wtm-bench" \
  --upstream-dir /mnt/e/paper/harbor/wtm/upstream-wtm \
  --bench-parquet /mnt/e/paper/harbor/wtm/hf-bench.parquet \
  --output-dir "$work/full"
"$work/venv/bin/wtm-bench" \
  --task-ids Backward_EnronFuse.192 Backward_EnronFuse.131 Backward_EnronFuse.192 --limit 1 \
  --upstream-dir /mnt/e/paper/harbor/wtm/upstream-wtm \
  --bench-parquet /mnt/e/paper/harbor/wtm/hf-bench.parquet \
  --output-dir "$work/custom"

cd /mnt/e/paper/harbor/wtm/adapters
/tmp/wtm-bench-venv/bin/python -m unittest discover -s scripts/tests -v
/tmp/wtm-bench-venv/bin/python scripts/validate_adapter.py src/wtm-bench \
  --output /tmp/wtm-parity-cli-approval/validator-report.md
```

Test stdout/stderr and CLI stdout were redirected to the recorded local logs.
The validator exited 1 for the findings above. No model request, smoke run, formal
parity run, or dataset publication was performed.
