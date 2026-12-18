"""Container runtime scripts, thin CLI wrappers, Compose templates, and Harbor verifier runner."""

from __future__ import annotations

import json
from typing import Any

PINNED_BASE_IMAGE = (
    "acciolyk/accio_bench@"
    "sha256:1e9cf5c72a56794175b7d06ece036b92e296e6b7e9e9a7fa244026f6acea3859"
)

CAB_TCP_PROXY_PY = """#!/usr/bin/env python3
\"\"\"Lightweight asyncio TCP forwarder for CommerceAgentBench Harbor containers.

Each positional spec has the form ``BIND_HOST:BIND_PORT:TARGET_HOST:TARGET_PORT``.
If ``BIND_HOST:BIND_PORT`` is already listening locally (for example, when two
services share a network namespace under an egress sidecar), that spec is skipped
cleanly so startup remains idempotent.
\"\"\"
from __future__ import annotations

import asyncio
import errno
import socket
import sys


def _already_listening(host: str, port: int) -> bool:
    probe_host = "127.0.0.1" if host in ("0.0.0.0", "") else host
    try:
        with socket.create_connection((probe_host, port), timeout=0.35):
            return True
    except OSError:
        return False


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            chunk = await reader.read(65536)
            if not chunk:
                break
            writer.write(chunk)
            await writer.drain()
    except Exception:
        pass
    finally:
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass


async def _handle_client(
    client_reader: asyncio.StreamReader,
    client_writer: asyncio.StreamWriter,
    target_host: str,
    target_port: int,
) -> None:
    try:
        upstream_reader, upstream_writer = await asyncio.open_connection(
            target_host, target_port
        )
    except Exception:
        try:
            client_writer.close()
            await client_writer.wait_closed()
        except Exception:
            pass
        return
    await asyncio.gather(
        _pipe(client_reader, upstream_writer),
        _pipe(upstream_reader, client_writer),
    )


async def main(specs: list[str]) -> None:
    servers: list[asyncio.AbstractServer] = []
    for raw in specs:
        bind_host, bind_port_s, target_host, target_port_s = raw.split(":", 3)
        bind_port = int(bind_port_s)
        target_port = int(target_port_s)
        if _already_listening(bind_host, bind_port):
            print(
                f"[cab-tcp-proxy] {bind_host}:{bind_port} already listening; skipping",
                flush=True,
            )
            continue
        try:
            srv = await asyncio.start_server(
                lambda r, w, th=target_host, tp=target_port: _handle_client(r, w, th, tp),
                host=bind_host,
                port=bind_port,
            )
        except OSError as exc:
            if exc.errno == errno.EADDRINUSE:
                print(
                    f"[cab-tcp-proxy] {bind_host}:{bind_port} EADDRINUSE; skipping",
                    flush=True,
                )
                continue
            raise
        servers.append(srv)
        print(
            f"[cab-tcp-proxy] forwarding {bind_host}:{bind_port} -> {target_host}:{target_port}",
            flush=True,
        )
    while True:
        await asyncio.sleep(3600)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(0)
    asyncio.run(main(sys.argv[1:]))
"""


