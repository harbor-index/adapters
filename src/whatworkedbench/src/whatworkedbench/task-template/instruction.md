@PROMPT@

## Terminal interface

The public workflow is also available at /workspace/public.json. Use these commands from the terminal.

- `wwb status` shows your current measurements and remaining budget.
- `wwb observe_many MASK [MASK ...]` purchases a batch atomically.
- `wwb calculate_python script.py` runs a calculation in a fresh process with the current observations available as the variable `observations`. Use this command for numerical calculations.
- For `predictions_json`, use `wwb submit_diagnosis predictions.json` with a complete mask-to-utility object.
- For `estimator`, use `wwb submit_diagnosis ridge_main` or `wwb submit_diagnosis ridge_pair`. The service fits and records the chosen estimator.

Submit once. The measurements service retains your final submission.
