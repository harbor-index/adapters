"""Container runtime scripts, thin CLI wrappers, Compose templates, and Harbor verifier runner."""

from __future__ import annotations

import shlex

PINNED_BASE_IMAGE = (
    "acciolyk/accio_bench@"
    "sha256:1e9cf5c72a56794175b7d06ece036b92e296e6b7e9e9a7fa244026f6acea3859"
)

CAB_TCP_PROXY_PY = """#!/usr/bin/env python3
\"\"\"Lightweight asyncio loopback TCP forwarder.

Each positional spec has the form ``BIND_HOST:BIND_PORT:TARGET_HOST:TARGET_PORT``.
If ``BIND_HOST:BIND_PORT`` is already listening locally (for example, when two
services share a network namespace), that spec is skipped cleanly so startup
remains idempotent.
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
                f"[tcp-proxy] {bind_host}:{bind_port} already listening; skipping",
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
                    f"[tcp-proxy] {bind_host}:{bind_port} EADDRINUSE; skipping",
                    flush=True,
                )
                continue
            raise
        servers.append(srv)
        print(
            f"[tcp-proxy] forwarding {bind_host}:{bind_port} -> {target_host}:{target_port}",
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
            "    sys.stderr.write(f'Error: CLI service unavailable: {exc}\\n')",
            "    sys.exit(127)",
            "sys.stdout.write(result.get('stdout') or '')",
            "sys.stderr.write(result.get('stderr') or '')",
            "sys.exit(int(result.get('exit_code', 1)))",
            "",
        ]
    )


def build_cab_main_start_sh(
    *, task_id: str, ports: list[int], requires_browser: bool
) -> str:
    """Build /usr/local/bin/cab-main-start.sh for the `main` container."""
    proxy_specs = " ".join(f"127.0.0.1:{p}:mock:{p}" for p in ports)
    uploads_dir = shlex.quote(f"/tmp/openclaw/uploads/{task_id}")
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
        "mkdir -p /tmp/openclaw/uploads",
        f"rm -rf {uploads_dir}",
        "if [ -d /task/workspace ]; then",
        f"  cp -a /task/workspace {uploads_dir}",
        "elif [ -d /opt/cab_task_seed ]; then",
        f"  cp -a /opt/cab_task_seed {uploads_dir}",
        "else",
        f"  mkdir -p {uploads_dir}",
        "fi",
        f"chmod -R a+rX {uploads_dir}",
        f"ln -sfn {uploads_dir} /tmp/openclaw/uploads/workspace",
        "mkdir -p /root/.openclaw/agents/main/sessions",
        "rm -rf /root/.openclaw/workspace && ln -s /task /root/.openclaw/workspace",
        "ln -sfn /task /root/workspace",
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
                "# Start Xvfb + Chromium CDP (:9222) for browser workflows without recording overhead.",
                "if ! python3 -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:9222/json/version', timeout=1)\" >/dev/null 2>&1; then",
                "  if command -v Xvfb >/dev/null 2>&1 && [ ! -e /tmp/.X99-lock ]; then",
                "    nohup Xvfb :99 -screen 0 1280x900x24 >/tmp/cab-xvfb.log 2>&1 &",
                "    sleep 0.5",
                "  fi",
                "  if [ -x /usr/lib/chromium/chromium ]; then",
                "    CHROME_BIN=/usr/lib/chromium/chromium",
                "  else",
                "    CHROME_BIN=$(command -v google-chrome || command -v google-chrome-stable || command -v chromium || command -v chromium-browser || true)",
                "  fi",
                "  if [ -n \"$CHROME_BIN\" ]; then",
                "    mkdir -p /tmp/chrome-profile",
                "    DBUS_SESSION_BUS_ADDRESS=disabled: DISPLAY=:99 nohup \"$CHROME_BIN\" --window-size=1280,900 --window-position=0,0 --no-first-run --no-default-browser-check --no-sandbox --no-zygote --disable-gpu --disable-software-rasterizer --disable-dev-shm-usage --disable-background-networking --disable-sync --disable-blink-features=AutomationControlled --remote-debugging-address=127.0.0.1 --remote-debugging-port=9222 --remote-allow-origins=* --user-data-dir=/tmp/chrome-profile about:blank >/tmp/cab-chrome.log 2>&1 &",
                "  fi",
                "  for _ in $(seq 1 60); do",
                "    if python3 -c \"import json, urllib.request; d=json.loads(urllib.request.urlopen('http://127.0.0.1:9222/json/list', timeout=1).read()); assert any(t.get('type')=='page' and t.get('webSocketDebuggerUrl') for t in d)\" >/dev/null 2>&1; then",
                "      break",
                "    fi",
                "    sleep 0.5",
                "  done",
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


CAB_MOCK_SNAPSHOT_PY = """#!/usr/bin/env python3
\"\"\"Authoritative mock HTTP state snapshot helper running strictly inside `mock`.\"\"\"
from __future__ import annotations

