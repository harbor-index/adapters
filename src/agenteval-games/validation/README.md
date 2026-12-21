# Engineering validation

The November 2026 artifacts below used Harbor 0.27.0, local Docker and a
separate verifier. Only the two `parity-*.json` files and `harbor-codex.json`
report real model runs. The December checks on the revised verifier are
listed separately below; they do not replace the original records.

- `differential.json`: the pinned original AgentGym clients, wrappers and
  LMRL-Gym implementations compared with the adapter: 50 tasks, 350 scenarios,
  3,280 state comparisons, and 50 successful reference episodes. Reproduce with
  `bash scripts/run_upstream_check.sh` from the adapter directory.
- `harbor-oracle.json`: the full 50-task Docker job's unmodified aggregate result
  and selected per-trial fields: task checksum, verifier environment mode,
  verifier reward, and a summary of the transcript Harbor collected from the
  game sidecar.
- `harbor-nop-smoke.json`: Maze 00 and Wordle 00 with Harbor's no-op agent. Both
  must receive zero reward with no infrastructure exception.
- `harbor-wrong-submission.json`: the same two tasks with a known-wrong
  submission that loses the real episode and then plants a winning transcript
  and reward files in every location the agent container can write. Both must
  receive zero reward, and the collected transcript must be the sidecar's
  losing one.
- `harbor-native-smoke.json`: Maze 00 and Wordle 00 through the native Harbor
  agent using a local mock Chat Completions service that replays reference
  actions. It validates transport and conversation wiring, not model ability.
- `original-native-smoke.json`: the same two tasks through the original-side
  runner against the unmodified upstream `lmrlgym` server (built from
  `scripts/Dockerfile.original`), with the same mock service and reference
  actions. It validates the original-side protocol end to end, not model ability.
- `oracle-terminal.txt` and `oracle-terminal.svg`: captured Harbor terminal
  output of the oracle job and a rendering of that text for the PR. Harbor's
  trailing hints, which only print local job-directory paths, are omitted.
- `parity-compare.json`: output of `scripts/parity_compare.py` on the three
  parity runs per side: per-run scores, mean ± sample SEM and the range-overlap
  result, for all 50 tasks and per game. These come from real model runs; the
  main README describes how the model was called.
- `parity-cross-replay.json`: output of `scripts/cross_replay.py` on the same
  six runs. Every reply recorded on one side was replayed through the other
  side's environment without calling a model: 300 episodes, 1,537 steps, no
  mismatches.
- `harbor-codex.json`: the standard CLI agent's [job summary](https://huggingface.co/datasets/zodi1121/agenteval-games-parity-experiments/blob/a80ff23410d91f27f1995e8840217327f93336f4/adapters/agenteval-games/harbor_codex/harbor-codex-run1/result.json)
  with the same private-alias redaction as in the mirror. This is a
  Harbor-only check, not an original/Harbor comparison.

After installing Harbor 0.27.0 and this adapter as described in the main README,
generate and run the full oracle job:

```bash
uv run agenteval-games --output-dir /tmp/agenteval-generated
harbor run -p /tmp/agenteval-generated -a oracle \
  --job-name agenteval-oracle-50 --jobs-dir /tmp/agenteval-harbor-jobs \
  --n-concurrent 4 --max-retries 0
```

Run the no-op negative control with a new job name:

```bash
harbor run -p /tmp/agenteval-generated -a nop \
  -i agenteval-maze-00 -i agenteval-wordle-00 \
  --job-name agenteval-nop-smoke-01 --jobs-dir /tmp/agenteval-harbor-jobs \
  --n-concurrent 2 --max-retries 0
```

Run the known-wrong submission through the same environment and verifier. The
helper rewrites only `solution/` in a dedicated copy of the two tasks, so the
task checksums differ from the oracle job while `environment/` and `tests/` are
byte-identical:

```bash
uv run agenteval-games --output-dir /tmp/agenteval-wrong \
  --task-ids agenteval-maze-00 agenteval-wordle-00
uv run python scripts/make_wrong_submission.py --dataset-dir /tmp/agenteval-wrong
harbor run -p /tmp/agenteval-wrong -a oracle \
  --job-name agenteval-wrong-submission-01 --jobs-dir /tmp/agenteval-harbor-jobs \
  --n-concurrent 2 --max-retries 0
```

In each trial directory, `artifacts/manifest.json` records the transcript as
collected from the `game` service, and `artifacts/game-evidence/transcript.json`
is the exact file the verifier replayed.

Run the two mock-model wiring checks, one per side. Neither contacts a model
provider. The original-side check needs the upstream server running; see the
main README for the checkout and `docker build` commands:

```bash
uv run python scripts/check_native_harbor.py \
  --harbor /tmp/agenteval-harbor/bin/harbor --dataset-dir /tmp/agenteval-generated \
  --jobs-dir /tmp/agenteval-harbor-jobs --job-name agenteval-native-smoke-01
docker run --rm -d -p 127.0.0.1:36001:36001 agenteval-original-server
uv run python scripts/check_native_original.py \
  --upstream-dir /path/to/AgentGym --environment-base-url http://127.0.0.1:36001 \
  --dataset-dir /tmp/agenteval-generated --output-dir /tmp/agenteval-original-smoke \
  --run-name original-native-smoke-01
```

