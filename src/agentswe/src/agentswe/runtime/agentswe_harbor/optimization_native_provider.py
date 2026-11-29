from __future__ import annotations

import json
import os
import shutil
import signal
import socketserver
import subprocess
import sys
import threading
import traceback
from pathlib import Path

# The slot service that runs OSWorld's provider container (optimization_native_engine.py), from the provider image, one at
# a time as upstream's VM admission gate admits them. Like a container of Docker's bridge network, each one gets a
# network namespace of its own behind a veth pair, which this service's address reaches for its published ports, and
# a mount namespace with its bind mounts, a fresh /storage and its own host name. It runs without the capability
# this service has for those mounts. This service has no Optimization runtime package around it, so it runs as a
# script with the standard library only.
SLOT = "osworld-provider"
WORKER_DIR = Path("/var/agentswe/worker")
SOCKET = WORKER_DIR / f"slot-{SLOT}.sock"
LOGS = WORKER_DIR / f"slot-{SLOT}"
SCRATCH = Path("/var/lib/agentswe-provider")
NETNS = "agentswe-provider"
VETH = "agentswe-provider"
GATEWAY, ADDRESS, SUBNET = "100.127.255.1", "100.127.255.2", "100.127.255.0/30"
CHAIN = "AGENTSWE-PROVIDER"
IPTABLES = "iptables-legacy"
IN_NETNS = ["ip", "netns", "exec", NETNS]


def sh(command: list[str]) -> None:
    subprocess.run(command, check=True, capture_output=True)


def netns_pids() -> list[int]:
    listed = subprocess.run(["ip", "netns", "pids", NETNS], capture_output=True, text=True)
    return [int(pid) for pid in listed.stdout.split()] if listed.returncode == 0 else []


def network_up(ports: list[int], sysctls: dict[str, str]) -> None:
    sh(["ip", "netns", "add", NETNS])
    sh(["ip", "link", "add", VETH, "type", "veth", "peer", "name", "eth0", "netns", NETNS])
    sh(["ip", "address", "add", f"{GATEWAY}/30", "dev", VETH])
    sh(["ip", "link", "set", VETH, "up"])
    for command in (["ip", "link", "set", "lo", "up"], ["ip", "address", "add", f"{ADDRESS}/30", "dev", "eth0"],
                    ["ip", "link", "set", "eth0", "up"], ["ip", "route", "add", "default", "via", GATEWAY],
                    *(["sysctl", "-w", f"{key}={value}"] for key, value in sysctls.items())):
        sh([*IN_NETNS, *command])
    if ports:
        sh([IPTABLES, "-t", "nat", "-A", CHAIN, "-p", "tcp", "-m", "multiport", "--dports",
            ",".join(map(str, ports)), "-j", "DNAT", "--to-destination", ADDRESS])


def network_down() -> None:
    for pid in netns_pids():
        os.kill(pid, signal.SIGKILL)
    if Path(f"/run/netns/{NETNS}").exists():
        sh(["ip", "netns", "delete", NETNS])
    sh([IPTABLES, "-t", "nat", "-F", CHAIN])


class Provider:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.spec: dict | None = None
        self.process: subprocess.Popen | None = None

    def run(self, spec: dict) -> dict:
        with self.lock:
            if self.spec is not None:
                raise RuntimeError(f"the {SLOT} slot runs one container at a time ({self.spec['name']} runs)")
            self.spec = spec
        case, logs = SCRATCH / spec["id"], LOGS / spec["id"]
        (case / "storage").mkdir(parents=True)
        logs.mkdir(parents=True)
        (case / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
        network_up(spec["ports"], spec["sysctls"])
        with (logs / "stdout").open("wb") as stdout, (logs / "stderr").open("wb") as stderr:
            self.process = subprocess.Popen(
                [*IN_NETNS, "unshare", "--mount", "--uts", "--propagation", "private", "--",
                 sys.executable, __file__, "enter", str(case / "spec.json")],
                stdout=stdout, stderr=stderr, start_new_session=True)
        return {"id": spec["id"]}

    def inspect(self, name: str) -> dict:
        if self.spec is None or self.spec["name"] != name:
            return {"exists": False}
        return {"exists": True, "id": self.spec["id"], "running": self.process.poll() is None}

    def remove(self, name: str) -> bool:
        with self.lock:
            if self.spec is None or self.spec["name"] != name:
                return False
            network_down()
            self.process.wait()
            shutil.rmtree(SCRATCH / self.spec["id"])
            shutil.rmtree(LOGS / self.spec["id"])
            self.spec = self.process = None
        return True


class Handler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        request = json.loads(self.rfile.readline())
        provider: Provider = self.server.provider
        try:
            kind = request["kind"]
            if kind == "run":
                response = provider.run(request["spec"])
            elif kind == "inspect":
                response = provider.inspect(request["name"])
            elif kind == "rm":
                response = {"removed": provider.remove(request["name"])}
            else:
                raise ValueError(f"unknown request: {kind}")
        except Exception as exc:
            traceback.print_exc()
            response = {"error": f"{type(exc).__name__}: {exc}"}
        self.wfile.write(json.dumps(response).encode() + b"\n")


class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True


def enter(spec_path: Path) -> None:
    """In the container's namespaces: its bind mounts and /storage, its host name, then its command without
    CAP_SYS_ADMIN, which the provider container does not have."""
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    for source, target, read_only in spec["binds"]:
        sh(["mount", "--bind", source, target])
        if read_only:
            sh(["mount", "-o", "remount,bind,ro", target])
    sh(["mount", "--bind", str(spec_path.parent / "storage"), "/storage"])
    sh(["hostname", spec["id"][:12]])
    environment = {key: value for key, value in os.environ.items() if not key.startswith("AGENTSWE_")}
    environment |= spec["env"] | {"HOSTNAME": spec["id"][:12]}
    os.execvpe("setpriv", ["setpriv", "--bounding-set", "-sys_admin", "--inh-caps", "-sys_admin", *spec["command"]],
               environment)


def main() -> None:
    if sys.argv[1:2] == ["enter"]:
        enter(Path(sys.argv[2]))
    sh([IPTABLES, "-t", "nat", "-N", CHAIN])
    sh([IPTABLES, "-t", "nat", "-A", "PREROUTING", "-i", "eth0", "-j", CHAIN])
    sh([IPTABLES, "-t", "nat", "-A", "POSTROUTING", "-s", SUBNET, "-j", "MASQUERADE"])
    SCRATCH.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    SOCKET.unlink(missing_ok=True)
    with Server(str(SOCKET), Handler) as server:
        SOCKET.chmod(0o600)
        server.provider = Provider()
        print(f"AgentSWE {SLOT} slot listening on {SOCKET}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