def build_cli_thin_wrapper(port: int) -> str:
    """Build the world-readable HTTP thin client placed at /usr/local/bin/<bin>."""
    return "\n".join(
        [
            "#!/usr/bin/env python3",
            "import base64, json, os, sys, urllib.error, urllib.request",
            f"URL = 'http://127.0.0.1:{port}/__cli/exec'",
            "def maybe_file_payload(argv):",
            "    files = {}",
            "    for arg in argv:",
            "        if not arg or arg.startswith('-') or arg in files:",
            "            continue",
            "        path = os.path.abspath(arg)",
            "        try:",
            "            st = os.stat(path)",
            "        except OSError:",
            "            continue",
            "        if not os.path.isfile(path) or st.st_size > 1024 * 1024:",
            "            continue",
            "        try:",
            "            with open(path, 'rb') as fh:",
            "                content = base64.b64encode(fh.read()).decode('ascii')",
            "        except OSError:",
            "            continue",
            "        files[arg] = {'path': path, 'content_b64': content}",
            "    return files",
            "def daemon_usable_cwd():",
            "    try:",
            "        cwd = os.getcwd()",
            "    except OSError:",
            "        return ''",
            "    parts = [p for p in cwd.split('/') if p]",
            "    probe = '/'",
            "    for part in [''] + parts:",
            "        probe = os.path.join(probe, part) if part else '/'",
            "        try:",
            "            if not os.stat(probe).st_mode & 0o001:",
            "                return ''",
            "        except OSError:",
            "            return ''",
            "    return cwd",
            "argv = sys.argv[1:]",
            "stdin = None if sys.stdin.isatty() else sys.stdin.buffer.read().decode('utf-8', 'surrogateescape')",
            "env = {k: v for k, v in os.environ.items() if k in ('NO_COLOR', 'TERM', 'COLUMNS', 'LINES', 'LANG', 'LC_ALL')}",
            "payload = {'argv': argv, 'stdin': stdin or '', 'cwd': daemon_usable_cwd(), 'env': env, 'files': maybe_file_payload(argv)}",
            "req = urllib.request.Request(URL, data=json.dumps(payload).encode('utf-8'), headers={'Content-Type': 'application/json'})",
            "try:",
            "    with urllib.request.urlopen(req, timeout=180) as resp:",
            "        result = json.loads(resp.read().decode('utf-8'))",
            "except urllib.error.URLError as exc:",
            "    sys.stderr.write(f'Error: CLI mock daemon unavailable: {exc}\\n')",
            "    sys.exit(127)",
            "sys.stdout.write(result.get('stdout') or '')",
            "sys.stderr.write(result.get('stderr') or '')",
            "sys.exit(int(result.get('exit_code', 1)))",
            "",
        ]
    )


def build_cab_main_start_sh(*, ports: list[int], requires_browser: bool) -> str:
    """Build /usr/local/bin/cab-main-start.sh for the `main` container."""
    proxy_specs = " ".join(f"127.0.0.1:{p}:mock:{p}" for p in ports)
    lines = [
        "#!/usr/bin/env bash",
        "set -euo pipefail",
        "",
        "mkdir -p /task /task/outputs /task/tmp",
        "if [ -d /opt/cab_task_seed ]; then",
        "  cp -a /opt/cab_task_seed/. /task/",
        "fi",
        "chmod 0777 /task /task/outputs /task/tmp",
        "if [ -d /task/workspace ]; then",
        "  chmod -R a+rX /task/workspace",
        "fi",
    ]
    if ports:
        lines.extend(
            [
                f"nohup python3 /usr/local/bin/cab-tcp-proxy.py {proxy_specs} >/tmp/cab-main-proxy.log 2>&1 &",
                "python3 - <<'PY'",
                "import socket, time",
                f"ports = {ports!r}",
                "deadline = time.time() + 45.0",
                "for p in ports:",
                "    while True:",
                "        try:",
                "            with socket.create_connection(('127.0.0.1', p), timeout=1.0):",
                "                break",
                "        except OSError:",
                "            if time.time() >= deadline:",
                "                raise SystemExit(f'Port 127.0.0.1:{p} did not become reachable in main')",
                "            time.sleep(0.25)",
                "PY",
            ]
        )
    if requires_browser:
        lines.extend(
            [
                "# Start Xvfb + Chromium CDP (:9222/:9223) + noVNC (:6080) for browser tasks.",
                "if ! python3 -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:9222/json/version', timeout=1)\" >/dev/null 2>&1; then",
                "  if [ -x /entrypoint.sh ]; then",
                "    env -u INSTRUCTION -u HUMAN_MODE nohup /entrypoint.sh >/tmp/cab-browser-entrypoint.log 2>&1 &",
                "  elif [ -x /usr/local/bin/entrypoint.sh ]; then",
                "    env -u INSTRUCTION -u HUMAN_MODE nohup /usr/local/bin/entrypoint.sh >/tmp/cab-browser-entrypoint.log 2>&1 &",
                "  else",
                "    if command -v Xvfb >/dev/null 2>&1 && [ ! -e /tmp/.X99-lock ]; then",
                "      nohup Xvfb :99 -screen 0 1280x900x24 >/tmp/cab-xvfb.log 2>&1 &",
                "      sleep 0.5",
                "    fi",
                "    CHROME_BIN=$(command -v google-chrome || command -v google-chrome-stable || command -v chromium || command -v chromium-browser || true)",
                "    if [ -n \"$CHROME_BIN\" ]; then",
                "      DISPLAY=:99 nohup \"$CHROME_BIN\" --no-sandbox --disable-dev-shm-usage --disable-gpu --remote-debugging-address=127.0.0.1 --remote-debugging-port=9222 --user-data-dir=/tmp/cab-chrome-profile about:blank >/tmp/cab-chrome.log 2>&1 &",
                "    fi",
                "  fi",
                "fi",
            ]
        )
    lines.extend(
        [
            "touch /tmp/cab_main.ready",
            "exec sleep infinity",
            "",
        ]
    )
    return "\n".join(lines)


