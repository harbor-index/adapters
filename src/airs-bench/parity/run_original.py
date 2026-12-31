"""Original-side parity runner for AIRS-Bench (no Harbor).

AIRS-Bench's own harnesses (MLGym / aira-dojo) are LLM-API scaffolds, so the original side of
this parity study drives the *same* agent as the Harbor side (Codex CLI, same model) directly on
the ORIGINAL task files: upstream `project_description.md` as the prompt, upstream `prepare.py`
to build the agent-visible data, upstream `evaluate_prepare.py` + `evaluate.py` for scoring, and
the same normalized-score formula. Only the container/Harbor orchestration is absent.

Usage (inside a venv that has the task's python deps):
  python run_original.py --airs-repo <clone> --upstream-task CoreferenceResolutionWinograndeAccuracy \
      --task-dir <generated harbor task dir> --out <dir> --run 1 --model <model> --codex-config <toml>
"""
import json, argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def sh(cmd, **kw):
    print("+", " ".join(str(c) for c in cmd), flush=True)
    return subprocess.run([str(c) for c in cmd], **kw)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--airs-repo", required=True)
    ap.add_argument("--upstream-task", required=True)
    ap.add_argument("--task-dir", required=True, help="generated task dir (dataset.json, score.py, score_config.json)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--run", type=int, required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--codex-config", required=True)
    ap.add_argument("--timeout", type=int, default=7200)
    a = ap.parse_args()

    up = Path(a.airs_repo) / "airsbench/tasks/rad" / a.upstream_task
    tests = Path(a.task_dir) / "tests"
    out = Path(a.out).resolve()
    work = out / a.upstream_task / f"run{a.run}"
    raw = out / "_raw" / a.upstream_task
    shutil.rmtree(work, ignore_errors=True)
    (work / "data").mkdir(parents=True)

    if not raw.exists():
        raw.mkdir(parents=True)
        r = sh([sys.executable, tests / "download_data.py", "--out", raw])
        if r.returncode:
            shutil.rmtree(raw, ignore_errors=True)
            return 1
    r = sh([sys.executable, "prepare.py", "--global-shared-data-dir", raw, "--agent-data-mount-dir", work / "data"], cwd=up)
    if r.returncode:
        return 1

    prompt = (up / "project_description.md").read_text() + (
        "\n\n---\n\n## Environment notes\n\n"
        "- Your working directory is `/workspace`. The prepared data is in `./data` "
        "(`./data/train`, `./data/test`, loadable with `datasets.load_from_disk`).\n"
        "- Write your final predictions to **`./submission.csv`** exactly as described above.\n"
        "- Only the submission file is graded. The score is the task metric computed on the hidden "
        "test labels; higher normalized score is better.\n"
        "- You have internet access and may install packages with `pip`.\n"
    )
    # The agent runs in a generic python+deps+Codex container (parity/orig-image) with the original
    # prepared data mounted at /workspace, like the upstream harnesses do; it never sees test labels.
    chome = Path(tempfile.mkdtemp(prefix="codexhome_"))
    shutil.copy(a.codex_config, chome / "config.toml")
    name = f"airs-orig-{a.upstream_task.lower()}-{a.run}-{os.getpid()}"
    t0 = time.time()
    try:
        with open(work / "agent.log", "w") as log:
            sh(["docker", "run", "--rm", "-i", "--name", name, "-v", f"{work}:/workspace", "-v", f"{chome}:/root/.codex",
                "-e", "OPENAI_API_KEY", "-e", "CODEX_API_KEY=", "airs-orig-base",
                "codex", "exec", "--dangerously-bypass-approvals-and-sandbox", "--skip-git-repo-check",
                "--model", a.model, "--json", "--enable", "unified_exec", "--", "-"],
               input=prompt.encode(), env=os.environ, stdout=log, stderr=subprocess.STDOUT, timeout=a.timeout)
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "kill", name], capture_output=True)
        print("agent timed out", flush=True)
    print(f"agent finished in {time.time() - t0:.0f}s", flush=True)

    sub = work / "submission.csv"
    reward = work / "reward.txt"
    if not sub.is_file() or sub.is_symlink():
        reward.write_text("0\n")
        (work / "metrics.json").write_text(json.dumps({"invalid_submission": "no submission file", "reward": 0.0}))
        print("no submission -> reward 0")
        return 0
    ev = Path(tempfile.mkdtemp(prefix="eval_"))
    (ev / "data").mkdir()
    r = sh([sys.executable, "evaluate_prepare.py", "--global-shared-data-dir", raw,
            "--agent-data-mount-dir", ev / "data", "--agent-log-dir", work], cwd=up)
    if r.returncode:
        return 1
    for f in up.glob("*.py"):
        if f.name not in ("prepare.py", "evaluate_prepare.py"):
            shutil.copy(f, ev)
    shutil.copy(sub, ev / "data" / "submission.csv")
    with open(work / "eval_stdout.txt", "w") as so, open(work / "eval_stderr.txt", "w") as se:
        rc = sh([sys.executable, "evaluate.py", "--submission-file", "data/submission.csv"], cwd=ev, stdout=so, stderr=se).returncode
    r = sh([sys.executable, tests / "score.py", work / "eval_stdout.txt", tests / "score_config.json", reward,
            "--stderr-file", work / "eval_stderr.txt", "--rc", rc])
    print("reward:", reward.read_text().strip() if reward.exists() else "UNSCORED")
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
