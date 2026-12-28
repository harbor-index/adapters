from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import evaluate_docker as ed

PLATFORM = "linux/amd64"
CONTAINER_LOGS = "/logs/agent"
SUBMISSION = "/tmp/submission/model.patch"

INSTRUCTION = (
    "The repository `{repo}` is checked out at `{working_dir}`. Resolve the issue below by "
    "changing the code in that repository.\n\n{issue_text}\n"
)

PREPARE_REPOSITORY = r"""RUN set -eu; cd {working_dir}; \
    git config --global --add safe.directory {working_dir}; \
    test "$(git rev-parse HEAD)" = "{base_commit}"; \
    for r in $(git remote); do git remote remove "$r"; done; \
    branch="$(git symbolic-ref -q HEAD || true)"; \
    git for-each-ref --format='%(refname)' | while read -r ref; do \
        if [ "$ref" = "$branch" ]; then continue; fi; \
        case "$ref" in refs/tags/*) if git merge-base --is-ancestor "$ref^{commit}" HEAD 2>/dev/null; then continue; fi;; esac; \
        git update-ref -d "$ref"; \
    done; \
    rm -f .git/FETCH_HEAD .git/ORIG_HEAD; rm -rf .git/logs; \
    git reflog expire --expire=now --all; \
    git gc -q --prune=now; \
    test "$(git rev-parse HEAD)" = "{base_commit}"; \
    test "$(git rev-list --all | wc -l)" = "$(git rev-list HEAD | wc -l)"; \
    git ls-files --others --exclude-standard -z | xargs -0 -r rm -f; \
    git add -A; \
    start="$(git -c user.name=task -c user.email=task@localhost commit-tree "$(git write-tree)" -p HEAD -m 'task start')"; \
    git update-ref refs/task/start "$start"; \
    git reset -q
"""

IMAGE_FIXUPS = {
    "junit-team__junit-framework-4474": (
        "find {working_dir} -type d -path '*/build/test-results/*' -name 'junit-*' -prune -exec rm -r {} +"
    ),
    "pylint-dev__pylint-9712": (
        "mkdir -p {working_dir}/.git/info && echo 'venv/' >> {working_dir}/.git/info/exclude"
    ),
}

INSTALL_CLAUDE_CODE = r"""RUN set -eu; \
    missing=""; for c in curl bash node npm ps; do command -v "$c" >/dev/null 2>&1 || missing="$missing $c"; done; \
    if [ -n "$missing" ]; then \
        if command -v apt-get >/dev/null 2>&1; then \
            (apt-get -o Acquire::AllowReleaseInfoChange=true update || true) && DEBIAN_FRONTEND=noninteractive apt-get install -y curl bash nodejs npm procps && rm -rf /var/lib/apt/lists/*; \
        elif command -v apk >/dev/null 2>&1; then apk add --no-cache curl bash nodejs npm procps libgcc libstdc++; \
        elif command -v dnf >/dev/null 2>&1; then dnf install -y curl bash nodejs npm procps-ng; \
        elif command -v yum >/dev/null 2>&1; then yum install -y curl bash nodejs npm procps-ng; \
        fi; \
    fi
RUN set -eu; \
    curl -fsSL https://downloads.claude.ai/claude-code-releases/bootstrap.sh | bash -s -- {claude_code_version}; \
    echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc; \
    export PATH="$HOME/.local/bin:$PATH"; \
    claude --version
"""

CLAUDE_COMMAND = (
    'export PATH="$HOME/.local/bin:$PATH"; '
    "mkdir -p $CLAUDE_CONFIG_DIR/debug $CLAUDE_CONFIG_DIR/projects/-app "
    "$CLAUDE_CONFIG_DIR/shell-snapshots $CLAUDE_CONFIG_DIR/statsig "
    "$CLAUDE_CONFIG_DIR/todos $CLAUDE_CONFIG_DIR/skills; "
    'instruction="$CLAUDE_CODE_INSTRUCTION"; unset CLAUDE_CODE_INSTRUCTION; '
    'printf "%s" "$instruction" | '
    "claude --verbose --output-format=stream-json "
    "--disallowedTools WebSearch,WebFetch --permission-mode=bypassPermissions --print 2>&1 | tee "
    f"{CONTAINER_LOGS}/claude-code.txt"
)