CAB_MOCK_START_PY = """#!/usr/bin/env python3
\"\"\"Supervisor entrypoint for the isolated `mock` sidecar container.\"\"\"
from __future__ import annotations

import json
import os
import pwd
import socket
import subprocess
import sys
import time
from pathlib import Path


def _drop_to_mocksvc(uid: int, gid: int):
    def _preexec() -> None:
        try:
            os.initgroups("mocksvc", gid)
        except PermissionError:
            pass
        os.setgid(gid)
        os.setuid(uid)

    return _preexec


def _can_connect(host: str, port: int, timeout: float = 0.75) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def main() -> int:
    spec = json.loads(Path("/etc/cab_mock_spec.json").read_text(encoding="utf-8"))
    token = Path("/etc/cab_verifier_token").read_text(encoding="utf-8").strip()
    task_id = spec["task_id"]
    ports: list[int] = [int(p) for p in spec.get("ports", [])]

    for p in ("/task", "/task/outputs", "/task/tmp"):
        os.makedirs(p, exist_ok=True)
        os.chmod(p, 0o777)

    pw = pwd.getpwnam("mocksvc")
    mock_workdir = f"/var/lib/mocksvc/{task_id}"
    os.makedirs(mock_workdir, exist_ok=True)
    os.makedirs(f"{mock_workdir}/tmp", exist_ok=True)
    subprocess.run(
        ["chown", "-R", "mocksvc:mocksvc", mock_workdir, "/benchmark/runtime"],
        check=True,
    )

    env = os.environ.copy()
    env.update(spec["launch_env"])
    env["MOCK_VERIFIER_TOKEN"] = token
    env["HOME"] = "/var/lib/mocksvc"
    env["USER"] = "mocksvc"
    env["LOGNAME"] = "mocksvc"

    launch_script = spec["launch_command"]
    proc = subprocess.run(
        ["bash", "-lc", launch_script],
        env=env,
        preexec_fn=_drop_to_mocksvc(pw.pw_uid, pw.pw_gid),
        stdin=subprocess.DEVNULL,
        stdout=sys.stdout,
        stderr=sys.stderr,
    )
    sys.stdout.flush()
    sys.stderr.flush()
    if proc.returncode != 0:
        sys.stderr.write(f"[cab-mock-start] mock launch exited with {proc.returncode}\\n")
        return proc.returncode

    # Wait for all declared ports on 127.0.0.1 and expose any loopback-only
    # listeners on the container's bridge interface so `main` can reach `mock:<port>`.
    try:
        container_ip = socket.gethostbyname(socket.gethostname())
    except OSError:
        container_ip = ""

    bridge_specs: list[str] = []
    deadline = time.time() + 45.0
    for port in ports:
        while not _can_connect("127.0.0.1", port):
            if time.time() >= deadline:
                sys.stderr.write(f"[cab-mock-start] port 127.0.0.1:{port} not listening\\n")
                return 3
            time.sleep(0.3)
        if container_ip and container_ip != "127.0.0.1" and not _can_connect(container_ip, port):
            bridge_specs.append(f"{container_ip}:{port}:127.0.0.1:{port}")

    if bridge_specs:
        subprocess.Popen(
            ["python3", "/usr/local/bin/cab-tcp-proxy.py", *bridge_specs],
            stdout=sys.stdout,
            stderr=sys.stderr,
        )
        for spec_item in bridge_specs:
            bhost, bport_s, _, _ = spec_item.split(":", 3)
            bport = int(bport_s)
            for _ in range(40):
                if _can_connect(bhost, bport):
                    break
                time.sleep(0.1)

    Path("/tmp/mock_services.ready").write_text("ok\\n", encoding="utf-8")
    print("[cab-mock-start] all mock services healthy and ready", flush=True)
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    raise SystemExit(main())
"""


