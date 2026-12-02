from __future__ import annotations

import json
import re
import secrets
import socketserver
import struct
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import optimization, optimization_docker as docker, optimization_native_docker as cli, settings

# The Docker Engine API endpoints that docker-py uses for OSWorld's provider container (DesktopEnv's docker provider
# and upstream's osworld_provider.py), on the socket DOCKER_HOST names. The provider runs in its slot service
# (optimization_native_provider.py); the other containers are those of the docker CLI, whose state this shares.
SOCKET = Path("/run/agentswe-docker/engine.sock")
API_VERSION = "1.44"
# The slot service of the containers created here, with the images, capabilities and devices it provides.
SLOT = "osworld-provider"
PROVIDED = cli.NATIVE["engine"]
ROUTES = (
    ("GET", r"/_ping"), ("GET", r"/version"), ("GET", r"/images/(?P<name>.+)/json"),
    ("POST", r"/containers/create"), ("POST", r"/containers/(?P<ref>[^/]+)/start"),
    ("GET", r"/containers/json"), ("GET", r"/containers/(?P<ref>[^/]+)/json"),
    ("GET", r"/containers/(?P<ref>[^/]+)/logs"), ("DELETE", r"/containers/(?P<ref>[^/]+)"),
)


class EngineError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def located(reference: str) -> tuple[str, dict]:
    with docker.state() as data:
        name = cli.resolve(data, reference)
        container = data["containers"].get(name)
    if container is None:
        raise EngineError(404, f"No such container: {reference}")
    return name, container


def create(query: dict, body: dict) -> dict:
    if body["Image"] not in PROVIDED["images"]:
        raise EngineError(404, f"No such image: {body['Image']}")
    host = body["HostConfig"]
    unsupported = set(host.get("CapAdd") or []) - set(PROVIDED["cap_add"])
    devices = {device["PathOnHost"] for device in host.get("Devices") or []} - set(PROVIDED["devices"])
    if unsupported or devices:
        raise EngineError(400, f"not available in the {SLOT} slot: {sorted(unsupported | devices)}")
    name = query.get("name", [f"agentswe-{secrets.token_hex(6)}"])[0]
    spec = {
        "name": name, "id": secrets.token_hex(32), "env": dict(item.split("=", 1) for item in body.get("Env") or []),
        "command": [*(body.get("Entrypoint") or []), *(body.get("Cmd") or [])],
        "binds": [cli.docker.volume(bind) for bind in host.get("Binds") or []],
        "ports": sorted({int(key.split("/")[0]) for key in host.get("PortBindings") or {}}),
        "sysctls": host.get("Sysctls") or {},
    }
    with docker.state() as data:
        if name in data["containers"]:
            raise EngineError(409, f'Conflict. The container name "/{name}" is already in use')
        data["containers"][name] = {"slot": SLOT, "id": spec["id"], "image": body["Image"], "networks": [docker.BRIDGE],
                                    "loopback": False, "labels": body.get("Labels") or {}, "spec": spec,
                                    "bindings": host.get("PortBindings") or {}}
    return {"Id": spec["id"], "Warnings": []}


def start(reference: str) -> None:
    name, container = located(reference)
    optimization.request(SLOT, {"kind": "run", "spec": container["spec"]})
    values = [(binding["HostIp"] or "0.0.0.0", int(binding["HostPort"] or 0), int(key.split("/")[0]))
              for key, bindings in container["bindings"].items() for binding in bindings]
    ports, relays = cli.publish(SLOT, values)
    with docker.state() as data:
        data["containers"][name].update(ports=ports, relays=relays)


def logs(reference: str, query: dict) -> bytes:
    """Docker's multiplexed log stream (the containers have no TTY): 8-byte frame headers, stdout 1, stderr 2."""
    _, container = located(reference)
    directory = settings.WORKER_DIR / f"slot-{container['slot']}" / container["id"]
    tail = query.get("tail", ["all"])[0]
    frames = b""
    for kind, stream in ((1, "stdout"), (2, "stderr")):
        if query.get(stream, ["0"])[0] not in ("1", "True", "true"):
            continue
        path = directory / stream
        lines = path.read_bytes().splitlines(keepends=True) if path.is_file() else []
        for line in lines if tail == "all" else lines[-int(tail):]:
            frames += struct.pack(">BxxxL", kind, len(line)) + line
    return frames


def listing() -> list[dict]:
    with docker.state() as data:
        containers = dict(data["containers"])
    found = [cli.details(name, container) for name, container in containers.items()]
    return [{"Id": value["Id"], "Names": [value["Name"]], "State": value["State"]["Status"],
             "Labels": value["Config"]["Labels"]} for value in found if value["State"]["Running"]]


def remove(reference: str) -> None:
    name, container = located(reference)
    cli.unpublish(container)
    optimization.request(container["slot"], {"kind": "rm", "name": name})
    with docker.state() as data:
        data["containers"].pop(name, None)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def answer(self, status: int, payload: object = None, raw: bytes | None = None,
               content_type: str = "application/json") -> None:
        body = raw if raw is not None else (b"" if payload is None else json.dumps(payload).encode())
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Api-Version", API_VERSION)
        self.end_headers()
        self.wfile.write(body)

    def route(self, method: str) -> None:
        url = urlparse(self.path)
        path = re.sub(r"^/v1\.\d+", "", url.path)
        query = parse_qs(url.query)
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else {}
        for verb, pattern in ROUTES:
            match = re.fullmatch(pattern, path)
            if verb == method and match:
                break
        else:
            print(f"docker engine: {method} {self.path} is not available in this task", file=sys.stderr, flush=True)
            self.answer(501, {"message": f"{method} {url.path} is not available in this task"})
            return
        values = {key: unquote(value) for key, value in match.groupdict().items()}
        try:
            if path == "/_ping":
                self.answer(200, raw=b"OK", content_type="text/plain")
            elif path == "/version":
                self.answer(200, {"ApiVersion": API_VERSION, "MinAPIVersion": "1.24", "Version": "agentswe",
                                  "Os": "linux", "Arch": "amd64"})
            elif path.startswith("/images/"):
                image = cli.IMAGES.get(values["name"])
                if image is None:
                    raise EngineError(404, f"No such image: {values['name']}")
                self.answer(200, image)
            elif path == "/containers/create":
                self.answer(201, create(query, body))
            elif path.endswith("/start"):
                start(values["ref"])
                self.answer(204)
            elif path == "/containers/json":
                self.answer(200, listing())
            elif path.endswith("/json"):
                self.answer(200, cli.details(*located(values["ref"])))
            elif path.endswith("/logs"):
                self.answer(200, raw=logs(values["ref"], query), content_type="application/vnd.docker.raw-stream")
            else:
                remove(values["ref"])
                self.answer(204)
        except EngineError as error:
            self.answer(error.status, {"message": str(error)})

    def do_GET(self) -> None:
        self.route("GET")

    def do_POST(self) -> None:
        self.route("POST")

    def do_DELETE(self) -> None:
        self.route("DELETE")

    def log_message(self, format: str, *args) -> None:
        print(f"docker engine: {format % args}", file=sys.stderr, flush=True)


class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def get_request(self):
        request, _ = super().get_request()
        return request, ("engine", 0)


def main() -> None:
    SOCKET.parent.mkdir(parents=True, exist_ok=True)
    SOCKET.unlink(missing_ok=True)
    with Server(str(SOCKET), Handler) as server:
        SOCKET.chmod(0o600)
        server.serve_forever()


if __name__ == "__main__":
    main()
