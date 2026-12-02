from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import signal
import sys
import tarfile
import time
from pathlib import Path

from . import optimization, optimization_docker as docker, optimization_native_relay as relay, settings

# The docker commands of upstream's OSWorld and TerminalBench controllers: optimization_docker.py's, plus labels,
# published ports, --format, logs, ps, port and the images of their containers, which the adapter records with the
# identity the controllers check (native.json: images, and what the engine API's slot service provides), and the
# TerminalBench controller's `docker load` of its locked image archives.
NATIVE = json.loads((Path(os.environ["AGENTSWE_HARBOR_ROOT"]) / "native.json").read_text(encoding="utf-8"))
IMAGES = NATIVE["images"]
# Slot <name> is the compose service <AGENTSWE_SLOT_SERVICE>-<name>.
SLOT_SERVICE = os.environ["AGENTSWE_SLOT_SERVICE"]
SLOT_RELAY_SEC = 30
TEMPLATE = re.compile(r"\{\{\s*(json\s+)?((?:\.\w+)+)\s*\}\}")


def render(template: str, value: dict) -> str:
    """The Go templates the controllers pass to --format: {{.Path}} and {{json .Path}}."""
    def field(match: re.Match) -> str:
        found = value
        for key in match.group(2).split(".")[1:]:
            found = found[key]
        if match.group(1):
            return json.dumps(found, separators=(",", ":"))
        return str(found).lower() if isinstance(found, bool) else str(found)
    return TEMPLATE.sub(field, template)


def output(values: list[dict], template: str | None) -> None:
    if template:
        for value in values:
            print(render(template, value))
    else:
        print(json.dumps(values, indent=4))


def resolve(data: dict, reference: str) -> str | None:
    """A container by name or by a prefix of its id."""
    if reference in data["containers"]:
        return reference
    return next((name for name, container in data["containers"].items()
                 if len(reference) >= 12 and container["id"].startswith(reference)), None)


def published(value: str) -> tuple[str, int, int]:
    """-p [[host-ip:]host-port:]container-port[/tcp]; host port 0 or empty: a free one."""
    parts = value.removesuffix("/tcp").split(":")
    host = parts[-3] if len(parts) > 2 else "0.0.0.0"
    port = int(parts[-2] or 0) if len(parts) > 1 else 0
    return host, port, int(parts[-1])


def slot_relay(slot: int, port: int) -> dict:
    """A relay in a case slot from a Unix socket of the state volume to a container's port on the slot's loopback."""
    name = f"agentswe-relay-{secrets.token_hex(6)}"
    path = settings.WORKER_DIR / f"{name}.sock"
    spec = {"name": name, "id": secrets.token_hex(32), "detach": True, "remove": True, "mounts": [],
            "env": {"PYTHONPATH": os.environ["PYTHONPATH"]}, "user": "root", "loopback": False,
            "aliases": [], "command": [sys.executable, "-m", "agentswe_harbor.optimization_native_relay", str(path),
                                       f"127.0.0.1:{port}"]}
    optimization.request(slot, {"kind": "run", "spec": spec})
    deadline = time.monotonic() + SLOT_RELAY_SEC
    while not path.exists():
        if time.monotonic() > deadline:
            raise RuntimeError(f"the relay to port {port} in slot {slot} did not start")
        time.sleep(0.1)
    return {"slot": slot, "name": name, "path": str(path)}


def publish(slot, values: list[tuple[str, int, int]]) -> tuple[dict, list[dict]]:
    """Relays from the controller's container to the container's port: the case slots (numbered) refuse connections
    from outside them, so a case slot's is reached through a relay in it; the OSWorld provider's slot service takes
    them on its address."""
    ports, relays = {}, []
    for host, port, container in values:
        if isinstance(slot, int):
            relays.append(slot_relay(slot, container))
            target = relays[-1]["path"]
        else:
            target = f"{SLOT_SERVICE}-{slot}:{container}"
        pid, port = relay.start(f"{host}:{port}", target)
        relays.append({"pid": pid, "start": docker.process_start(pid)})
        ports.setdefault(f"{container}/tcp", []).append({"HostIp": host, "HostPort": str(port)})
    return ports, relays


