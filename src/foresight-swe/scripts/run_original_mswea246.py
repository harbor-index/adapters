#!/usr/bin/env python3
"""Symmetric Original Foresight-SWE agent runner using mini-swe-agent==2.4.6.

Runs unmodified upstream Foresight-SWE `verified.jsonl` instances inside unmodified
upstream Docker images (`--network=none`) using the exact same `mini-swe-agent@2.4.6`
+ `harbor_mswea_override.yaml` + model registry settings as `run_harbor_parity.sh`,
then writes `preds.json` and per-instance `*.traj.json` for grading via unmodified
upstream `evaluate_foresight` (`eval_original_mswea246.py`).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import subprocess
import threading
import time
import traceback
import uuid
from pathlib import Path

os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
os.environ.setdefault("MSWEA_SILENT_STARTUP", "1")

from minisweagent.agents.default import AgentConfig, DefaultAgent
from minisweagent.config import get_config_from_spec
from minisweagent.environments.docker import DockerEnvironment
from minisweagent.models import get_model
from minisweagent.utils.serialize import recursive_merge

SCRIPT_DIR = Path(__file__).resolve().parent

PARITY12_IDS = [
    "aiohttp__8302-8333",
    "argocd__28815-29350",
    "astro__14169-54793",
    "attrs__1401-1417",
    "django__29725-36197",
    "django__35782-36314",
    "hono__1428-39410",
    "httpx__2252-2671",
    "pillow__6444-6817",
    "sklearn__29136-34224",
    "svelte__15000-16021",
    "svelte__17258-17819",
]

PARITY24_IDS = [
    "aiohttp__8302-8333",
    "argocd__28815-29350",
    "astro__14169-54793",
    "attrs__1401-1417",
    "axios__10833-11029",
    "axios__5306-5353",
    "caddy__6232-6429",
    "django__29725-36197",
    "django__35782-36314",
    "django__35892-36949",
    "hono__1428-39410",
    "httpx__2252-2671",
    "mypy__16388-16713",
    "n8n__20755-25390",
    "numpy__12065-21860",
    "pillow__6444-6817",
    "sklearn__29136-34224",
    "sqlglot__7467-7491",
    "svelte__12810-15446",
    "svelte__13568-14229",
    "svelte__15000-16021",
    "svelte__17258-17819",
    "tomlkit__151-236",
    "urllib3__2565-3428",
]

TASK_GUIDELINES = (
    "\n\nYou are working in the git repository at /testbed. Implement the source changes needed to satisfy the request above.\n"
    "Guidelines:\n"
    "- MODIFY only regular (non-test) source files under /testbed.\n"
    "- DO NOT modify tests or configuration files (pyproject.toml, setup.cfg, tox.ini, etc.).\n"
    "- Make the fix general and consistent with the surrounding codebase.\n"
    "- Do NOT create git commits or branches; leave your changes in the working tree.\n"
    "When you have finished and verified your change, stop.\n"
)

PREDS_LOCK = threading.Lock()
PRINT_LOCK = threading.Lock()


def log(msg: str) -> None:
    with PRINT_LOCK:
        print(f"[{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}] {msg}", flush=True)


def load_rows(dataset_path: Path, target_ids: list[str]) -> dict[str, dict]:
    wanted = set(target_ids)
    rows: dict[str, dict] = {}
    with dataset_path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            iid = row["instance_id"]
            if iid in wanted:
                rows[iid] = row
    missing = wanted - set(rows)
    if missing:
        raise RuntimeError(f"Missing instance IDs in {dataset_path}: {sorted(missing)}")
    return rows


def update_preds(preds_path: Path, iid: str, model_name: str, patch: str) -> None:
    with PREDS_LOCK:
        data = json.loads(preds_path.read_text(encoding="utf-8")) if preds_path.exists() else {}
        data[iid] = {
            "model_name_or_path": model_name,
            "instance_id": iid,
            "model_patch": patch,
        }
        tmp = preds_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        tmp.replace(preds_path)


def exec_container_raw(container_id: str, cmd_str: str, timeout: int = 600, cwd: str = "/testbed") -> tuple[int, str]:
    docker_exe = os.getenv("MSWEA_DOCKER_EXECUTABLE", "docker")
    proc = subprocess.run(
        [docker_exe, "exec", "-w", cwd, container_id, "bash", "-lc", cmd_str],
        text=True,
        encoding="utf-8",
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=timeout,
    )
    return proc.returncode, proc.stdout


def extract_git_patch(container_id: str) -> str:
    cmd = (
        "cd /testbed && "
        "git reset -q 2>/dev/null || true; "
        "git add -A -- . "
        "':(exclude)__pycache__' ':(exclude)*.pyc' ':(exclude).pytest_cache' "
        "':(exclude).mypy_cache' ':(exclude).ruff_cache' ':(exclude)node_modules' "
        "':(exclude).svelte-kit' ':(exclude).turbo' ':(exclude).venv' 2>/dev/null || git add -A; "
        "git diff --cached HEAD"
    )
    rc, out = exec_container_raw(container_id, cmd, timeout=180)
    if rc != 0:
        raise RuntimeError(f"git diff failed (rc={rc}): {out[:500]}")
    return out


def prepare_upstream_container(env: DockerEnvironment, row: dict) -> None:
    cid = env.container_id
    assert cid, "container not started"
    base_commit = row["base_commit"]
    rc, out = exec_container_raw(
        cid,
        f"cd /testbed && git checkout -f '{base_commit}' && "
        "if [ -x /opt/venv/bin/python ] || [ -d node_modules ]; then git clean -fdq; else git clean -fdxq; fi",
        timeout=600,
    )
    if rc != 0:
        raise RuntimeError(f"checkout base_commit failed: {out[:800]}")

    rc_has_venv, _ = exec_container_raw(cid, "test -x /opt/venv/bin/python", timeout=30)
    if rc_has_venv != 0:
        rc_has_script, _ = exec_container_raw(cid, "test -f /usr/local/bin/build_env.sh", timeout=30)
        if rc_has_script == 0:
            exec_container_raw(cid, "bash /usr/local/bin/build_env.sh /opt/venv", timeout=900)
            rc_has_venv, _ = exec_container_raw(cid, "test -x /opt/venv/bin/python", timeout=30)
    if rc_has_venv == 0:
        env.config.env["VIRTUAL_ENV"] = "/opt/venv"
        _, cur_path = exec_container_raw(cid, 'printf "%s" "$PATH"', timeout=30)
        cur_path = cur_path.strip() or "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
        env.config.env["PATH"] = f"/opt/venv/bin:{cur_path}" if "/opt/venv/bin" not in cur_path.split(":") else cur_path

    rc, out = exec_container_raw(
        cid,
        "cd /testbed && find /testbed -name '.git' -exec rm -rf {} + 2>/dev/null || true; "
        "git init && printf '* -working-tree-encoding\\n' > .git/info/attributes && "
        "git config user.email 'foresight@example.com' && git config user.name 'foresight' && "
        "git add -A && git commit --allow-empty -m 'Clean benchmark snapshot' --no-verify",
        timeout=600,
    )
    if rc != 0:
        raise RuntimeError(f"reset_repo failed: {out[:800]}")


def run_one_instance(row: dict, args: argparse.Namespace) -> dict:
    iid = row["instance_id"]
    inst_dir = args.out_dir / iid
    inst_dir.mkdir(parents=True, exist_ok=True)
    traj_path = inst_dir / f"{iid}.traj.json"
    patch_path = inst_dir / "patch.diff"
    preds_path = args.out_dir / "preds.json"

    if preds_path.exists() and traj_path.exists():
        try:
            existing = json.loads(preds_path.read_text(encoding="utf-8"))
            if iid in existing:
                log(f"[run_{args.run_idx}] SKIP {iid} (already in preds.json)")
                return {"instance_id": iid, "skipped": True}
        except Exception:
            pass

    t0 = time.time()
    image = row["docker_image"]
    if isinstance(image, str) and image.startswith("docker://"):
        image = image[len("docker://") :]

    model_kwargs: dict = {
        "custom_llm_provider": "openai",
        "reasoning_effort": args.reasoning_effort,
        "timeout": 3600,
        "drop_params": True,
        "temperature": None,
        "extra_headers": {
            "X-Session-ID": f"orig246-run{args.run_idx}-{iid}-{uuid.uuid4().hex[:6]}"
        },
    }
    if args.api_base:
        model_kwargs["api_base"] = args.api_base

    model_cfg: dict = {
        "model_name": args.model,
        "cost_tracking": "ignore_errors",
        "model_kwargs": model_kwargs,
    }
    if args.registry_json and args.registry_json.is_file():
        model_cfg["litellm_model_registry"] = str(args.registry_json)

    merged = recursive_merge(
        get_config_from_spec("mini.yaml"),
        get_config_from_spec(str(args.override_yaml)),
        {
            "agent": {
                "output_path": str(traj_path),
                "step_limit": args.step_limit,
                "cost_limit": args.cost_limit,
            },
            "model": model_cfg,
            "environment": {
                "image": image,
                "cwd": "/testbed",
                "timeout": 300,
                "container_timeout": "2h",
                "interpreter": ["bash", "-c"],
                "run_args": ["--rm", "--network=none", "--platform", "linux/amd64"],
            },
        },
    )

    agent_cfg_dict = {k: v for k, v in merged["agent"].items() if k in AgentConfig.model_fields}
    env = None
    exit_status = "Unknown"
    cost = 0.0
    n_calls = 0
    patch = ""
    err_str = ""

    log(f"[run_{args.run_idx}] START {iid} (image={image})")
    try:
        env = DockerEnvironment(**merged["environment"])
        prepare_upstream_container(env, row)
        model = get_model(config=merged["model"])
        agent = DefaultAgent(model, env, **agent_cfg_dict)

        task = row["problem_statement"].rstrip() + TASK_GUIDELINES
        info = agent.run(task)
        exit_status = str(info.get("exit_status", "Unknown"))
        cost = float(getattr(agent, "cost", 0.0) or 0.0)
        n_calls = int(getattr(agent, "n_calls", 0) or 0)
        patch = extract_git_patch(env.container_id)
        patch_path.write_text(patch, encoding="utf-8")
        update_preds(preds_path, iid, args.model, patch)
    except Exception as exc:
        err_str = f"{type(exc).__name__}: {exc}"
        (inst_dir / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        log(f"[run_{args.run_idx}] ERROR {iid}: {err_str}")
    finally:
        if env is not None:
            try:
                env.cleanup()
            except Exception:
                pass

    dt = time.time() - t0
    log(
        f"[run_{args.run_idx}] DONE {iid}: status={exit_status} cost=${cost:.4f} "
        f"calls={n_calls} patch_bytes={len(patch)} time={dt:.1f}s err={err_str or 'none'}"
    )
    return {
        "instance_id": iid,
        "exit_status": exit_status,
        "cost": cost,
        "n_calls": n_calls,
        "patch_bytes": len(patch),
        "elapsed_sec": round(dt, 2),
        "error": err_str,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Symmetric Original Foresight-SWE runner (mini-swe-agent@2.4.6).")
    ap.add_argument("--dataset", type=Path, required=True, help="Path to pinned verified.jsonl.")
    ap.add_argument("--subset", choices=("parity12", "parity24"), default="parity12")
    ap.add_argument("--run-idx", type=int, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--model", type=str, default="openai/deepseek-flash")
    ap.add_argument("--api-base", type=str, default=os.environ.get("OPENAI_BASE_URL", "https://api.deepseek.com/v1"))
    ap.add_argument("--reasoning-effort", type=str, default="high")
    ap.add_argument("--step-limit", type=int, default=250)
    ap.add_argument("--cost-limit", type=float, default=1.0)
    ap.add_argument("--override-yaml", type=Path, default=SCRIPT_DIR / "harbor_mswea_override.yaml")
    ap.add_argument("--registry-json", type=Path, default=SCRIPT_DIR / "deepseek_flash_registry.json")
    ap.add_argument("--filter-ids", type=str, default="", help="Optional pipe-separated instance_id filter.")
    args = ap.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    target_ids = list(PARITY12_IDS if args.subset == "parity12" else PARITY24_IDS)
    if args.filter_ids:
        wanted = set(args.filter_ids.split("|"))
        target_ids = [i for i in target_ids if i in wanted]
    rows = load_rows(args.dataset, target_ids)

    log(f"Launching Original mini-swe-agent@2.4.6 run_{args.run_idx} ({len(target_ids)} tasks, workers={args.workers})")
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(run_one_instance, rows[iid], args) for iid in target_ids]
        for fut in concurrent.futures.as_completed(futs):
            results.append(fut.result())

    meta_path = args.out_dir / "agent_summary.json"
    meta_path.write_text(json.dumps(sorted(results, key=lambda x: x["instance_id"]), indent=2) + "\n", encoding="utf-8")
    errs = [r for r in results if r.get("error")]
    log(f"Finished run_{args.run_idx}: total={len(results)}, errors={len(errs)}")
    if errs:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
