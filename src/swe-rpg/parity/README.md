# Reproduce the SWE-RPG comparison

The original benchmark has an evaluator for developer patches but no agent driver. This directory adds the driver and Modal launcher without bundling the upstream benchmark. The scripts load the authors' two evaluator modules and the dataset from a local checkout, after checking all three SHA-256 digests. `run_agent.py` implements the prompt, repository preparation, CLI command and patch grading. `run_agent_modal.py` runs the agent and verifier in separate sandboxes. `swe_agent.py` delegates the Harbor side to its installed Claude Code agent.

Use Python 3.12 with Harbor 0.27.0, Modal 1.6.4 and aiohttp 3.14.5. With the environment activated, start in the adapter directory and use a fresh workspace. The following commands prepare the 16 tasks without making inference calls.

```bash
export UPSTREAM="$PWD/../../SWE-RPG-Bench"
git clone https://github.com/Xin-Zhou-smu/SWE-RPG-Bench.git "$UPSTREAM"
git -C "$UPSTREAM" checkout --detach 688ed7918cbcabe6c9d9b9f393fad1053b286dd9
export PARITY_TASKS="$(mktemp -d)"
export PARITY_OUTPUT="$(mktemp -d)"
uv run swe-rpg --split parity --data-file "$UPSTREAM/data/benchmark.jsonl" --output-dir "$PARITY_TASKS"
cd parity
python settings.py
```

Configure Modal locally. Set `PARITY_GATEWAY_URL` to the HTTP origin of a local gateway that handles authentication and supports the Anthropic Messages API for `devin/deepseek-v4-1-flash-1017`. No provider credential is sent to a task. Both agents connect to a loopback relay that forwards model requests over Modal process streams. The relay rejects requests for other models and checks that the agent cannot fetch GitHub content. Claude Code runs with WebSearch and WebFetch disabled. Installation and the separate verifier can access dependency servers.

The following commands use sandbox and model quota. Run from this directory. Start with the five pairs listed below and inspect both sides before scaling out. A completed pilot counts in round 1. Use fresh destinations for new measurements.

```bash
set -e
export MODAL_SANDBOX_V2=1
pair() {
    modal run launch.py --side original --key "$1" --run "$2" </dev/null
    modal run launch.py --side harbor --key "$1" --run "$2" </dev/null
}
for key in joke2k__faker-2279 thealgorithms__java-6333 pylint-dev__pylint-9712 reactivex__rxjava-7855 openai__openai-agents-python-112; do
    pair "$key" 1
done
```

After verifying the pilot, keep the same shell and run the remaining pairs. The recorded experiment ran several tasks concurrently but finished each round on both sides before the next.

```bash
for run in 1 2 3; do
    while IFS= read -r key; do
        if [ "$run" = 1 ]; then
            case "$key" in
                joke2k__faker-2279|thealgorithms__java-6333|pylint-dev__pylint-9712|reactivex__rxjava-7855|openai__openai-agents-python-112) continue ;;
            esac
        fi
        pair "$key" "$run"
    done < ../src/swe_rpg/parity_task_ids.txt
done
python summarize.py
```

The summary reports resolved rates in percent and sample SEM. The local output includes raw transcripts, patches and logs. Keep those files private.

### Recheck saved patches without inference

For each trial, take `model.patch` from the original runner's output directory or Harbor's `artifacts/tmp/submission/`. Check its SHA-256 against `validation/parity.csv` using the task, runner and round. Verify the generated packages with `check_manifest.py` before replay.

Build each verifier from its generated `tests/Dockerfile` with `tests/` as the build context. Start a fresh sandbox per patch with 4 CPUs, 8 GiB of memory and network access for dependencies. Place the patch at `/tmp/submission/model.patch`, verify the hash again and run `bash /tests/test.sh` in `/testbed`. Record `reward.txt`, the hash of `report.json` and the stage exits from `/logs/verifier/`. An infrastructure failure without a reward is an incomplete attempt.

Join [the replay records](../validation/patch_replay.csv) to the original trials by task, runner and run. The package digest identifies the final task in the manifest. For `prior_report_reencoded_sha256`, the original report was serialized with the current grader's JSON key order and indentation so key ordering alone cannot change the comparison. [The adapter notes](../README.md#notes--caveats) describe the network pilot, interrupted trial and other differences.