def unpublish(container: dict) -> None:
    for item in container.get("relays", []):
        if "slot" in item:
            optimization.request(item["slot"], {"kind": "rm", "name": item["name"]})
            Path(item["path"]).unlink(missing_ok=True)
        elif docker.process_start(item["pid"]) == item["start"]:
            os.kill(item["pid"], signal.SIGTERM)


def run(args) -> int:
    args.name = args.name or f"agentswe-{secrets.token_hex(6)}"
    code = docker.run(args)
    if code or not (args.detach or not args.rm):
        return code
    with docker.state() as data:
        slot = data["containers"][args.name]["slot"]
    ports, relays = publish(slot, [published(value) for value in args.publish])
    with docker.state() as data:
        data["containers"][args.name].update(labels=dict(label.split("=", 1) for label in args.label), ports=ports,
                                             relays=relays)
    return 0


def details(name: str, container: dict) -> dict:
    """`docker inspect` of a container; its state comes from its slot."""
    found = optimization.request(container["slot"], {"kind": "inspect", "name": name})
    running = found["exists"] and found["running"]
    return {"Id": container["id"], "Name": f"/{name}", "Image": container.get("image", ""),
            "State": {"Running": running, "Status": "running" if running else "exited"},
            "Config": {"Labels": container.get("labels", {}), "Tty": False},
            "NetworkSettings": {"Ports": container.get("ports", {})}}


def inspect(args) -> int:
    found, status = [], 0
    for reference in args.names:
        with docker.state() as data:
            name = resolve(data, reference)
            container = data["containers"].get(name)
        if container is None:
            status = docker.fail(f"Error: No such object: {reference}")
            continue
        found.append(details(name, container))
    output(found, args.format)
    return status


def remove(args) -> int:
    names = []
    for reference in args.names:
        with docker.state() as data:
            name = resolve(data, reference)
            if name is not None:
                unpublish(data["containers"][name])
        names.append(name or reference)
    args.names = names
    return docker.remove(args)


def logs(args) -> int:
    with docker.state() as data:
        container = data["containers"].get(resolve(data, args.container))
    if container is None:
        return docker.fail(f"Error response from daemon: No such container: {args.container}")
    directory = settings.WORKER_DIR / f"slot-{container['slot']}" / container["id"]
    for stream, target in (("stdout", sys.stdout), ("stderr", sys.stderr)):
        path = directory / stream
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True) if path.is_file() else []
        target.write("".join(lines[-args.tail:] if args.tail > 0 else lines))
    return 0


def ps(args) -> int:
    labels = dict(item.removeprefix("label=").split("=", 1) for item in args.filter)
    with docker.state() as data:
        found = [container for container in data["containers"].values()
                 if all(container.get("labels", {}).get(key) == value for key, value in labels.items())]
    for container in found:
        print(container["id"][:12])
    return 0


def port(args) -> int:
    with docker.state() as data:
        container = data["containers"].get(resolve(data, args.container))
    if container is None:
        return docker.fail(f"Error response from daemon: No such container: {args.container}")
    for binding in container.get("ports", {}).get(args.port if "/" in args.port else f"{args.port}/tcp", []):
        print(f"{binding['HostIp']}:{binding['HostPort']}")
    return 0


def image_inspect(args) -> int:
    with docker.state() as data:
        images = IMAGES | data.get("images", {})
    missing = [name for name in args.names if name not in images]
    for name in missing:
        print(f"Error response from daemon: No such image: {name}", file=sys.stderr)
    output([images[name] for name in args.names if name in images], args.format)
    return 1 if missing else 0


