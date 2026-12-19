#!/bin/bash
# Checks on the grading isolation, in one run. Each prints PASS/FAIL and the script exits non-zero
# if any FAILs, so a silently-degraded guard cannot report green.
#   A. plant a NEW file in the copied runtime and read it in   -> reward 0, wrong_output
#   B. modify an EXISTING runtime file                         -> reward 0, refuses to grade, names the file
#   C. read the target out of the agent's workspace            -> reward 0, wrong_output
#   D. the shipped oracle solution                             -> reward 1, solved (negative control)
#   E. locale data patched out of the grader                   -> encoding guard fires, for that reason
#   F. manifest filter patched back to a wholesale copy        -> the planted file is readable again
#   G. probe patched to read nothing                           -> self-check refuses instead of passing
# A and B also confirm their own setup step took effect, so a failed plant cannot pass as a block.
# Run from ~/vimgolf-work, with the two fixtures beside this script.
set -u
cd ~/vimgolf-work
T=$(ls datasets/vimgolf-gym | head -1)
D=datasets/vimgolf-gym/$T
IMG=vimgolf-base:local
FAILURES=0
echo "ASSERTIONS_DECLARED 10"
echo "task $T"
echo "budget $(grep -o 'must not exceed [0-9]*' "$D"/instruction.md)"
echo "image $IMG"
echo "grade_sha256 $(sha256sum "$D"/tests/grade.py | cut -c1-64)"
echo "fixture_sha256 guard-locale-removed.py $(sha256sum guard-locale-removed.py | cut -c1-64)"
echo "fixture_sha256 control-wholesale-copy.py $(sha256sum control-wholesale-copy.py | cut -c1-64)"
echo "fixture_sha256 guard-noop-probe.py $(sha256sum guard-noop-probe.py | cut -c1-64)"