import base64
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

FIXED_GET_PATHS: tuple[str, ...] = (
    "/__bench/state",
    "/__bench/audit",
    "/api/state",
    "/api/audit",
    "/api/events",
    "/api/booking-state",
    "/api/access-log",
    "/api/sessions",
    "/health",
    "/__bench/health",
)


def _fetch_endpoint(port: int, path: str, token: str) -> dict[str, Any] | None:
    url = f"http://127.0.0.1:{port}{path}"
    headers = {
        "Accept": "application/json, text/plain, */*",
    }
    if token:
        headers["X-Mock-Verifier-Token"] = token
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, method="GET", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read()
            ctype = resp.headers.get("Content-Type", "application/json")
            return {
                "status": int(resp.status),
                "content_type": ctype,
                "body_b64": base64.b64encode(raw).decode("ascii"),
            }
    except urllib.error.HTTPError as exc:
        raw = exc.read() if hasattr(exc, "read") else b""
        ctype = exc.headers.get("Content-Type", "application/json") if exc.headers else "application/json"
        return {
            "status": int(exc.code),
            "content_type": ctype,
            "body_b64": base64.b64encode(raw).decode("ascii"),
        }
    except Exception:
        return None


def _decode_json_if_200(entry: dict[str, Any] | None) -> Any:
    if not entry or entry.get("status") != 200:
        return None
    try:
        raw = base64.b64decode(entry["body_b64"])
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return None


def _extract_session_ids(payload: Any) -> list[str]:
    items: list[Any] = []
    if isinstance(payload, list):
        items = payload
    elif isinstance(payload, dict):
        cand = payload.get("sessions")
        if isinstance(cand, list):
            items = cand
        elif isinstance(cand, dict):
            items = list(cand.values())
    sids: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        for key in ("sessionId", "id", "session_id"):
            val = item.get(key)
            if isinstance(val, (str, int)) and str(val).strip():
                s = str(val).strip()
                if s not in sids:
                    sids.append(s)
                break
    return sids


def _extract_file_ids(payload: Any) -> list[str]:
    fids: list[str] = []

    def _visit(node: Any) -> None:
        if isinstance(node, dict):
            files_val = node.get("files")
            if isinstance(files_val, dict):
                for k, v in files_val.items():
                    if isinstance(k, str) and k.strip() and k.strip() not in fids:
                        fids.append(k.strip())
                    if isinstance(v, dict):
                        for fk in ("id", "file_id", "fileId"):
                            fv = v.get(fk)
                            if isinstance(fv, (str, int)) and str(fv).strip() not in fids:
                                fids.append(str(fv).strip())
            elif isinstance(files_val, list):
                for v in files_val:
                    if isinstance(v, dict):
                        for fk in ("id", "file_id", "fileId"):
                            fv = v.get(fk)
                            if isinstance(fv, (str, int)) and str(fv).strip() not in fids:
                                fids.append(str(fv).strip())
            state_sub = node.get("state")
            if isinstance(state_sub, dict):
                _visit(state_sub)

    _visit(payload)
    return fids