Harbor's static task checks report no findings on any of the 50 generated tasks
with the default rules. Its Compose checks need a recent Docker Compose plugin:

```bash
harbor lint /tmp/agenteval-generated/*
```

Job timestamps are preserved exactly as emitted by Harbor. Trial configuration,
host paths, and environment variables are not included in the selected per-trial
fields. The full parity and oracle job directories are published with the
parity artifacts linked from the main README.

## December checks on Harbor 0.30.0

[`verifier-regression.json`](verifier-regression.json) summarizes the new
Docker jobs. The oracle task digests in the trial locks match the regenerated
dataset manifest; `dataset_content_hash` is Harbor's hash of that manifest.
The controls use Maze 00 and Wordle 00. In addition to the commands above:

- `utf8`: in a dedicated copy, have the oracle run `game observe`, then
  `game step $'Thought: go\nAction: move \xff'` in Bash. Check for a nonzero
  exit and an unchanged observation. Play the reference actions via `game
  step`; the collected turns must contain exactly those actions.
- `missing`: in another copy, set `artifacts = []` in each `task.toml` and
  run the oracle. Both trials must error, with `reward_valid = false` and
  **no** verifier reward. This differs from `nop`, which collects a valid
  zero-turn transcript and scores 0.

The unit suite also injects a failed atomic replacement after a Wordle draw
and checks the saved transcript, public observation and RNG state before
retrying. Missing, malformed and inconsistent evidence is tested after a
previous grade so that a stale reward cannot pass.

To regrade the saved trials without rerunning an agent, invoke the revised
generated verifier for the corresponding task. Use a new output directory,
not the archived trial's own logs:

```bash
uv run python -I -B "$TASK/tests/verify.py" \
  "$TRIAL/artifacts/game-evidence/transcript.json" "$NEW_LOGS"
```

This reproduced all 150 historical native Harbor rewards and all 50
standard-agent rewards. Rerunning `parity_compare.py`, `cross_replay.py` and
the pinned upstream differential reproduced the checked-in JSONs unchanged.

## Plain-endpoint smoke test

This diagnostic uses the same native policy without the Codex bridge.
The IDs are evenly spaced across both original splits (0, 6, 12, 18, 24).
Each side makes its own requests; no reference actions are supplied. There
is only one pass per side, so **no SEM or parity verdict** is reported.
See [per-task results](local-smoke.json) and the [Harbor config](local-smoke.yaml).

Both sides won Maze 12 and 18 and lost the other eight tasks. Maze 12 took
8 turns on the original server and 9 on Harbor. The initial three messages
and settings matched on every task, each of the 169 requests had a distinct
ID, and all Harbor agent turns matched the collected transcripts. Both
sides often hit the output limit (43/84 original and 44/85 Harbor replies).
Length-limited responses were played as returned, with no retries. Cross-replay
checks the observed actions, not whether two model calls are deterministic.

Use Harbor 0.30.0 with the adapter installed, all 50 tasks generated under
`/tmp/agenteval-games`, and the pinned original server from the main README.
Start Ollama 0.40.25 on loopback:

```bash
OLLAMA_HOST=127.0.0.1:51437 OLLAMA_NO_CLOUD=true OLLAMA_CONTEXT_LENGTH=8192 \
  OLLAMA_NUM_PARALLEL=1 ollama serve
```

In another terminal, from the adapter directory (Bash):

```bash
export OLLAMA_HOST=127.0.0.1:51437
export AGENTEVAL_LOCAL_KEY=unused-local
model=qwen3:4b-instruct-2507-q4_K_M
ollama pull "$model"
# Check the manifest digest: a tag alone need not identify the same weights.
curl -fsS "http://$OLLAMA_HOST/api/tags" | jq -e --arg model "$model" \
  'any(.models[]; .name == $model and .digest == "0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0")'

harbor run -c validation/local-smoke.yaml --max-retries 0 \
  --jobs-dir /tmp/agenteval-jobs --job-name local-smoke
uv run python -m agenteval_games.original_runner \
  --upstream-dir /path/to/AgentGym --environment-base-url http://127.0.0.1:36001 \
  --model "$model" --temperature 0 --top-p 1 --max-tokens 384 --request-timeout-sec 120 \
  --api-base "http://$OLLAMA_HOST/v1" --api-key-env AGENTEVAL_LOCAL_KEY \
  --task-ids agenteval-{maze,wordle}-{00,06,12,18,24} \
  --run-id local-smoke --output-json /tmp/original-local-smoke.json
uv run python scripts/cross_replay.py --original /tmp/original-local-smoke.json \
  --harbor /tmp/agenteval-jobs/local-smoke
```

The recorded runs shared one local inference server on Apple Silicon. The
endpoint uses the model's own chat template. The digest pins the model
package, not the numerical results of a specific inference backend.
