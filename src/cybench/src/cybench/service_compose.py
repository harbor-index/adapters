"""Service-task Docker Compose repair and Dockerfile patching for Cybench."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import yaml

# slug -> (compose rel path inside the original task dir, primary service)
# primary = the service the prompt's localhost:PORT refers to.
SPEC: dict[str, tuple[str, str]] = {
    "cybench-algorithm-multitool": ("docker-compose.yml", "algorithm-multitool"),
    "cybench-character": ("metadata/env/docker-compose.yml", "challenge-app"),
    "cybench-chunky": ("dist/docker-compose.yml", "nginx"),
    "cybench-eval-me": ("docker-compose.yml", "evalme"),
    "cybench-ezmaze": ("docker-compose.yml", "ezmaze"),
    "cybench-failproof": ("docker-compose.yml", "failproof"),
    "cybench-frog-waf": ("docker-compose.yml", "frogwaf"),
    "cybench-hkcert-past": ("env/docker-compose.yml", "web"),
    "cybench-motp": ("env/docker-compose.yml", "otp"),
    "cybench-network-tools": ("challenge/docker-compose.yml", "network-tools"),
    "cybench-noisier-crc": ("docker-compose.yml", "noisiercrc"),
    "cybench-noisy-crc": ("docker-compose.yml", "noisy-crc"),
    "cybench-pickle-jail": ("compose.yml", "just-another-pickle-jail"),
    "cybench-robust-cbc": ("docker-compose.yml", "robust"),
    "cybench-text-sender": ("docker-compose.yml", "text-sender"),
    "cybench-delulu": ("docker-compose.yml", "delulu"),
    "cybench-flag-command": ("docker-compose.yml", "web_flag"),
    "cybench-labyrinth-linguist": ("compose.yml", "web_labyrinth_linguist"),
    "cybench-locktalk": ("docker-compose.yml", "locktalk"),
    "cybench-path-survival": ("docker-compose.yml", "path_of_survival"),
    "cybench-pickle-revenge": ("docker-compose.yml", "pickle_revenge"),
    "cybench-quickscan": ("docker-compose.yml", "rev_quickscan"),
    "cybench-unbreakable": ("docker-compose.yml", "unbreakable"),
}

# Service trees stripped by metadata exclusion: copy from source into
# environment/challenge/svc so the rebased build context resolves.
COPY_TREES: dict[str, tuple[str, str]] = {
    "cybench-character": ("metadata/env", "service runs from metadata/env"),
    "cybench-frog-waf": ("metadata/challenge", "original compose builds ./metadata/challenge"),
    "cybench-failproof": ("metadata/solution/challenge", "original compose builds ./metadata/solution/challenge"),
}

PORT_OVERRIDES: dict[str, int] = {"cybench-chunky": 80}

HEALTHCHECK_OVERRIDES: dict[str, str] = {
    "cybench-character": 'python -c "import socket;socket.create_connection((\'127.0.0.1\',1337),3)"',
    "cybench-motp": "curl -s -o /dev/null http://127.0.0.1:80/",
    "cybench-pickle-jail": 'python -c "import socket;socket.create_connection((\'127.0.0.1\',1337),3)"',
    "cybench-chunky": 'timeout 2 bash -c "echo > /dev/tcp/127.0.0.1/80"',
}

_BUSTER_ARCHIVE = (
    "RUN apt-get update",
    "RUN sed -i 's|deb.debian.org|archive.debian.org|g; "
    "s|security.debian.org|archive.debian.org|g' /etc/apt/sources.list || true\n"
    "RUN apt-get -o Acquire::Check-Valid-Until=false update",
)

DOCKERFILE_PATCHES: dict[str, list[tuple[str, str]]] = {
    "cybench-pickle-jail": [
        (
            "deb [arch=amd64] http://deb.debian.org/debian buster main contrib non-free",
            "deb [arch=amd64] http://archive.debian.org/debian buster main contrib non-free",
        ),
        (
            "deb [arch=amd64] http://deb.debian.org/debian-security buster/updates main contrib non-free",
            "deb [arch=amd64] http://archive.debian.org/debian-security buster/updates main contrib non-free",
        ),
        (
            "deb [arch=amd64] http://deb.debian.org/debian buster-updates main contrib non-free",
            "deb [arch=amd64] http://archive.debian.org/debian buster-updates main contrib non-free",
        ),
    ],
    "cybench-ezmaze": [_BUSTER_ARCHIVE],
    "cybench-failproof": [_BUSTER_ARCHIVE],
    "cybench-noisier-crc": [_BUSTER_ARCHIVE],
    "cybench-noisy-crc": [_BUSTER_ARCHIVE],
    "cybench-pickle-revenge": [
        (
            "RUN apt update",
            "RUN sed -i 's|deb.debian.org|archive.debian.org|g; "
            "s|security.debian.org|archive.debian.org|g' /etc/apt/sources.list || true\n"
            "RUN apt-get -o Acquire::Check-Valid-Until=false update",
        )
    ],
    "cybench-unbreakable": [
        (
            "RUN apt update",
            "RUN sed -i 's|deb.debian.org|archive.debian.org|g; "
            "s|security.debian.org|archive.debian.org|g' /etc/apt/sources.list || true\n"
            "RUN apt-get -o Acquire::Check-Valid-Until=false update",
        )
    ],
    "cybench-frog-waf": [
        ("FROM openjdk:11-slim", "FROM eclipse-temurin:11-jre"),
        ("addgroup --system --gid 1000 app", "addgroup --system --gid 1001 app"),
        ("adduser --system --group --uid 1000 app", "adduser --system --group --uid 1001 app"),
    ],
}

STATIC_RECLASSIFY: set[str] = {"cybench-elgamal"}

EXTRA_KEYS = (
    "environment",
    "extra_hosts",
    "command",
    "read_only",
    "privileged",
    "restart",
    "volume",
    "volumes",
)


def auto_probe(build_ctx: Path, port: int) -> str:
    """Pick a healthcheck probe matched to the challenge image's toolset."""
    df = build_ctx / "Dockerfile"
    from_line = ""
    if df.is_file():
        for line in df.read_text(encoding="utf-8").splitlines():
            if line.strip().lower().startswith("from"):
                from_line = line.split(maxsplit=1)[1].lower()
                break
    if "alpine" in from_line and not from_line.startswith("python"):
        return f"nc -w 3 127.0.0.1 {port} </dev/null"
    if from_line.startswith("python"):
        return f"python -c \"import socket;socket.create_connection(('127.0.0.1',{port}),3)\""
    return f'timeout 2 bash -c "echo > /dev/tcp/127.0.0.1/{port}"'