def capture_http_snapshot(ports: list[int], token: str) -> dict[str, Any]:
    ports_map: dict[str, dict[str, dict[str, Any]]] = {}
    for port in ports:
        endpoints: dict[str, dict[str, Any]] = {}
        for path in FIXED_GET_PATHS:
            res = _fetch_endpoint(port, path, token)
            if res is not None:
                endpoints[path] = res

        sessions_json = _decode_json_if_200(endpoints.get("/api/sessions"))
        for sid in _extract_session_ids(sessions_json):
            quoted = urllib.parse.quote(sid, safe="")
            for dyn_path in (f"/api/state/{quoted}", f"/api/score/{quoted}", f"/api/state/{sid}", f"/api/score/{sid}"):
                if dyn_path not in endpoints:
                    res = _fetch_endpoint(port, dyn_path, token)
                    if res is not None:
                        endpoints[dyn_path] = res

        state_json = _decode_json_if_200(endpoints.get("/api/state"))
        for fid in _extract_file_ids(state_json):
            quoted = urllib.parse.quote(fid, safe="")
            for dyn_path in (f"/api/files/{quoted}/content", f"/api/files/{fid}/content"):
                if dyn_path not in endpoints:
                    res = _fetch_endpoint(port, dyn_path, token)
                    if res is not None:
                        endpoints[dyn_path] = res

        ports_map[str(port)] = endpoints
    return {"ports": ports_map}
"""


CAB_MOCK_START_PY = """#!/usr/bin/env python3
\"\"\"Supervisor entrypoint for the isolated `mock` sidecar container.\"\"\"
from __future__ import annotations

import json
import os
import pwd
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from cab_mock_snapshot import capture_http_snapshot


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