def build_mock_dockerfile() -> str:
    return "\n".join(
        [
            f"FROM --platform=linux/amd64 {PINNED_BASE_IMAGE}",
            "",
            "RUN mkdir -p /benchmark/runtime/tasks /benchmark/runtime/private /task /task/outputs /task/tmp",
            "COPY cab-tcp-proxy.py /usr/local/bin/cab-tcp-proxy.py",
            "COPY cab-mock-start.py /usr/local/bin/cab-mock-start.py",
            "COPY cab_mock_spec.json /etc/cab_mock_spec.json",
            "COPY .verifier_token /etc/cab_verifier_token",
            "COPY runtime/ /benchmark/runtime/",
            "RUN for d in /benchmark/runtime/tasks/*/services/logistics_tracker; do \\",
            "      if [ -d \"$d\" ] && [ ! -e \"$d/node_modules\" ]; then \\",
            "        ln -s /opt/mock_services/reddit_mock/node_modules \"$d/node_modules\"; \\",
            "      fi; \\",
            "    done \\",
            "    && chmod 0755 /usr/local/bin/cab-tcp-proxy.py /usr/local/bin/cab-mock-start.py \\",
            "    && chmod 0400 /etc/cab_mock_spec.json /etc/cab_verifier_token \\",
            "    && chown -R mocksvc:mocksvc /benchmark/runtime",
            "",
            "WORKDIR /var/lib/mocksvc",
            "",
        ]
    )


def build_docker_compose_yaml(*, task_id: str, has_mock: bool) -> str:
    if not has_mock:
        return "\n".join(
            [
                "services:",
                "  main:",
                "    platform: linux/amd64",
                "    entrypoint: [\"/usr/local/bin/cab-main-start.sh\"]",
                "    healthcheck:",
                "      test: [\"CMD\", \"test\", \"-f\", \"/tmp/cab_main.ready\"]",
                "      interval: 1s",
                "      timeout: 5s",
                "      retries: 120",
                "",
            ]
        )
    return "\n".join(
        [
            "services:",
            "  mock:",
            f"    image: hb__cab_mock__{task_id}",
            "    platform: linux/amd64",
            "    build:",
            "      context: ./mock",
            "    entrypoint: [\"python3\", \"/usr/local/bin/cab-mock-start.py\"]",
            "    volumes:",
            "      - task_data:/task",
            "    healthcheck:",
            "      test: [\"CMD\", \"test\", \"-f\", \"/tmp/mock_services.ready\"]",
            "      interval: 1s",
            "      timeout: 5s",
            "      retries: 90",
            "",
            "  main:",
            "    platform: linux/amd64",
            "    entrypoint: [\"/usr/local/bin/cab-main-start.sh\"]",
            "    depends_on:",
            "      mock:",
            "        condition: service_healthy",
            "    volumes:",
            "      - task_data:/task",
            "    healthcheck:",
            "      test: [\"CMD\", \"test\", \"-f\", \"/tmp/cab_main.ready\"]",
            "      interval: 1s",
            "      timeout: 5s",
            "      retries: 60",
            "",
            "volumes:",
            "  task_data:",
            "",
        ]
    )


