#!/bin/bash
# Parity, original side: one T0 trial with the EmbodiedLab 0.2.1 trial runner, the agent being Claude Code in a container
# with the same CLI flags and environment as Harbor's claude-code agent.
#
# usage: run_original.sh EXP SEED RUN
#   EMBODIEDLAB_DIR   checkout of EmbodiedLab v0.2.1 with its stack up (./embodiedlab setup && build && up)
#   AGENT_IMAGE       built from Dockerfile.agent (default embodiedlab-parity-agent:2.1.296)
#   MODEL             default deepseek-v4-flash
#   ANTHROPIC_BASE_URL, ANTHROPIC_AUTH_TOKEN   the model endpoint (Anthropic Messages API)
set -uo pipefail
EXP=$1; SEED=$2; RUN=$3
EL=${EMBODIEDLAB_DIR:?set EMBODIEDLAB_DIR}; IMAGE=${AGENT_IMAGE:-embodiedlab-parity-agent:2.1.296}
MODEL=${MODEL:-deepseek-v4-flash}; NAME=parity-$EXP-s$SEED-r$RUN
OUT=${PARITY_OUT:-$PWD/parity-runs}/$NAME
cd "$EL" || exit 1
export EMBODIEDLAB_TRIAL_PYTHON=/opt/agent-venv/bin/python   # ./py inside the agent container
./embodiedlab trial start --exp "$EXP" --seed "$SEED" --exposure T0 --agent "claude-code-$MODEL" --name "$NAME" || exit 1
T=${EMBODIEDLAB_DATA:-$EL/data}/trials/$NAME   # set EMBODIEDLAB_DATA if embodiedlab.conf.local moves the data directory
W=$T/workspace

startup_error() {
  local rc=$1
  printf '{"kind":"agent_infra_error","cause":"startup","detail":"%s (status %d)"}\n' "$2" "$rc" \
    > "$T/agent_end.json" || exit "$rc"
  ./embodiedlab trial finish "$NAME" --reason agent_exited --agent-end "$T/agent_end.json"
  exit "$rc"
}

mkdir -p "$OUT/config" "$OUT/home" || startup_error "$?" "cannot create agent directories"
./embodiedlab trial prompt "$NAME" > "$OUT/prompt.txt" || startup_error "$?" "trial prompt failed"
grep -q '[^[:space:]]' "$OUT/prompt.txt" || startup_error 1 "trial prompt produced no text"
WALL=$(python3 -c "import json,sys;print(int(json.load(open(sys.argv[1]))['wall_s']))" "$T/trial.json") \
  || startup_error "$?" "cannot read the trial wall limit"
docker run -d --name "el-$NAME" --cidfile "$T/agent.cid" --network host --user "$(id -u):$(id -g)" --cpus 8 --memory 32g \
  -v "$W:$W" -v "$OUT:/agent" -w "$W" \
  -e ANTHROPIC_BASE_URL -e ANTHROPIC_AUTH_TOKEN \
  -e HOME=/agent/home -e CLAUDE_CONFIG_DIR=/agent/config -e ANTHROPIC_MODEL="$MODEL" \
  -e ANTHROPIC_DEFAULT_SONNET_MODEL="$MODEL" -e ANTHROPIC_DEFAULT_OPUS_MODEL="$MODEL" \
  -e ANTHROPIC_DEFAULT_HAIKU_MODEL="$MODEL" -e ANTHROPIC_DEFAULT_FABLE_MODEL="$MODEL" \
  -e CLAUDE_CODE_SUBAGENT_MODEL="$MODEL" -e CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 -e IS_SANDBOX=1 \
  "$IMAGE" bash -c 'claude --verbose --output-format=stream-json --permission-mode=bypassPermissions --disallowedTools WebSearch,WebFetch,AskUserQuestion,EnterPlanMode,ExitPlanMode --print < /agent/prompt.txt > /agent/claude-code.jsonl 2> /agent/claude-code.stderr' > /dev/null || {
  rc=$?
  # A name collision can also fail the launch. Only remove a container created by this invocation.
  if [ -s "$T/agent.cid" ]; then docker rm -f "$(cat "$T/agent.cid")" > /dev/null; fi
  startup_error "$rc" "docker run failed"
}
START=$(date +%s)
while [ "$(docker inspect -f '{{.State.Running}}' "el-$NAME" 2>/dev/null)" = true ]; do
  [ -f "$T/result.json" ] && break
  [ $(( $(date +%s) - START )) -gt "$WALL" ] && break
  sleep 20
done
docker rm -f "el-$NAME" > /dev/null 2>&1
sleep 30
[ -f "$T/result.json" ] || ./embodiedlab trial finish "$NAME" --reason agent_exited
for i in $(seq 60); do [ -f "$T/result.json" ] && break; sleep 10; done
python3 -c "import json,sys;r=json.load(open(sys.argv[1]));print(sys.argv[2], r.get('status'), int(bool(r.get('task_completed'))))" "$T/result.json" "$NAME"