SCORE_SCRIPT = r"""#!/usr/bin/env bash
set +e
OUT=/swe-rpg-output
IN=/swe-rpg-input
WORKING_DIR="$1"
BASE_COMMIT="$2"
mkdir -p "$OUT"
: > "$OUT/stage_exit_codes.tsv"
record() { printf '%s\t%s\n' "$1" "$2" >> "$OUT/stage_exit_codes.tsv"; }
if [ ! -d "$WORKING_DIR" ]; then
  echo "missing working directory: $WORKING_DIR" > "$OUT/setup.log"
  record setup 2
  exit 2
fi
cd "$WORKING_DIR" || exit 2
git config --global --add safe.directory "$WORKING_DIR" >/dev/null 2>&1 || true
git ls-files --others --exclude-standard -z | xargs -0 -r rm -f
cp "$IN/model.patch" /tmp/model.patch
git apply --allow-empty --reject --whitespace=nowarn /tmp/model.patch > "$OUT/model_patch.log" 2>&1
MODEL_PATCH_RC=$?
record model_patch "$MODEL_PATCH_RC"
if [ "$MODEL_PATCH_RC" -ne 0 ]; then exit 0; fi
while IFS= read -r f; do
  [ -n "$f" ] || continue
  if git cat-file -e "$BASE_COMMIT:$f" 2>/dev/null; then
    git checkout -q "$BASE_COMMIT" -- "$f"
  else
    rm -f -- "$f"
  fi
done < "$IN/test_files.txt"
git apply --allow-empty --reject --whitespace=nowarn "$IN/test.patch" > "$OUT/test_patch.log" 2>&1
TEST_PATCH_RC=$?
record test_patch "$TEST_PATCH_RC"
if [ "$TEST_PATCH_RC" -ne 0 ]; then exit 0; fi
bash "$IN/rebuild.sh" > "$OUT/rebuild.log" 2>&1
record rebuild "$?"
bash "$IN/test.sh" > "$OUT/test.log" 2>&1
record test "$?"
bash "$IN/print.sh" > "$OUT/print.log" 2>&1
record print "$?"
exit 0
"""


def issue_text(issues: list[dict[str, Any]]) -> str:
    blocks = []
    for issue in issues:
        title = (issue.get("issue_title") or "").strip()
        body = (issue.get("issue_body") or "").replace("\r\n", "\n").strip()
        blocks.append(f"# {title}\n\n{body}".strip())
    return "\n\n---\n\n".join(blocks)


def build_instruction(inst: dict[str, Any]) -> str:
    text = INSTRUCTION.replace("{repo}", inst["repo"]).replace("{working_dir}", inst["working_dir"])
    return text.replace("{issue_text}", issue_text(inst["issues"])).rstrip() + "\n"


def test_patch_files(patch_text: str) -> list[str]:
    files: list[str] = []
    for line in patch_text.splitlines():
        if not line.startswith("diff --git "):
            continue
        rest = line[len("diff --git ") :]
        if " b/" not in rest or not rest.startswith("a/"):
            continue
        old, new = rest[2:].split(" b/", 1)
        for path in (old, new):
            if path and path not in files:
                files.append(path)
    return files


def fixup_line(inst: dict[str, Any]) -> str:
    command = IMAGE_FIXUPS.get(inst["instance_id"].lower())
    if not command:
        return ""
    return "RUN " + command.replace("{working_dir}", inst["working_dir"]) + "\n"


def agent_dockerfile(inst: dict[str, Any], agent: str, claude_code_version: str) -> str:
    prepare = PREPARE_REPOSITORY.replace("{working_dir}", inst["working_dir"]).replace(
        "{base_commit}", inst["base_commit"]
    )
    text = f"FROM --platform={PLATFORM} {inst['docker_image']}\nWORKDIR {inst['working_dir']}\n"
    text += fixup_line(inst) + prepare
    if agent == "claude-code":
        text += INSTALL_CLAUDE_CODE.replace("{claude_code_version}", claude_code_version)
    return text


def agent_env(model: str) -> dict[str, str]:
    env = {
        "ANTHROPIC_API_KEY": "relay",
        "ANTHROPIC_MODEL": model,
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "IS_SANDBOX": "1",
        "CLAUDE_CONFIG_DIR": f"{CONTAINER_LOGS}/sessions",
    }
    base_url = os.environ["ANTHROPIC_BASE_URL"]
    env["ANTHROPIC_BASE_URL"] = base_url
    for tier in ("SONNET", "OPUS", "HAIKU", "FABLE"):
        env[f"ANTHROPIC_DEFAULT_{tier}_MODEL"] = model
    return env


def judge(
    inst: dict[str, Any], stage_codes: dict[str, int], print_output: str, timed_out: bool, out_dir: Path
) -> dict[str, Any]:
    """Parse the printed test log and apply the repository's pass rule."""
    apply_ok = stage_codes.get("model_patch") == 0 and stage_codes.get("test_patch") == 0
    if apply_ok and "print" in stage_codes:
        status, parser = ed.run_parser(inst["log_parser"], print_output)
    else:
        status, parser = (
            {},
            {
                "ok": False,
                "error": "parser not run because patch application or command execution did not complete",
                "elapsed_seconds": 0.0,
                "status_count": 0,
            },
        )
    report = ed.status_to_report(inst, status)
    ed.atomic_write_json(out_dir / "report.json", report)
    return {
        "score_status": "timeout" if timed_out else "finished",
        "stage_exit_codes": stage_codes,
        "parser": parser,
        "resolved": bool(parser["ok"] and report["resolved"]),
        "counts": {
            group: {key: len(value) for key, value in report[group].items()}
            for group in ("FAIL_TO_PASS", "PASS_TO_PASS")
        },
    }
