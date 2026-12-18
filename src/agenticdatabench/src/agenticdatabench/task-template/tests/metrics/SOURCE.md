# Source of these files

Upstream's grader, copied from AgenticDataBench
(https://github.com/AgenticDataBench/AgenticDataBench, Apache-2.0, see LICENSE).

- `__init__.py`, `ml.py`, `myjson.py`, `text.py`, `script/`: unchanged from
  `testbed/da_agent/evaluators/metrics/` at commit `078b4f4`.
- `table.py`: the file from `078b4f4` with one change (commit `f29b8c8` on the adapter's
  fork branch `harbor-adapter-078b4f4`): `_numbers_close`, the row-matched comparison of
  checks with `key_columns`, compares only finite numbers with the tolerance, and an
  infinity matches only the same infinity. Upstream's |a - b| <= tol * max(|a|, |b|) is
  inf <= inf when either side is infinite, so an output cell of `inf` or `-inf` matched
  every gold number. Comparisons between finite numbers are unchanged, and no gold file
  at `078b4f4` holds an infinite number.
- `image.py`: the file from `078b4f4` with three changes on the adapter's fork branch
  `harbor-adapter-078b4f4`. Commit `5f8c229`: the agent's result `.npy` is loaded
  with `load_untrusted_npy`, which unpickles only numpy arrays, dtypes and scalars.
  Upstream's `np.load(..., allow_pickle=True)` would run code from a crafted file in the
  grader. A file that doesn't load scores the numpy check 0, as a missing one does. The
  gold `.npy` files are still read with `np.load`, and every one of them also loads with
  `load_untrusted_npy`. Commit `cbf10ad`: `test_image` pairs each output with its gold
  file by position when it gets one of each, instead of looking for the gold file's
  name (`result.png`) in the output's path, which the task's own file (`output.png`)
  doesn't contain; and `compare_image` scores 0 when the requested chart file is
  missing, instead of grading the plot data that `plot_process` writes beside it.
  Commit `01682e5`: a chart file that can't be read scores 0 instead of raising, which
  ended the grading of the task's other checks.

`../da_utils.py` is `testbed/da_agent/envs/utils.py` at `078b4f4`, unchanged (for
`timeout`). `../../environment/image.py` is `testbed/da_agent/configs/scripts/image.py`
at `078b4f4` without the docstring's reference link to its da-code origin (the agent
sees this file); the code is unchanged.