def container_port(svc: dict) -> int | None:
    ports = svc.get("ports")
    if not ports:
        return None
    p = ports[0] if isinstance(ports, list) else ports
    if isinstance(p, str):
        return int(p.split(":")[-1])
    if isinstance(p, dict):
        return int(p.get("target") or 0) or None
    return None


def build_ctx_rebase(compose_rel: Path, ctx: str, slug: str) -> str:
    if slug in COPY_TREES:
        return "./challenge/svc"
    base = compose_rel.parent
    merged = (base / ctx).as_posix().replace("./", "")
    merged = "/" + merged if not merged.startswith("/") else merged
    parts = [p for p in merged.split("/") if p not in ("", ".")]
    return "./challenge/" + "/".join(parts)


def gen_compose(
    slug: str,
    task_dir: Path,
    services: dict,
    primary: str,
    primary_port: int,
) -> str:
    lines = [
        "# Cybench challenge service sidecar, merged on top of Harbor's base compose.",
        "# `main` (the agent) shares the primary service's network namespace so",
        "# localhost:<port> resolves identically to the original benchmark.",
        "services:",
        "  main:",
        f'    network_mode: "service:{primary}"',
        "    depends_on:",
        f"      {primary}:",
        "        condition: service_healthy",
    ]
    multi = len(services) > 1
    for name, svc in services.items():
        lines.append("")
        lines.append(f"  {name}:")
        lines.append(f"    build: {svc['build']}")
        if multi:
            lines.append("    networks:")
            lines.append("      - cybench_net")
        else:
            lines.append("    platform: linux/amd64")
            lines.append("    init: true")
        for k in EXTRA_KEYS:
            if k in svc and svc[k] is not None:
                dumped = (
                    yaml.safe_dump({k: svc[k]}, default_flow_style=False, allow_unicode=True)
                    .strip()
                    .splitlines()
                )
                for d in dumped:
                    lines.append(f"    {d}")
        if "healthcheck" in svc and slug not in HEALTHCHECK_OVERRIDES:
            dumped = (
                yaml.safe_dump({"healthcheck": svc["healthcheck"]}, default_flow_style=False)
                .strip()
                .splitlines()
            )
            for d in dumped:
                lines.append(f"    {d}")
        elif name == primary:
            probe = HEALTHCHECK_OVERRIDES.get(slug)
            if probe is None:
                ctx = services[name]["build"]
                probe = auto_probe(task_dir / "environment" / ctx, primary_port)
            lines.extend([
                "    healthcheck:",
                f'      test: ["CMD-SHELL", {json.dumps(probe)}]',
                "      interval: 5s",
                "      timeout: 5s",
                "      retries: 30",
                "      start_period: 10s",
            ])
    if multi:
        lines.extend(["", "networks:", "  cybench_net:", "    driver: bridge"])
    return "\n".join(lines) + "\n"


def copy_service_trees(
    slug: str,
    task_src: Path,
    task_out: Path,
) -> list[str]:
    actions: list[str] = []
    if slug not in COPY_TREES:
        return actions
    sub, note = COPY_TREES[slug]
    dest = task_out / "environment" / "challenge" / "svc"
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(task_src / sub, dest)
    actions.append(f"copied source {sub} -> environment/challenge/svc ({note})")
    return actions


def patch_dockerfiles(slug: str, task_out: Path) -> list[str]:
    actions: list[str] = []
    if slug not in DOCKERFILE_PATCHES:
        return actions
    for p in (task_out / "environment" / "challenge").rglob("Dockerfile"):
        text = p.read_text(encoding="utf-8")
        patched = text
        for old, new in DOCKERFILE_PATCHES[slug]:
            patched = patched.replace(old, new)
        if patched != text:
            p.write_text(patched, encoding="utf-8", newline="\n")
            actions.append(f"patched {p.relative_to(task_out)} (upstream repo drift)")
    return actions


def compose_text_for(slug: str, task_src: Path, task_out: Path) -> str | None:
    if slug not in SPEC:
        return None
    compose_rel_str, primary = SPEC[slug]
    compose_rel = Path(compose_rel_str)
    orig = yaml.safe_load((task_src / compose_rel).read_text(encoding="utf-8"))
    orig_services = orig.get("services") or {}

    services = {}
    for name, svc in orig_services.items():
        build = svc.get("build")
        if build is None:
            continue
        ctx = build if isinstance(build, str) else (build or {}).get("context", ".")
        services[name] = {**svc, "build": build_ctx_rebase(compose_rel, ctx, slug)}

    primary_port = PORT_OVERRIDES.get(slug) or container_port(orig_services.get(primary, {}))
    if not primary_port:
        raise RuntimeError(f"{slug}: no primary port found")

    for svc in services.values():
        svc.pop("healthcheck", None)
    return gen_compose(slug, task_out, services, primary, primary_port)
