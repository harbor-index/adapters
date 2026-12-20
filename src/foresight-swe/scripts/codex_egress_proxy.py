#!/usr/bin/env python3
"""Container-ID-keyed phase-gated, zero-PyPI, zero-GitHub-agent-phase allowlisting proxy.

Tracks each container by its unique 64-char Docker Container ID (never suffers from Docker IP reuse):
  SETUP PHASE (before first CONNECT to api.deepseek.com):
    - HTTP GET/HEAD to deb.debian.org / security.debian.org / snapshot.debian.org
      (accelerated via mirrors.ustc.edu.cn for deb.debian.org, with local .deb disk cache)
    - HTTPS CONNECT to nodejs.org, registry.npmmirror.com, cdn.npmmirror.com, registry.npmjs.org
    - HTTPS CONNECT to raw.githubusercontent.com: strictly <= 5 conns and <= 350 KiB (nvm METHOD=script only)
    - ZERO github.com, api.github.com, pypi.org, files.pythonhosted.org even during setup!
  AGENT PHASE (permanently locked for that container ID upon first CONNECT to api.deepseek.com):
    - ONLY api.deepseek.com is allowed; every other host returns HTTP 403.
"""
import hashlib, http.client, os, pathlib, select, socket, socketserver, subprocess, sys, threading, time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlsplit

UPSTREAM_PROXY = os.environ["UPSTREAM_PROXY"]
UP_PARTS = urlsplit(UPSTREAM_PROXY)
UP_HOST = UP_PARTS.hostname
UP_PORT = UP_PARTS.port or 3128
APT_CACHE_DIR = pathlib.Path(os.environ.get("APT_CACHE_DIR", "")) if os.environ.get("APT_CACHE_DIR") else None
if APT_CACHE_DIR:
    APT_CACHE_DIR.mkdir(parents=True, exist_ok=True)

SETUP_CONNECT_HOSTS = {
    "nodejs.org",
    "registry.npmmirror.com",
    "cdn.npmmirror.com",
    "registry.npmjs.org",
    "deb.debian.org",
    "security.debian.org",
    "snapshot.debian.org",
}
SETUP_HTTP_HOSTS = {"deb.debian.org", "security.debian.org", "snapshot.debian.org"}
NVM_HOST = "raw.githubusercontent.com"
NVM_MAX_CONNS = 5
NVM_MAX_BYTES = 350000
LLM_HOST = "api.deepseek.com"

STATE_LOCK = threading.Lock()
AGENT_PHASE_CIDS: set[str] = set()
NVM_CONNS_BY_CID: dict[str, int] = {}
IP_TO_CID_CACHE: dict[str, str] = {}
IP_CACHE_TS = 0.0

LOG_LOCK = threading.Lock()
LOG_PATH = os.environ.get("EGRESS_LOG", "")

def resolve_cid(ip: str) -> str:
    global IP_TO_CID_CACHE, IP_CACHE_TS
    now = time.monotonic()
    with STATE_LOCK:
        if now - IP_CACHE_TS < 2.0 and ip in IP_TO_CID_CACHE:
            return IP_TO_CID_CACHE[ip]
    mapping: dict[str, str] = {}
    try:
        q = subprocess.check_output(["docker", "ps", "-q"], text=True, timeout=5).split()
        if q:
            out = subprocess.check_output(
                ["docker", "inspect", "--format", "{{.Id}} {{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}"] + q,
                text=True, timeout=5,
            )
            for line in out.splitlines():
                parts = line.split()
                if len(parts) >= 2:
                    cid = parts[0][:12]
                    for addr in parts[1:]:
                        if addr:
                            mapping[addr] = cid
    except Exception:
        pass
    with STATE_LOCK:
        if mapping:
            IP_TO_CID_CACHE = mapping
            IP_CACHE_TS = time.monotonic()
        return IP_TO_CID_CACHE.get(ip, f"ip:{ip}")

def log_event(cid, phase, action, target, detail=""):
    line = f"[{datetime.now(timezone.utc).isoformat()}] cid={cid} phase={phase} {action} {target} {detail}\n"
    with LOG_LOCK:
        if LOG_PATH:
            with open(LOG_PATH, "a") as f:
                f.write(line)
        else:
            sys.stderr.write(line)

def tunnel(c_sock, u_sock, max_bytes=None):
    socks = [c_sock, u_sock]
    total = 0
    try:
        while True:
            r, _, _ = select.select(socks, [], [], 300)
            if not r:
                break
            for s in r:
                data = s.recv(65536)
                if not data:
                    return total
                total += len(data)
                if max_bytes is not None and total > max_bytes:
                    return total
                (u_sock if s is c_sock else c_sock).sendall(data)
    except Exception:
        pass
    return total

class ProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, fmt, *args):
        pass

    def do_CONNECT(self):
        ip = self.client_address[0]
        cid = resolve_cid(ip)
        target = self.path
        host = target.rsplit(":", 1)[0].lower()

        with STATE_LOCK:
            if host == LLM_HOST:
                AGENT_PHASE_CIDS.add(cid)
                phase = "agent"
                allowed = True
                byte_cap = None
            elif cid in AGENT_PHASE_CIDS:
                phase = "agent"
                allowed = False
                byte_cap = None
            else:
                phase = "setup"
                if host in SETUP_CONNECT_HOSTS:
                    allowed = True
                    byte_cap = None
                elif host == NVM_HOST and NVM_CONNS_BY_CID.get(cid, 0) < NVM_MAX_CONNS:
                    NVM_CONNS_BY_CID[cid] = NVM_CONNS_BY_CID.get(cid, 0) + 1
                    allowed = True
                    byte_cap = NVM_MAX_BYTES
                else:
                    allowed = False
                    byte_cap = None

        if not allowed:
            log_event(cid, phase, "BLOCKED_CONNECT", target)
            self.send_response(403, "Forbidden by Phase-Gated Parity Allowlist")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        log_event(cid, phase, "ALLOW_CONNECT", target)
        try:
            up = socket.create_connection((UP_HOST, UP_PORT), timeout=30)
            up.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\nProxy-Connection: keep-alive\r\n\r\n".encode("ascii"))
            buf = b""
            while b"\r\n\r\n" not in buf:
                chunk = up.recv(4096)
                if not chunk:
                    raise RuntimeError("Upstream closed during CONNECT")
                buf += chunk
            status_line = buf.split(b"\r\n", 1)[0].decode("latin1")
            if " 200 " not in status_line:
                log_event(cid, phase, "UPSTREAM_ERR", target, status_line)
                self.send_response(502)
                self.send_header("Content-Length", "0")
                self.end_headers()
                up.close()
                return
            self.wfile.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            self.wfile.flush()
            nbytes = tunnel(self.connection, up, max_bytes=byte_cap)
            if byte_cap is not None:
                log_event(cid, phase, "NVM_CLOSED", target, f"bytes={nbytes}")
            up.close()
        except Exception as e:
            log_event(cid, phase, "ERR_CONNECT", target, str(e))
            try:
                self.send_response(502)
                self.send_header("Content-Length", "0")
                self.end_headers()
            except Exception:
                pass

    def _forward_http(self):
        self.close_connection = True
        ip = self.client_address[0]
        cid = resolve_cid(ip)
        u = urlsplit(self.path)
        host = (u.hostname or "").lower()
        with STATE_LOCK:
            in_agent = cid in AGENT_PHASE_CIDS
        phase = "agent" if in_agent else "setup"
        if in_agent or host not in SETUP_HTTP_HOSTS:
            log_event(cid, phase, f"BLOCKED_{self.command}", self.path)
            self.send_response(403, "Forbidden by Phase-Gated Parity Allowlist")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        # Serve cached immutable .deb files directly from local disk cache
        is_deb = self.command == "GET" and u.path.endswith(".deb") and APT_CACHE_DIR is not None
        cache_file = None
        if is_deb:
            key = hashlib.sha256(self.path.encode("utf-8")).hexdigest()
            cache_file = APT_CACHE_DIR / f"{key}.deb"
            if cache_file.is_file():
                data = cache_file.read_bytes()
                log_event(cid, phase, "ALLOW_GET_CACHED", host + u.path[:70])
                self.send_response(200, "OK")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Content-Type", "application/vnd.debian.binary-package")
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(data)
                self.wfile.flush()
                return

        req_url = self.path
        fwd_host = host
        if host == "deb.debian.org":
            req_url = self.path.replace("://deb.debian.org", "://mirrors.ustc.edu.cn", 1)
            fwd_host = "mirrors.ustc.edu.cn"
        log_event(cid, phase, f"ALLOW_{self.command}", host + u.path[:70])

        conn = None
        try:
            clen = int(self.headers.get("Content-Length", "0") or "0")
            body = self.rfile.read(clen) if clen > 0 else None
            fwd_headers = {
                k: v for k, v in self.headers.items()
                if k.lower() not in ("proxy-connection", "connection", "keep-alive", "host")
            }
            fwd_headers["Host"] = fwd_host
            fwd_headers["Connection"] = "close"
            conn = http.client.HTTPConnection(UP_HOST, UP_PORT, timeout=60)
            conn.request(self.command, req_url, body=body, headers=fwd_headers)
            resp = conn.getresponse()
            self.send_response(resp.status, resp.reason)
            for k, v in resp.getheaders():
                if k.lower() in ("transfer-encoding", "connection", "keep-alive", "proxy-connection"):
                    continue
                self.send_header(k, v)
            self.send_header("Connection", "close")
            self.end_headers()
            if self.command != "HEAD":
                chunks = [] if (is_deb and resp.status == 200) else None
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
                    if chunks is not None:
                        chunks.append(chunk)
                if chunks is not None and cache_file is not None:
                    tmp = cache_file.with_suffix(f".tmp.{os.getpid()}.{threading.get_ident()}")
                    tmp.write_bytes(b"".join(chunks))
                    tmp.replace(cache_file)
        except Exception as e:
            log_event(cid, phase, f"ERR_{self.command}", self.path, str(e))
            try:
                self.send_response(502)
                self.send_header("Content-Length", "0")
                self.end_headers()
            except Exception:
                pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    do_GET = _forward_http
    do_HEAD = _forward_http
    do_POST = _forward_http

class ThreadedTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True

if __name__ == "__main__":
    host = sys.argv[1] if len(sys.argv) > 1 else "0.0.0.0"
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 18130
    with ThreadedTCPServer((host, port), ProxyHandler) as srv:
        print(f"Codex container-ID phase-gated zero-PyPI proxy listening on {host}:{port}", flush=True)
        srv.serve_forever()