GRADE_HARBOR_PY = """#!/usr/bin/env python3
\"\"\"Harbor verifier entrypoint wrapping CommerceAgentBench task graders.\"\"\"
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reward-file", default="/logs/verifier/reward.txt")
    args = parser.parse_args()

    tests_root = Path("/tests")
    sys.path.insert(0, str(tests_root))
    from bench_core.reward import build_binary_final_reward

    meta = json.loads((tests_root / "verifier_meta.json").read_text(encoding="utf-8"))
    task_id = meta["task_id"]
    case_dir = tests_root / meta.get("case_relpath", "case")
    verifier_dir = Path("/logs/verifier")
    verifier_dir.mkdir(parents=True, exist_ok=True)
    output_dir = Path("/task/outputs")
    output_dir.mkdir(parents=True, exist_ok=True)

    raw_reward_path = verifier_dir / "raw_reward.json"
    final_reward_path = verifier_dir / "final_reward.json"
    result_json_path = verifier_dir / "result.json"
    trajectory_json_path = verifier_dir / "trajectory.json"

    if not result_json_path.is_file():
        result_json_path.write_text(
            json.dumps(
                [
                    {
                        "scenarioName": task_id,
                        "agentId": "harbor",
                        "passed": True,
                        "totalActions": 1,
                        "passedActions": 1,
                        "failedActions": 0,
                        "results": [
                            {
                                "actionIndex": 0,
                                "actionType": "chat",
                                "passed": True,
                                "responseText": "",
                            }
                        ],
                    }
                ],
                ensure_ascii=False,
            )
            + "\\n",
            encoding="utf-8",
        )
    if not trajectory_json_path.is_file():
        trajectory_json_path.write_text(
            json.dumps(
                {"response_text": "", "tool_calls": [], "tool_progress": [], "usage": {}},
                ensure_ascii=False,
            )
            + "\\n",
            encoding="utf-8",
        )

    env = os.environ.copy()
    env.update(
        {
            "RESULT_JSON": str(result_json_path),
            "RUBRIC_JSON": str(case_dir / meta["rubric"]),
            "REWARD_JSON": str(raw_reward_path),
            "FINAL_REWARD_JSON": str(final_reward_path),
            "TRAJECTORY_JSON": str(trajectory_json_path),
            "TASK_MD": str(case_dir / meta["entrypoint"]),
            "RUN_DIR": str(verifier_dir),
            "WORKSPACE_DIR": "/task",
            "OUTPUT_DIR": str(output_dir),
            "PRIVATE_DIR": str(case_dir / "private") if (case_dir / "private").is_dir() else "",
            "BENCH_ROOT": str(tests_root),
            "REPO_ROOT": str(tests_root),
            "PYTHONPATH": f"{tests_root}{os.pathsep}{env.get('PYTHONPATH', '')}",
            "CONTAINER_TASK_DIR": "/task",
            "CONTAINER_PRIVATE_DIR": str(case_dir / "private") if (case_dir / "private").is_dir() else "",
            "CONTAINER_WORKDIR": "/task",
            "CONTAINER_OUTPUT_DIR": "/task/outputs",
        }
    )

    token_file = tests_root / ".verifier_token"
    if token_file.is_file():
        env["MOCK_VERIFIER_TOKEN"] = token_file.read_text(encoding="utf-8").strip()

    for k, v in meta.get("mock_urls", {}).items():
        env[k] = v

    if meta.get("uses_llm_judge"):
        gemini_key = (
            env.get("BENCH_LLM_JUDGE_API_KEY")
            or env.get("GEMINI_API_KEY")
            or env.get("GOOGLE_API_KEY")
            or ""
        ).strip()
        openai_key = (env.get("OPENAI_API_KEY") or "").strip()
        explicit_provider = (env.get("BENCH_LLM_JUDGE_PROVIDER") or "").strip()
        if explicit_provider:
            env["BENCH_LLM_JUDGE_PROVIDER"] = explicit_provider
        elif gemini_key:
            env["BENCH_LLM_JUDGE_PROVIDER"] = "gemini"
            env["GEMINI_API_KEY"] = gemini_key
        elif openai_key:
            env["BENCH_LLM_JUDGE_PROVIDER"] = "openai"
        else:
            # Offline deterministic fallback when no external judge API key is supplied
            # (e.g., local Harbor `nop` / `oracle` validation).
            env["BENCH_LLM_JUDGE_PROVIDER"] = "mock"
        if not (env.get("BENCH_LLM_JUDGE_MODEL") or "").strip():
            env["BENCH_LLM_JUDGE_MODEL"] = "gemini-3.1-pro-preview"

    log_path = verifier_dir / "verifier.log"
    proc = subprocess.run(
        ["bash", str(case_dir / meta["test_script"])],
        cwd=str(case_dir),
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    log_path.write_text(proc.stdout or "", encoding="utf-8")
    sys.stdout.write(proc.stdout or "")
    sys.stdout.flush()

    raw_reward: dict[str, Any] = {"reward": 0, "passed": False}
    if raw_reward_path.is_file():
        try:
            raw_reward = json.loads(raw_reward_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raw_reward = {"reward": 0, "passed": False, "error": f"invalid raw_reward.json: {exc}"}

    final_reward = build_binary_final_reward(
        raw_reward,
        verifier_exit=proc.returncode,
        agent_exec_returncode=0,
        agent_early_terminated=False,
    )
    final_reward_path.write_text(
        json.dumps(final_reward, ensure_ascii=False, indent=2) + "\\n",
        encoding="utf-8",
    )

    binary_score = 1.0 if final_reward.get("passed") else 0.0
    reward_file = Path(args.reward_file)
    reward_file.parent.mkdir(parents=True, exist_ok=True)
    reward_file.write_text(f"{binary_score:.1f}\\n", encoding="utf-8")

    check_summary = final_reward.get("check_summary") or {}
    print(
        f"[commerce-agent-bench] task={task_id} reward={binary_score:.1f} "
        f"raw_score={final_reward.get('raw_score')} "
        f"checks={check_summary.get('passed')}/{check_summary.get('total')} "
        f"passed={final_reward.get('passed')}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
"""
