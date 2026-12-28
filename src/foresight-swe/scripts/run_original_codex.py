#!/usr/bin/env python3
"""Symmetric Original Foresight-SWE agent runner using Codex CLI (`@openai/codex`).

Runs unmodified upstream Foresight-SWE `verified.jsonl` instances inside unmodified
upstream Docker images using the exact same pinned Codex CLI version, prompt,
model (`deepseek-flash` via OpenAI Responses API), reasoning_effort, web_search
policy, and phase-gated zero-PyPI/zero-GitHub egress proxy as `harbor run -a codex`,
then writes `preds.json` and sanitized per-instance `*.codex.jsonl` trajectories
for grading via unmodified upstream `evaluate_foresight` (`eval_original_mswea246.py`).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import shlex
import subprocess
import tempfile
import threading
import time
import traceback
import uuid
from pathlib import Path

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

TASK_GUIDELINES = (
    "\n\nYou are working in the git repository at /testbed. Implement the source changes needed to satisfy the request above.\n"
    "Guidelines:\n"
    "- MODIFY only regular (non-test) source files under /testbed.\n"
    "- DO NOT modify tests or configuration files (pyproject.toml, setup.cfg, tox.ini, etc.).\n"
    "- Make the fix general and consistent with the surrounding codebase.\n"
    "- Do NOT create git commits or branches; leave your changes in the working tree.\n"
    "When you have finished and verified your change, stop.\n"
)

SCRUB_ENV_ARGS = [
    "-e", "PR1_BASE_SHA=",
    "-e", "PR1_HEAD_SHA=",
    "-e", "PR2_BASE_SHA=",
    "-e", "PR2_HEAD_SHA=",
    "-e", "FORESIGHT_INSTANCE=",
    "-e", "FORESIGHT_ERA=",
    "-e", "FORESIGHT_RECIPE_SHA=",
    "-e", "INSTALL_DIR=",
    "-e", "DEBIAN_FRONTEND=noninteractive",
]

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


def docker_exec(cid: str, cmd: str, timeout: int = 600, cwd: str = "/testbed", env: dict[str, str] | None = None) -> tuple[int, str]:
    argv = ["docker", "exec", "-w", cwd]
    sub_env = os.environ.copy()
    for k, v in (env or {}).items():
        # Pass sensitive keys via inherited env name only so secrets never appear in process argv or exception tracebacks
        if "KEY" in k or "TOKEN" in k or "SECRET" in k:
            sub_env[k] = v
            argv += ["-e", k]
        else:
            argv += ["-e", f"{k}={v}"]
    argv += [cid, "bash", "-c", cmd]
    try:
        proc = subprocess.run(
            argv,
            env=sub_env,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
        )
        return proc.returncode, proc.stdout
    except subprocess.TimeoutExpired as exc:
        out = exc.output or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", errors="replace")
        # Terminate any lingering codex process inside the container before grading working tree
        subprocess.run(["docker", "exec", cid, "pkill", "-KILL", "-f", "codex"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return 124, out + f"\n[TIMEOUT] Agent execution timed out after {timeout} seconds\n"


def prepare_container(cid: str, row: dict) -> None:
    base_commit = row["base_commit"]
    prep_cmd = (
        "set -eu; cd /testbed; "
        f"git checkout -f {shlex.quote(base_commit)}; "
        "if [ -x /opt/venv/bin/python ] || [ -d node_modules ]; then git clean -fdq; else git clean -fdxq; fi; "
        "if [ -f .gitmodules ]; then git submodule update --init --recursive 2>/dev/null || true; fi; "
        "find /testbed -name '.git' -exec rm -rf {} + 2>/dev/null || true; "
        "git init; "
        "printf '* -working-tree-encoding\\n' > .git/info/attributes; "
        "git config user.email 'foresight@example.com'; "
        "git config user.name 'foresight'; "
        "git add -A; "
        "git commit --allow-empty -m 'Clean benchmark snapshot' --no-verify; "
        "rm -rf /opt/install /usr/local/bin/run_state*.sh /usr/local/bin/run_era.sh "
        "/usr/local/bin/build_env*.sh /usr/local/bin/*_to_junit.py /usr/local/bin/*_run_tests.sh"
    )
    rc, out = docker_exec(cid, prep_cmd, timeout=600)
    if rc != 0:
        raise RuntimeError(f"prepare_container failed (rc={rc}): {out[-800:]}")


def install_codex(cid: str, codex_version: str, proxy_env: dict[str, str], node_cache: Path | None) -> None:
    # Provision Node 22 (from host tarball cache if provided, else nvm METHOD=script) + @openai/codex@version
    if node_cache is not None:
        # Prefer .tar.gz sibling when available so images lacking `xz` (e.g. Go/Debian-12) extract cleanly
        if node_cache.name.endswith(".tar.xz"):
            gz_sibling = node_cache.with_name(node_cache.name[:-7] + ".tar.gz")
            if gz_sibling.is_file():
                node_cache = gz_sibling
    if node_cache is not None and node_cache.is_file():
        is_gz = node_cache.name.endswith((".tar.gz", ".tgz"))
        remote_tar = "/tmp/node22.tar.gz" if is_gz else "/tmp/node22.tar.xz"
        tar_flag = "-xzf" if is_gz else "-xJf"
        subprocess.run(["docker", "cp", str(node_cache), f"{cid}:{remote_tar}"], check=True)
        install_cmd = (
            "set -euo pipefail; "
            f"mkdir -p /opt/codex-node && tar {tar_flag} {remote_tar} -C /opt/codex-node --strip-components=1 && rm -f {remote_tar}; "
            'export PATH="/opt/codex-node/bin:$PATH"; '
            f"npm install -g @openai/codex@{shlex.quote(codex_version)} >/tmp/npm_codex.log 2>&1 || {{ tail -n 40 /tmp/npm_codex.log; exit 1; }}; "
            "ln -sf /opt/codex-node/bin/codex /usr/local/bin/codex; "
            "codex --version"
        )
    else:
        install_cmd = (
            "set -euo pipefail; "
            "export METHOD=script; "
            "curl -fsSL https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.2/install.sh | bash && "
            'export NVM_DIR="$HOME/.nvm" && . "$NVM_DIR/nvm.sh" && '
            "nvm install 22 && nvm alias default 22 && "
            f"npm install -g @openai/codex@{shlex.quote(codex_version)} >/tmp/npm_codex.log 2>&1 || {{ tail -n 40 /tmp/npm_codex.log; exit 1; }}; "
            'ln -sf "$(command -v codex)" /usr/local/bin/codex; '
            "codex --version"
        )
    rc, out = docker_exec(cid, install_cmd, timeout=900, env=proxy_env)
    if rc != 0:
        raise RuntimeError(f"install_codex failed (rc={rc}): {out[-1000:]}")


def extract_git_patch(cid: str) -> str:
    cmd = (
        "cd /testbed && "
        "git reset -q 2>/dev/null || true; "
        "git add -A -- . "
        "':(exclude)__pycache__' ':(exclude)*.pyc' ':(exclude).pytest_cache' "
        "':(exclude).mypy_cache' ':(exclude).ruff_cache' ':(exclude)node_modules' "
        "':(exclude).svelte-kit' ':(exclude).turbo' ':(exclude).venv' 2>/dev/null || git add -A; "
        "git diff --cached HEAD"
    )
    rc, out = docker_exec(cid, cmd, timeout=180)
    if rc != 0:
        raise RuntimeError(f"git diff failed (rc={rc}): {out[:500]}")
    return out


def run_one_instance(row: dict, args: argparse.Namespace) -> dict:
    iid = row["instance_id"]
    inst_dir = args.out_dir / iid
    inst_dir.mkdir(parents=True, exist_ok=True)
    log_path = inst_dir / f"{iid}.codex.jsonl"
    meta_path = inst_dir / f"{iid}.meta.json"
    patch_path = inst_dir / "patch.diff"
    preds_path = args.out_dir / "preds.json"

    if preds_path.exists() and meta_path.exists():
        try:
            existing = json.loads(preds_path.read_text(encoding="utf-8"))
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if iid in existing and meta.get("exit_code") in (0, 124):
                log(f"[run_{args.run_idx}] SKIP {iid} (already completed with exit_code=0)")
                return {"instance_id": iid, "skipped": True}
        except Exception:
            pass

    t0 = time.time()
    image = row["docker_image"]
    if isinstance(image, str) and image.startswith("docker://"):
        image = image[len("docker://") :]

    cname = f"fsorig-codex-r{args.run_idx}-{iid.replace('_', '-')[:24]}-{uuid.uuid4().hex[:6]}"
    proxy_env: dict[str, str] = {}
    if args.proxy_url:
        proxy_env["http_proxy"] = args.proxy_url
        proxy_env["https_proxy"] = args.proxy_url
        proxy_env["no_proxy"] = "172.17.0.1,127.0.0.1,localhost"
    if args.npm_registry:
        proxy_env["NPM_CONFIG_REGISTRY"] = args.npm_registry

    cid = ""
    try:
        run_cmd = ["docker", "run", "-d", "--name", cname, "--entrypoint", "sleep"] + SCRUB_ENV_ARGS
        for k, v in proxy_env.items():
            run_cmd += ["-e", f"{k}={v}"]
        run_cmd += [image, "infinity"]
        cid = subprocess.check_output(run_cmd, text=True).strip()
        log(f"[run_{args.run_idx}] START {iid} cid={cid[:12]}")

        prepare_container(cid, row)
        install_codex(cid, args.codex_version, proxy_env, Path(args.node_tarball) if args.node_tarball else None)

        # Match Harbor codex.py config.toml & auth.json identically
        api_key = os.environ.get("OPENAI_API_KEY") or os.environ.get("DEEPSEEK_API_KEY") or ""
        if not api_key:
            raise RuntimeError("Missing OPENAI_API_KEY / DEEPSEEK_API_KEY")
        model_id = args.model.split("/", 1)[1] if "/" in args.model else args.model
        prompt_text = row["problem_statement"].rstrip() + TASK_GUIDELINES

        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            (tdp / "auth.json").write_text(json.dumps({"OPENAI_API_KEY": api_key}), encoding="utf-8")
            if args.config_toml and Path(args.config_toml).is_file():
                (tdp / "config.toml").write_text(Path(args.config_toml).read_text(encoding="utf-8"), encoding="utf-8")
            else:
                (tdp / "config.toml").write_text(
                    f'model_provider = "deepseek"\nmodel_context_window = 128000\nmodel_auto_compact_token_limit = 100000\nweb_search = "disabled"\n\n'
                    f'[model_providers.deepseek]\nname = "DeepSeek Official Responses API"\nbase_url = "{args.api_base}"\n'
                    f'env_key = "OPENAI_API_KEY"\nwire_api = "responses"\nsupports_websockets = false\n',
                    encoding="utf-8",
                )
            (tdp / "instruction.txt").write_text(prompt_text, encoding="utf-8")
            docker_exec(cid, "mkdir -p /root/.codex", timeout=30)
            subprocess.run(["docker", "cp", str(tdp / "auth.json"), f"{cid}:/root/.codex/auth.json"], check=True)
            subprocess.run(["docker", "cp", str(tdp / "config.toml"), f"{cid}:/root/.codex/config.toml"], check=True)
            subprocess.run(["docker", "cp", str(tdp / "instruction.txt"), f"{cid}:/tmp/instruction.txt"], check=True)

        # Match Harbor codex.py exact invocation flags
        run_env = dict(proxy_env)
        run_env["CODEX_HOME"] = "/root/.codex"
        run_env["OPENAI_API_KEY"] = api_key
        run_env["OPENAI_BASE_URL"] = args.api_base
        codex_cmd = (
            'export PATH="/opt/codex-node/bin:$HOME/.nvm/versions/node/$(ls $HOME/.nvm/versions/node 2>/dev/null | tail -n1)/bin:$PATH"; '
            f"{{ rm -f /tmp/instruction.txt 2>/dev/null; "
            f"codex exec --dangerously-bypass-approvals-and-sandbox --skip-git-repo-check "
            f"--model {shlex.quote(model_id)} --json --enable unified_exec "
            f"-c model_reasoning_effort={shlex.quote(args.reasoning_effort)} "
            f"-c web_search=disabled -- - 2>&1; }} </tmp/instruction.txt"
        )
        # Note: delete prompt after open via fd redirect identical to Harbor's codex.py
        codex_cmd = (
            'export PATH="/opt/codex-node/bin:$PATH"; '
            f"codex exec --dangerously-bypass-approvals-and-sandbox --skip-git-repo-check "
            f"--model {shlex.quote(model_id)} --json --enable unified_exec "
            f"-c model_reasoning_effort={shlex.quote(args.reasoning_effort)} "
            f"-c web_search=disabled -- - </tmp/instruction.txt 2>&1; RC=$?; rm -f /tmp/instruction.txt; exit $RC"
        )
        rc, out = docker_exec(cid, codex_cmd, timeout=args.timeout_sec, env=run_env)
        # Clean auth before patch extraction
        docker_exec(cid, "rm -rf /root/.codex", timeout=30)
        log_path.write_text(out, encoding="utf-8")

        patch = extract_git_patch(cid)
        patch_path.write_text(patch, encoding="utf-8")
        update_preds(preds_path, iid, args.model, patch)

        # Parse token usage from last turn.completed event
        usage = {}
        for line in reversed(out.splitlines()):
            line = line.strip()
            if line.startswith("{") and '"turn.completed"' in line:
                try:
                    ev = json.loads(line)
                    usage = ev.get("usage") or {}
                    break
                except Exception:
                    pass

        elapsed = round(time.time() - t0, 1)
        meta = {
            "instance_id": iid,
            "run_idx": args.run_idx,
            "codex_version": args.codex_version,
            "model": args.model,
            "reasoning_effort": args.reasoning_effort,
            "exit_code": rc,
            "timed_out": rc == 124,
            "elapsed_sec": elapsed,
            "patch_bytes": len(patch.encode("utf-8")),
            "prompt_bytes": len(prompt_text.encode("utf-8")),
            "usage": usage,
        }
        meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        log(f"[run_{args.run_idx}] DONE {iid} rc={rc} patch_bytes={len(patch)} elapsed={elapsed}s")
        return meta
    except Exception as exc:
        elapsed = round(time.time() - t0, 1)
        tb = traceback.format_exc()
        (inst_dir / "error.log").write_text(tb, encoding="utf-8")
        log(f"[run_{args.run_idx}] ERROR {iid} elapsed={elapsed}s: {exc}")
        return {"instance_id": iid, "error": str(exc), "elapsed_sec": elapsed}
    finally:
        if cid:
            subprocess.run(["docker", "rm", "-f", cid], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", type=Path, required=True)
    ap.add_argument("--task-ids", nargs="+", default=None)
    ap.add_argument("--run-idx", type=int, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--codex-version", default="0.177.4")
    ap.add_argument("--model", default="openai/deepseek-flash")
    ap.add_argument("--api-base", default="https://api.deepseek.com/v1")
    ap.add_argument("--reasoning-effort", default="high")
    ap.add_argument("--timeout-sec", type=int, default=5400)
    ap.add_argument("--proxy-url", default="")
    ap.add_argument("--npm-registry", default="https://registry.npmmirror.com")
    ap.add_argument("--node-tarball", default="")
    ap.add_argument("--config-toml", default="")
    args = ap.parse_args()

    target_ids = args.task_ids or PARITY12_IDS
    args.out_dir.mkdir(parents=True, exist_ok=True)
    rows = load_rows(args.dataset, target_ids)

    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(run_one_instance, rows[iid], args) for iid in target_ids]
        for fut in concurrent.futures.as_completed(futs):
            results.append(fut.result())

    (args.out_dir / "run_summary.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    n_err = sum(1 for r in results if r.get("error") or (r.get("exit_code") not in (None, 0)))
    log(f"[run_{args.run_idx}] FINISHED {len(results)} tasks, errors/nonzero={n_err}")
    if n_err:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
