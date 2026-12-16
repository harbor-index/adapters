#!/bin/bash
# Regression test of the verifier's episode-end handling, on synthetic captures (no GPU, no simulator).
#   scripts/test_verifier.sh <generated task directory>     e.g. ../../datasets/embodiedlab/pendulum-g
# Builds the task's verifier image and checks that
#   - a stopped episode without a submission is scored 0 (exit 0, reward.txt "0", status not_submitted);
#   - a truncated process record gives no reward (exit 1, no reward.txt, status not_scored, status_error recorded);
#   - so does a process record without an end reason, such as an empty object;
#   - a capture without a process record gives no reward (exit 1, no reward.txt, status not_scored).
# Set PIP_INDEX_URL to build the image from a PyPI mirror, BUILD_NETWORK=host if the build needs the host network.
set -euo pipefail
task=$(cd "${1:?usage: $0 <generated task directory>}" && pwd)
image="embodiedlab-verifier-test:$(basename "$task")"
docker build -q --network "${BUILD_NETWORK:-default}" --build-arg PIP_INDEX_URL="${PIP_INDEX_URL:-}" \
  -t "$image" "$task/tests" >/dev/null

# check <name> <shell that prepares /opt/embodiedlab/capture> <exit> <reward or none> <status> [<details key>]
failures=0
check() {
  local name=$1 prepare=$2 want_exit=$3 want_reward=$4 want_status=$5 want_key=${6:-}
  local out
  out=$(docker run --rm --network none "$image" bash -c "
    set -e; $prepare
    set +e; bash /tests/test.sh >/dev/null 2>&1; code=\$?
    reward=\$(cat /logs/verifier/reward.txt 2>/dev/null || echo none)
    python3 -c 'import json,sys; d=json.load(open(\"/logs/verifier/details.json\"));
print(sys.argv[1], sys.argv[2], d.get(\"status\"), \"$want_key\" in d if \"$want_key\" else True)' \"\$code\" \"\$reward\"")
  if [ "$out" = "$want_exit $want_reward $want_status True" ]; then
    echo "ok    $name"
  else
    echo "FAIL  $name: got '$out', expected '$want_exit $want_reward $want_status True'"
    failures=$((failures + 1))
  fi
}

record='import json; i = json.load(open("/opt/el/instance.json"))
json.dump({"schema_version": "embodiedlab.process-record/v1", "exp_id": i.get("exp_id"),
           "instance_id": i["instance_id"], "physics_hz": 240, "horizon_ticks": 48000, "end_tick": 2400,
           "end_reason": "stopped", "termination_detail": None, "submitted": False, "calls": []},
          open("/opt/embodiedlab/capture/process/episode.json", "w"))'
check "stopped without a submission" \
  "mkdir -p /opt/embodiedlab/capture/process; python3 -c '$record'" 0 0 not_submitted
check "truncated process record" \
  "mkdir -p /opt/embodiedlab/capture/process; echo '{' > /opt/embodiedlab/capture/process/episode.json" \
  1 none not_scored status_error
check "empty process record" \
  "mkdir -p /opt/embodiedlab/capture/process; echo '{}' > /opt/embodiedlab/capture/process/episode.json" \
  1 none not_scored status_error
check "no process record" \
  "mkdir -p /opt/embodiedlab/capture/video" 1 none not_scored
[ "$failures" -eq 0 ] && echo "all checks passed" || { echo "$failures check(s) failed"; exit 1; }
