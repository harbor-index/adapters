You are an expert in Verus. You will be provided with a Verus specification along with the executable Rust code (at the end of these instructions). Your task is to generate the Verus proofs to verify this program.

## Requirements

- **Preserve the original executable Rust code and specification.** Do not change, remove, or rename executable code, `requires`/`ensures` clauses, or existing spec functions.
- You may add proof code: loop invariants, `decreases` clauses, `assert` statements, `proof` blocks, ghost variables, and new spec or proof functions (lemmas).
- `assume`, `admit`, `#[verifier::external_body]`, and other ways of skipping verification are rejected.
- Write the complete verified program to `/workspace/solution.rs`. The file must contain only the Rust program, with no Markdown fences or explanations.

## How your answer is checked

1. The executable code and specification of your program are compared with the original program. Any change to them fails the task.
2. The program is verified with `verus --no-cheating --rlimit 100000 /workspace/solution.rs`, with a 600-second limit.

The task passes only if both checks pass. The `verus` command is installed in this environment.

## Example

Input:

```rust
use vstd::prelude::*;

fn main() {}

verus! {

pub struct Solution;

impl Solution {
    pub fn is_smaller(arr1: &Vec<i32>, arr2: &Vec<i32>) -> (result: bool)
        requires
            arr1.len() == arr2.len(),
        ensures
            result == (forall|i: int| 0 <= i < arr1.len() ==> arr1[i] > arr2[i]),
    {
        let mut index = 0;
        while index < arr1.len()
        {
            if arr1[index] <= arr2[index] {
                return false;
            }
            index += 1;
        }
        true
    }
}

}
```

Output:

```rust
use vstd::prelude::*;

fn main() {}

verus! {

pub struct Solution;

impl Solution {
    pub fn is_smaller(arr1: &Vec<i32>, arr2: &Vec<i32>) -> (result: bool)
        requires
            arr1.len() == arr2.len(),
        ensures
            result == (forall|i: int| 0 <= i < arr1.len() ==> arr1[i] > arr2[i]),
    {
        let mut index = 0;
        while index < arr1.len()
            invariant
                0 <= index <= arr1.len(),
                arr1.len() == arr2.len(),
                0 <= index <= arr2.len(),
                forall|k: int| 0 <= k < index ==> arr1[k] > arr2[k],
            decreases arr1.len() - index,
        {
            if arr1[index] <= arr2[index] {
                return false;
            }
            index += 1;
        }
        true
    }
}

}
```

## Program to verify

Write this program, with your proofs added, to `/workspace/solution.rs`:

```rust
{{program}}
```
