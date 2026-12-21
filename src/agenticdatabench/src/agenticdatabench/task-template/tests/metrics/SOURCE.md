# Source of these files

Upstream's grader, copied from AgenticDataBench
(https://github.com/AgenticDataBench/AgenticDataBench, Apache-2.0, see LICENSE).

- `__init__.py`, `ml.py`, `myjson.py`, `table.py`, `text.py`, `script/`: unchanged from
  `testbed/da_agent/evaluators/metrics/` at commit `b2a8336` (v1.2.2; the same as at
  `7587cd6`, v1.2.1).
- `image.py`: the file from `b2a8336` with two changes, made in three commits on the adapter's
  fork branch `harbor-adapter-v1.2.2`. Commit `b9c8f98`: the agent's result `.npy` is loaded
  with `load_untrusted_npy`, which unpickles only numpy arrays, dtypes and scalars.
  Upstream's `np.load(..., allow_pickle=True)` would run code from a crafted file in the
  grader. A file that doesn't load scores the numpy check 0, as a missing one does. The
  gold `.npy` files are still read with `np.load`, and every one of them also loads with
  `load_untrusted_npy`. Commit `f813ffe`: `test_image` pairs each output with its gold
  file by position when it gets one of each, instead of looking for the gold file's
  name (`result.png`) in the output's path, which the task's own file (`output.png`)
  doesn't contain; and `compare_image` scores 0 when the requested chart file is
  missing, instead of grading the plot data that `plot_process` writes beside it.
  Commit `4549c1a`: a chart file that can't be read scores 0 instead of raising.

`../evaluate.py` follows `testbed/da_agent/evaluators/evaluation.py` at `b2a8336` (see
its docstring). `../da_utils.py` is `testbed/da_agent/envs/utils.py` at `b2a8336`,
unchanged (for `timeout`). `../../environment/image.py` is
`testbed/da_agent/configs/scripts/image.py` at `b2a8336` without the docstring's
reference link to its da-code origin (the agent sees this file); the code is unchanged.