def _start_early_terminate_poller(
    *,
    early_cfg: dict,
    ports: list[int],
    primary_port: int,
    token: str,
) -> None:
    poll_path = str(early_cfg.get("poll_path") or "/api/sessions")
    if not poll_path.startswith("/"):
        poll_path = "/" + poll_path
    interval = max(1.0, float(early_cfg.get("poll_interval_sec", 5.0)))
    match_kind = str(early_cfg.get("match_kind") or "list_any_field_equals")
    match_field = str(early_cfg.get("match_field") or "status")
    match_value = str(early_cfg.get("match_value") or "submitted")
    url = f"http://127.0.0.1:{primary_port}{poll_path}"
    frozen_path = Path("/var/lib/mocksvc/frozen_early_terminate.json")

    def _loop() -> None:
        while not frozen_path.exists():
            time.sleep(interval)
            try:
                headers = {"X-Mock-Verifier-Token": token} if token else {}
                req = urllib.request.Request(url, headers=headers, method="GET")
                with urllib.request.urlopen(req, timeout=5) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
            except Exception:
                continue
            matched = False
            if match_kind == "list_any_field_equals" and isinstance(body, list):
                for item in body:
                    if isinstance(item, dict) and str(item.get(match_field)) == match_value:
                        matched = True
                        break
            if matched:
                snap = capture_http_snapshot(ports, token)
                payload = {
                    "early_terminated": True,
                    "triggered_at": time.time(),
                    "reason": f"{match_kind}: {match_field}={match_value} matched at {url}",
                    "http_snapshot": snap,
                }
                tmp = frozen_path.with_suffix(".tmp")
                tmp.write_text(json.dumps(payload, ensure_ascii=False) + "\\n", encoding="utf-8")
                tmp.replace(frozen_path)
                print(f"[cab-mock-start] froze first-submit snapshot ({payload['reason']})", flush=True)
                return

    t = threading.Thread(target=_loop, daemon=True)
    t.start()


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
    mock_outputs = "/var/lib/mocksvc/mock_outputs"
    os.makedirs(f"{mock_workdir}/tmp", exist_ok=True)
    os.makedirs(f"{mock_outputs}/mock_audit", exist_ok=True)
    os.makedirs(f"{mock_outputs}/mock_state", exist_ok=True)
    subprocess.run(
        ["chown", "-R", "mocksvc:mocksvc", mock_workdir, mock_outputs, "/benchmark/runtime"],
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

    early_cfg = spec.get("early_terminate")
    if isinstance(early_cfg, dict) and ports:
        primary_port = int(spec.get("primary_port") or ports[0])
        _start_early_terminate_poller(
            early_cfg=early_cfg,
            ports=ports,
            primary_port=primary_port,
            token=token,
        )

    Path("/tmp/mock_services.ready").write_text("ok\\n", encoding="utf-8")
    print("[cab-mock-start] all mock services healthy and ready", flush=True)
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    raise SystemExit(main())
"""


CAB_MOCK_COLLECT_PY = """#!/usr/bin/env python3
\"\"\"Collect hook executed inside `mock` after `main` stops to export mock-private evidence.\"\"\"
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from cab_mock_snapshot import capture_http_snapshot


def main() -> int:
    spec = json.loads(Path("/etc/cab_mock_spec.json").read_text(encoding="utf-8"))
    token = Path("/etc/cab_verifier_token").read_text(encoding="utf-8").strip()
    ports: list[int] = [int(p) for p in spec.get("ports", [])]

    collect_dir = Path("/var/lib/mocksvc/verifier_collect")
    if collect_dir.exists():
        shutil.rmtree(collect_dir)
    collect_dir.mkdir(parents=True, exist_ok=True)

    frozen_path = Path("/var/lib/mocksvc/frozen_early_terminate.json")
    early_terminated = False
    early_reason: str | None = None
    if frozen_path.is_file():
        frozen = json.loads(frozen_path.read_text(encoding="utf-8"))
        snapshot = frozen["http_snapshot"]
        early_terminated = bool(frozen.get("early_terminated", True))
        early_reason = frozen.get("reason")
    else:
        snapshot = capture_http_snapshot(ports, token)

    (collect_dir / "http_snapshot.json").write_text(
        json.dumps(snapshot, ensure_ascii=False) + "\\n",
        encoding="utf-8",
    )
    (collect_dir / "collect_meta.json").write_text(
        json.dumps(
            {
                "task_id": spec["task_id"],
                "early_terminated": early_terminated,
                "early_reason": early_reason,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\\n",
        encoding="utf-8",
    )

    mock_outputs = Path("/var/lib/mocksvc/mock_outputs")
    if mock_outputs.is_dir():
        shutil.copytree(mock_outputs, collect_dir / "mock_outputs")

    os.chmod("/var/lib/mocksvc", 0o755)
    subprocess.run(["chmod", "-R", "a+rX", str(collect_dir)], check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
"""


def build_mock_dockerfile() -> str:
    return "\n".join(
        [
            f"FROM --platform=linux/amd64 {PINNED_BASE_IMAGE}",
            "",
            "RUN mkdir -p /benchmark/runtime/tasks /benchmark/runtime/private /var/lib/mocksvc/mock_outputs /task /task/outputs /task/tmp",
            "COPY cab-tcp-proxy.py /usr/local/bin/cab-tcp-proxy.py",
            "COPY cab_mock_snapshot.py /usr/local/bin/cab_mock_snapshot.py",
            "COPY cab-mock-start.py /usr/local/bin/cab-mock-start.py",
            "COPY cab-mock-collect.py /usr/local/bin/cab-mock-collect.py",
            "COPY cab_mock_spec.json /etc/cab_mock_spec.json",
            "COPY .verifier_token /etc/cab_verifier_token",
            "COPY runtime/ /benchmark/runtime/",
            "RUN for d in /benchmark/runtime/tasks/*/services/logistics_tracker; do \\",
            "      if [ -d \"$d\" ] && [ ! -e \"$d/node_modules\" ]; then \\",
            "        ln -s /opt/mock_services/reddit_mock/node_modules \"$d/node_modules\"; \\",
            "      fi; \\",
            "    done \\",
            "    && chmod 0755 /usr/local/bin/cab-tcp-proxy.py /usr/local/bin/cab_mock_snapshot.py /usr/local/bin/cab-mock-start.py /usr/local/bin/cab-mock-collect.py \\",
            "    && chmod 0400 /etc/cab_mock_spec.json /etc/cab_verifier_token \\",
            "    && chown -R mocksvc:mocksvc /benchmark/runtime /var/lib/mocksvc/mock_outputs",
            "",
            "WORKDIR /var/lib/mocksvc",
            "",
        ]
    )


def build_verifier_dockerfile() -> str:
    """Build tests/Dockerfile for Harbor's separate verifier container."""
    return "\n".join(
        [
            f"FROM --platform=linux/amd64 {PINNED_BASE_IMAGE}",
            "",
            "COPY . /tests/",
            "RUN mkdir -p /task /task/outputs /logs/verifier && chmod 0755 /tests/test.sh /tests/grade_harbor.py",
            "",
            "WORKDIR /tests",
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
\"\"\"Separate-verifier entrypoint wrapping CommerceAgentBench task graders.\"\"\"
from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


def _start_snapshot_replay_servers(snapshot: dict[str, Any]) -> list[ThreadingHTTPServer]:
    servers: list[ThreadingHTTPServer] = []
    ports_map = snapshot.get("ports") or {}
    for port_str, endpoints in ports_map.items():
        port = int(port_str)
        route_table: dict[str, tuple[int, str, bytes]] = {}
        for path, entry in endpoints.items():
            raw = base64.b64decode(entry.get("body_b64") or "")
            status = int(entry.get("status", 200))
            ctype = str(entry.get("content_type") or "application/json")
            route_table[path] = (status, ctype, raw)
            unquoted = urllib.parse.unquote(path)
            route_table.setdefault(unquoted, (status, ctype, raw))

        class _ReplayHandler(BaseHTTPRequestHandler):
            _routes = route_table

            def do_GET(self) -> None:  # noqa: N802
                parsed_path = urllib.parse.urlsplit(self.path).path or "/"
                hit = self._routes.get(parsed_path) or self._routes.get(
                    urllib.parse.unquote(parsed_path)
                )
                if hit is None:
                    body = b'{"error":"not_found_in_mock_snapshot"}'
                    self.send_response(404)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                status, ctype, body = hit
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        srv = ThreadingHTTPServer(("127.0.0.1", port), _ReplayHandler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        servers.append(srv)
    return servers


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

    # Unconditionally strip any mock_audit / mock_state directories from main's
    # /task/outputs artifact so agent-written files can never spoof mock audits,
    # then overlay authoritative sidecar-collected mock_outputs if present.
    for untrusted_sub in ("mock_audit", "mock_state"):
        cand = output_dir / untrusted_sub
        if cand.is_symlink() or cand.is_file():
            cand.unlink()
        elif cand.is_dir():
            shutil.rmtree(cand)

    collect_dir = Path("/var/lib/mocksvc/verifier_collect")
    early_terminated = False
    replay_servers: list[ThreadingHTTPServer] = []
    if meta.get("has_mock_services"):
        snapshot_path = collect_dir / "http_snapshot.json"
        collect_meta_path = collect_dir / "collect_meta.json"
        if not snapshot_path.is_file():
            raise RuntimeError(
                f"Missing sidecar verifier snapshot {snapshot_path} for mock task {task_id}"
            )
        if collect_meta_path.is_file():
            cmeta = json.loads(collect_meta_path.read_text(encoding="utf-8"))
            early_terminated = bool(cmeta.get("early_terminated", False))
        sidecar_outputs = collect_dir / "mock_outputs"
        if sidecar_outputs.is_dir():
            for sub in ("mock_audit", "mock_state"):
                src_sub = sidecar_outputs / sub
                if src_sub.is_dir():
                    shutil.copytree(src_sub, output_dir / sub)
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        replay_servers = _start_snapshot_replay_servers(snapshot)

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
        allow_mock = (env.get("CAB_ALLOW_MOCK_JUDGE") or "").strip().lower() in {
            "1",
            "true",
            "yes",
        }
        gemini_key = (
            env.get("BENCH_LLM_JUDGE_API_KEY")
            or env.get("GEMINI_API_KEY")
            or env.get("GOOGLE_API_KEY")
            or ""
        ).strip()
        openai_key = (env.get("OPENAI_API_KEY") or "").strip()
        explicit_provider = (env.get("BENCH_LLM_JUDGE_PROVIDER") or "").strip().lower()
        if explicit_provider == "mock":
            if not allow_mock:
                raise RuntimeError(
                    "BENCH_LLM_JUDGE_PROVIDER=mock is disabled by default; set "
                    "CAB_ALLOW_MOCK_JUDGE=1 explicitly for offline smoke testing."
                )
            env["BENCH_LLM_JUDGE_PROVIDER"] = "mock"
        elif explicit_provider == "gemini":
            if not gemini_key:
                raise RuntimeError(
                    f"Task {task_id} requires GEMINI_API_KEY (or BENCH_LLM_JUDGE_API_KEY) "
                    "for BENCH_LLM_JUDGE_PROVIDER=gemini."
                )
            env["BENCH_LLM_JUDGE_PROVIDER"] = "gemini"
            env["GEMINI_API_KEY"] = gemini_key
        elif explicit_provider == "openai":
            if not openai_key and not (env.get("BENCH_LLM_JUDGE_API_KEY") or "").strip():
                raise RuntimeError(
                    f"Task {task_id} requires OPENAI_API_KEY (or BENCH_LLM_JUDGE_API_KEY) "
                    "for BENCH_LLM_JUDGE_PROVIDER=openai."
                )
            env["BENCH_LLM_JUDGE_PROVIDER"] = "openai"
        elif explicit_provider:
            env["BENCH_LLM_JUDGE_PROVIDER"] = explicit_provider
        elif gemini_key:
            env["BENCH_LLM_JUDGE_PROVIDER"] = "gemini"
            env["GEMINI_API_KEY"] = gemini_key
        elif openai_key:
            env["BENCH_LLM_JUDGE_PROVIDER"] = "openai"
        else:
            raise RuntimeError(
                f"Task {task_id} uses LLM-judge rubric checks, but no judge API key was "
                "configured (export GEMINI_API_KEY for default gemini-3.1-pro-preview, "
                "or OPENAI_API_KEY with BENCH_LLM_JUDGE_PROVIDER=openai; mock judge is "
                "opt-in only via CAB_ALLOW_MOCK_JUDGE=1 BENCH_LLM_JUDGE_PROVIDER=mock)."
            )
        if not (env.get("BENCH_LLM_JUDGE_MODEL") or "").strip():
            env["BENCH_LLM_JUDGE_MODEL"] = "gemini-3.1-pro-preview"

    try:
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
    finally:
        for srv in replay_servers:
            srv.shutdown()

    if not raw_reward_path.is_file():
        # Missing raw_reward.json raises a verifier error so infrastructure causes
        # (judge, sidecar collect, mock startup) surface loudly. During parity runs,
        # inspect verifier.log and rerun ONLY on confirmed infrastructure causes; if
        # a grader crashed on the agent's own output, score it 0.0 on both sides.
        raise RuntimeError(
            f"Grader for {task_id} exited with code {proc.returncode} without writing {raw_reward_path}"
        )
    raw_reward = json.loads(raw_reward_path.read_text(encoding="utf-8"))
    if not isinstance(raw_reward, dict):
        raise RuntimeError(f"Grader for {task_id} wrote non-object raw_reward.json")

    if meta.get("uses_llm_judge") and int(raw_reward.get("llm_checks_skipped") or 0) > 0:
        raise RuntimeError(
            f"LLM judge checks were skipped or errored on {task_id} "
            f"(llm_checks_skipped={raw_reward.get('llm_checks_skipped')}); "
            "treating trial as verifier/judge infrastructure failure."
        )

    final_reward = build_binary_final_reward(
        raw_reward,
        verifier_exit=proc.returncode,
        agent_exec_returncode=0,
        agent_early_terminated=early_terminated,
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
        f"passed={final_reward.get('passed')} early_terminated={early_terminated}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
"""