def load(args) -> int:
    """`docker load` of one of the task's locked image archives (native.json: archives): its images as the archive's
    manifest and configs give them; their root filesystems are part of the task's images already."""
    if args.input not in NATIVE["archives"].values():
        return docker.fail(f"Error response from daemon: {args.input} is not an image archive of this task")
    loaded = {}
    with tarfile.open(args.input) as archive:
        for entry in json.load(archive.extractfile("manifest.json")):
            config = archive.extractfile(entry["Config"]).read()
            layers = json.loads(config)["rootfs"]["diff_ids"]
            for tag in entry["RepoTags"]:
                loaded[tag] = {"Id": f"sha256:{hashlib.sha256(config).hexdigest()}", "RepoTags": [tag],
                               "RepoDigests": [], "RootFS": {"Type": "layers", "Layers": layers}}
    with docker.state() as data:
        data.setdefault("images", {}).update(loaded)
    for tag in loaded:
        print(f"Loaded image: {tag}")
    return 0


def pull(args) -> int:
    """The task's images are part of it: a pull succeeds for them only."""
    if args.image not in IMAGES:
        return docker.fail(f"Error response from daemon: {args.image} is not an image of this task")
    print(args.image)
    return 0


def parser() -> argparse.ArgumentParser:
    commands = argparse.ArgumentParser(prog="docker")
    sub = commands.add_subparsers(dest="subcommand", required=True)
    network = sub.add_parser("network").add_subparsers(dest="action", required=True)
    create = network.add_parser("create")
    create.add_argument("--driver")
    create.add_argument("--label", action="append", default=[])
    create.add_argument("--subnet")
    create.add_argument("--internal", action="store_true")
    create.add_argument("name")
    create.set_defaults(handler=docker.network_create)
    for action, handler in (("inspect", docker.network_inspect), ("rm", docker.network_rm)):
        command = network.add_parser(action)
        command.add_argument("names", nargs="+")
        command.set_defaults(handler=handler)
    listing = network.add_parser("ls")
    listing.add_argument("-q", "--quiet", action="store_true")
    listing.set_defaults(handler=docker.network_ls)
    start = sub.add_parser("run")
    start.add_argument("-d", "--detach", action="store_true")
    start.add_argument("--rm", action="store_true")
    start.add_argument("--name")
    start.add_argument("--network", default=docker.BRIDGE)
    start.add_argument("--network-alias", action="append", default=[])
    start.add_argument("--label", action="append", default=[])
    start.add_argument("-p", "--publish", action="append", default=[])
    start.add_argument("-v", "--volume", action="append", default=[])
    start.add_argument("-e", "--env", action="append", default=[])
    start.add_argument("image")
    start.add_argument("command", nargs=argparse.REMAINDER)
    start.set_defaults(handler=run)
    delete = sub.add_parser("rm")
    delete.add_argument("-f", "--force", action="store_true")
    delete.add_argument("-v", "--volumes", action="store_true")
    delete.add_argument("names", nargs="+")
    delete.set_defaults(handler=remove)
    found = sub.add_parser("inspect")
    found.add_argument("-f", "--format")
    found.add_argument("names", nargs="+")
    found.set_defaults(handler=inspect)
    image = sub.add_parser("image").add_subparsers(dest="action", required=True).add_parser("inspect")
    image.add_argument("-f", "--format")
    image.add_argument("names", nargs="+")
    image.set_defaults(handler=image_inspect)
    fetch = sub.add_parser("pull")
    fetch.add_argument("-q", "--quiet", action="store_true")
    fetch.add_argument("image")
    fetch.set_defaults(handler=pull)
    restore = sub.add_parser("load")
    restore.add_argument("-i", "--input", required=True)
    restore.set_defaults(handler=load)
    log = sub.add_parser("logs")
    log.add_argument("--tail", type=int, default=0)
    log.add_argument("container")
    log.set_defaults(handler=logs)
    listing = sub.add_parser("ps")
    listing.add_argument("-a", "--all", action="store_true")
    listing.add_argument("-q", "--quiet", action="store_true")
    listing.add_argument("--filter", action="append", default=[])
    listing.set_defaults(handler=ps)
    ports = sub.add_parser("port")
    ports.add_argument("container")
    ports.add_argument("port")
    ports.set_defaults(handler=port)
    return commands


def main() -> int:
    args = parser().parse_args()
    return args.handler(args)


if __name__ == "__main__":
    sys.exit(main())
