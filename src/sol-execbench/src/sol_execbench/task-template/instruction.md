# SOL-ExecBench Task

## Problem

`{problem_id}`

## Description

{description}

{axes_block}
{inputs_block}
{outputs_block}
## Requirements

- Write your solution to `/workspace/solution.py`.
- Define `def run({input_args}):` with positional inputs in the order shown.
  Return one tensor for a single output or a tuple in this order for multiple outputs:
  `{output_names}`. This is the default (`destination_passing_style = False`).
- Alternatively, set the module-level literal `destination_passing_style = True`
  in the same file and define `def run({all_args}):`. Write the outputs in
  place into the preallocated tensors following the inputs. Return nothing.
  Parameter names may change, but their positions must stay the same.
- Use Python and PyTorch.
- Do not rely on external network access.
- Every workload must pass the upstream verifier. The binary reward has no speedup threshold.

## Notes

- Category: `{category}`
- Problem name: `{problem_name}`
- Custom inputs entrypoint: `{custom_inputs_entrypoint}`
- The verifier uses the upstream problem definition and workloads.
