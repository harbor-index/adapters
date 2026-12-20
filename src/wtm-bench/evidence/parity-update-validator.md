<!-- adapter-validation-bot -->
Adapter contract v1 (`docs/adapters.mdx`).

## ❌ Adapter Validation: `wtm-bench`

✅ 27 passed | ❌ 1 errors | ⚠️ 1 warnings

### Errors (must fix)

- ❌ **Required file missing**: Required file `parity_experiment.json` not found. — `src/wtm-bench/parity_experiment.json`

### Warnings (recommended)

- ⚠️ **Reward output**: `test.sh` should write reward to the verifier log directory (`/logs/verifier/reward.txt` on Linux; `C:\logs\verifier\reward.txt` on Windows). — `src/wtm-bench/src/wtm_bench/task-template/tests/test.sh`:1

<details>
<summary>Passed checks (27)</summary>

- ✅ `README.md` exists
- ✅ `adapter_metadata.json` exists
- ✅ `src/wtm_bench/` package exists
- ✅ `src/wtm_bench/adapter.py` exists
- ✅ `src/wtm_bench/main.py` exists
- ✅ `src/wtm_bench/task-template/` directory exists
- ✅ `src/wtm_bench/task-template/task.toml` exists
- ✅ `src/wtm_bench/task-template/instruction.md` exists
- ✅ `src/wtm_bench/task-template/environment/Dockerfile` exists
- ✅ `src/wtm_bench/task-template/tests/test.sh` exists
- ✅ `src/wtm_bench/task-template/solution/solve.sh` exists
- ✅ Template `[task].name` present
- ✅ Template `[task].authors` present
- ✅ `adapter_metadata.json` is valid JSON array
- ✅ README section `Overview` present
- ✅ README section `What is` present
- ✅ README section `Adapter Features` present
- ✅ README section `Generated Task Structure` present
- ✅ README section `Run Evaluation` present
- ✅ README section `Usage` present
- ✅ README section `Parity` present
- ✅ README section `Notes & Caveats` present
- ✅ README section `Installation / Prerequisites` present
- ✅ README section `Citation` present
- ✅ README section `Authors & Contributions` present
- ✅ Parity table column count correct
- ✅ No canary strings found

</details>
