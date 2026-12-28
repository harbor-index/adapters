#!/bin/bash
set -euo pipefail

WORKING_DIR="{working_dir}"
BASE_COMMIT="{base_commit}"
PATCH=/tmp/submission/model.patch
OUT=/logs/verifier
PYTHON="$(PATH=/usr/local/bin:/usr/bin:/bin command -v python3)"
GRADE=("$PYTHON" -I -S /tests/grade.py)

mkdir -p "$OUT"
chown root:root /tests /logs "$OUT"
chmod 755 /logs
chmod 700 /tests "$OUT"
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json
: > "$OUT/stage_exit_codes.tsv"
record() { printf '%s\t%s\n' "$1" "$2" >> "$OUT/stage_exit_codes.tsv"; }
reject() { echo "$1"; echo 0 > /logs/verifier/reward.txt; exit 0; }

cd "$WORKING_DIR"
if [ -L "$PATCH" ] || [ ! -f "$PATCH" ]; then
    record model_patch 2
    reject "No regular submitted patch"
fi
MODEL_RC=0
git apply --allow-empty --reject --whitespace=nowarn "$PATCH" > "$OUT/model_patch.log" 2>&1 || MODEL_RC=$?
record model_patch "$MODEL_RC"
if [ "$MODEL_RC" -ne 0 ]; then reject "The submitted patch does not apply"; fi

RESET_RC=0
"${GRADE[@]}" list-test-files /tests/test.patch > "$OUT/test-files" || RESET_RC=$?
record reset "$RESET_RC"
if [ "$RESET_RC" -eq 3 ]; then reject "Submission conflicts with a test path"; fi
if [ "$RESET_RC" -ne 0 ]; then exit "$RESET_RC"; fi
while IFS= read -r f; do
    if git cat-file -e "$BASE_COMMIT:$f" 2>/dev/null; then
        git checkout -q "$BASE_COMMIT" -- "$f"
    else
        rm -f -- "$f"
    fi
done < "$OUT/test-files"
TEST_PATCH_RC=0
git apply --allow-empty --reject --whitespace=nowarn /tests/test.patch > "$OUT/test_patch.log" 2>&1 || TEST_PATCH_RC=$?
record test_patch "$TEST_PATCH_RC"
if [ "$TEST_PATCH_RC" -ne 0 ]; then echo "The test patch does not apply"; exit 1; fi

chown -Rh 61543:61543 "$WORKING_DIR"
run_stage() {
    local stage="$1" script="$2" rc=0
    rc=$("${GRADE[@]}" run-stage "/tests/$script" 2> "$OUT/$stage.log")
    record "$stage" "$rc"
}
run_stage rebuild rebuild.sh
run_stage test run_tests.sh
run_stage print print.sh
rm -f /logs/verifier/reward.json
exec "${GRADE[@]}" grade /tests/expected.json "$OUT/print.log" /tests/log_parser.py "$OUT"