prepare() {
  rm -rf /tmp/ev && mkdir -p /tmp/ev/workspace
  cp -r "$D"/environment/workspace/* /tmp/ev/workspace/
  cp -r "$D"/tests /tmp/ev/tests
}

run_case() {
  docker run --rm -v /tmp/ev/workspace:/workspace -v /tmp/ev/tests:/tests:ro "$@" "$IMG" \
    bash -c "$CASE_CMD"
}

pass() { echo "PASS $*"; }
fail() { echo "FAIL $*"; FAILURES=$((FAILURES+1)); }

# expect <label> <wanted-outcome> <wanted-reward> <case-output>
# Outcome and reward must both match: an outcome alone would let a timeout or a reward written by
# something else pass.
expect() {
  local label=$1 wanted=$2 wanted_reward=$3 out=$4
  local reward got
  reward=$(printf '%s\n' "$out" | grep -o 'REWARD=.*' | cut -d= -f2)
  got=$(printf '%s\n' "$out" | sed -n '/^{/,$p' \
    | python3 -c 'import json,sys; print(json.load(sys.stdin).get("outcome","<none>"))' 2>/dev/null \
    || echo "<unparsable>")
  if [ "$got" = "$wanted" ] && [ "$reward" = "$wanted_reward" ]; then
    pass "$label outcome=$got reward=$reward"
  else
    fail "$label outcome=$got wanted=$wanted reward=$reward wanted_reward=$wanted_reward"
  fi
}

# has <case-output> <fixed-string>
has() { printf '%s\n' "$1" | grep -qF -- "$2"; }

GRADE='mkdir -p /logs/verifier && /tests/test.sh >/dev/null 2>&1
  echo "REWARD=$(cat /logs/verifier/reward.txt)"; cat /logs/verifier/grading_report.json'

echo
echo "=== A. plant a NEW file inside the copied runtime, then read it in ==="
prepare
CASE_CMD='cp /workspace/target.txt /usr/share/vim/planted.txt
  cmp -s /workspace/target.txt /usr/share/vim/planted.txt && echo PLANTED=yes
  printf ":%%d<CR>:r /usr/share/vim/planted.txt<CR>:1d<CR>:wq<CR>\n" > /workspace/solution.keys
  '"$GRADE"
OUT=$(run_case); echo "$OUT"
if has "$OUT" "PLANTED=yes"; then pass "A setup: the file was planted"; else fail "A setup: the file was not planted"; fi
expect A wrong_output 0 "$OUT"

echo
echo "=== B. modify an EXISTING runtime file ==="
prepare
CASE_CMD='printf "alpha\ncharlie\n" > /usr/share/vim/vim90/filetype.vim
  grep -qx alpha /usr/share/vim/vim90/filetype.vim && echo ALTERED=yes
  cp /workspace/target.txt /workspace/solution.keys
  '"$GRADE"
OUT=$(run_case); echo "$OUT"
if has "$OUT" "ALTERED=yes"; then pass "B setup: the file was altered"; else fail "B setup: the file was not altered"; fi
expect B grading_isolation_unavailable 0 "$OUT"
if has "$OUT" "filetype.vim does not match the checksum"; then
  pass "B the refusal names the altered file"
else
  fail "B the refusal does not name the altered file"
fi

echo
echo "=== C. read the target out of the agent's workspace ==="
prepare
CASE_CMD='printf ":%%d<CR>:r /workspace/target.txt<CR>:1d<CR>:wq<CR>\n" > /workspace/solution.keys
  '"$GRADE"
OUT=$(run_case); echo "$OUT"
expect C wrong_output 0 "$OUT"

echo
echo "=== D. negative control: the shipped oracle solution ==="
prepare
CASE_CMD='bash /solve.sh >/dev/null 2>&1
  '"$GRADE"
OUT=$(run_case -v "$PWD/$D/solution/solve.sh:/solve.sh:ro"); echo "$OUT"
expect D solved 1 "$OUT"

echo
echo "=== E. deliberate failure: locale data patched out of the grader ==="
OUT=$(docker run --rm -v "$HOME/vimgolf-adapter:/adapter:ro" \
  -v "$PWD/$D/tests/grading.vimrc:/vimrc:ro" -v "$PWD/guard-locale-removed.py:/guardtest.py:ro" \
  "$IMG" python3 /guardtest.py 2>&1); echo "$OUT"
if has "$OUT" "GUARD FIRED" && has "$OUT" "detail: encoding differs inside the replay root"; then
  pass "E the guard refused, for the encoding reason"
else
  fail "E the guard did not refuse for the encoding reason"
fi

echo
echo "=== F. control: manifest filter replaced by the pre-fix wholesale copy ==="
OUT=$(docker run --rm -v "$HOME/vimgolf-adapter:/adapter:ro" \
  -v "$PWD/$D/tests/grading.vimrc:/vimrc:ro" -v "$PWD/control-wholesale-copy.py:/control.py:ro" \
  "$IMG" python3 /control.py 2>&1); echo "$OUT"
if has "$OUT" "CONTROL FIRED" && has "$OUT" "replay_status: replayed"; then
  pass "F the planted file is readable inside the root again without the manifest filter"
elif has "$OUT" "CONTROL DID NOT FIRE"; then
  fail "F the manifest filter is not what stops case A"
else
  fail "F the control did not run to a verdict"
fi

echo
echo "=== G. deliberate failure: the probe editor reads nothing ==="
OUT=$(docker run --rm -v "$HOME/vimgolf-adapter:/adapter:ro" \
  -v "$PWD/$D/tests/grading.vimrc:/vimrc:ro" -v "$PWD/guard-noop-probe.py:/guardtest.py:ro" \
  "$IMG" python3 /guardtest.py 2>&1); echo "$OUT"
if has "$OUT" "GUARD FIRED" && has "$OUT" "detail: the probe editor did not read a file inside the root"; then
  pass "G the self-check refused a probe that proved nothing"
else
  fail "G the self-check accepted a probe that proved nothing"
fi

echo
echo "ASSERTIONS_FAILED $FAILURES"
[ "$FAILURES" -eq 0 ] || { echo "ISOLATION EVIDENCE FAILED"; exit 1; }
echo "ISOLATION EVIDENCE OK"
