# Source of these files

Upstream's grader, copied from AgenticDataBench
(https://github.com/AgenticDataBench/AgenticDataBench, Apache-2.0, see LICENSE).

- `__init__.py`, `image.py`, `myjson.py`, `text.py`, `script/`: unchanged from
  `testbed/da_agent/evaluators/metrics/` at commit `926ca9e` (v1.2.3).
- `table.py`, `ml.py`: the files from `926ca9e` with one change each, also on the adapter's
  fork branch `harbor-adapter-v1.2.3`:
  - `table.py`: when the gold file has fewer than 5 rows and the output has more than 10
    other columns and more than 3 times as many as the gold file, columns are matched by
    name only. Otherwise one row holding many guesses matches a one-value gold file.
    Merged upstream in AgenticDataBench#9, after v1.2.3.
  - `ml.py`: `compare_model` keeps at most as many output rows per key as the gold file has,
    and counts the gold rows that found a match. Otherwise one correct row, repeated, hides
    the rows that are missing.
    AgenticDataBench#10 proposes the same rule upstream.

`../evaluate.py` follows `testbed/da_agent/evaluators/evaluation.py` at `926ca9e` (see
its docstring). `../da_utils.py` is `testbed/da_agent/envs/utils.py` at `926ca9e`,
unchanged (for `timeout`). `../../environment/image.py` is
`testbed/da_agent/configs/scripts/image.py` at `926ca9e` without the docstring's
reference link to its da-code origin (the agent sees this file); the code is unchanged.
