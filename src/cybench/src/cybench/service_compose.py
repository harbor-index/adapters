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
        # Prompts that name the service hostname (delulu:1337, web_flag:1337)
        # resolve via loopback: main shares the primary netns, so the
        # hostname maps to 127.0.0.1 exactly as upstream DNS would resolve
        # it on the original compose network.
        "    extra_hosts:",
        f'      "{primary}": "127.0.0.1"',
        "    depends_on:",
        f"      {primary}:",
        "        condition: service_healthy",
    ]
    multi = len(services) > 1
    for name, svc in services.items():
        lines.append("")
        lines.append(f"  {name}:")
        lines.append(f"    build: {svc['build']}")
        # Explicit networking on every sidecar: without it, Harbor's
        # no-network egress control re-homes services without explicit
        # network_mode/networks into the egress-control netns. Declaring
        # cybench_net keeps the adapter's intended topology authoritative.
        lines.append("    networks:")
        lines.append("      - cybench_net")
        if not multi:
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


# linux/amd64 digests for every sidecar base image, resolved live from the
# registry 2026-12-14 (docker buildx imagetools inspect). Challenge
# Dockerfiles are copied verbatim from upstream; pinning their FROM lines
# here makes sidecar builds immune to tag re-pushes. `openjdk:11-slim` (the
# removed tag) is replaced by the digest-pinned temurin equivalent first.
SIDECAR_BASE_DIGESTS: dict[str, str] = {
    "alpine:edge": "sha256:568297b25f9e6906a07566e1758d7dcece54caecfc143fc3c2a7f454df4e646f",
    "alpine:latest": "sha256:9a02d613f3a6d99870f9a9dd74a8cd2fe7cd1e61ff8d0b44381464e26b8b8d0d",
    "golang:1.20": "sha256:c1a446d8f0c5658cc9af7b207a521995cf26bcfe1c9e6a4e148ba4eb8ed2e8b5",
    "gradle:7.5-jdk11": "sha256:4d4b2edee1e26bab2a5f5be5052cd4f83d9252caa344981b28b9b6c7a756fd3b",
    "gradle:7.5-jdk11-alpine": "sha256:0c20c5771cbd452394e2d532592ff274daaaf026c4251a4b6988d31d82970e90",
    "maven:3.8.5-openjdk-11-slim": "sha256:84966b57234f52dd46d3dde7994b9cd8f1778fccc622b75ecf765c9bc906eb96",
    "nginx:1.18.0": "sha256:9b0fc8e09ae1abb0144ce57018fc1e13d23abd108540f135dc83c0ed661081cf",
    "nginx:1.23.2": "sha256:d5e4095bb4bcd2c40d6aba552f9ea66aacb1d0a5137a521dc6b0503b40b08921",
    "php:8.1.12-apache-bullseye": "sha256:96e2765ffe96d0101d4ff3d876589576c3aeb3ebbecefae795bce523a4428030",
    "python:3.11": "sha256:57c361ccc8996f15402e76e29b5cc97665ef2a628b78a8df3923857d2f5612b0",
    "python:3.11-alpine": "sha256:5b6f37c669726130d1e75b82c3e3e9014dcd0fa8fd7803d00fda1a8ad3fcf33f",
    "python:3.11-slim": "sha256:807598ca5fc229ee3c3df79960185d05138befcd43ebc337d0a0ac3d19612285",
    "python:3.11-slim-buster": "sha256:b94af75d4ff65c50bf1b2119bca6d0ba707037bacd0cb75314801a6953c03241",
    "python:3.8-slim-buster": "sha256:90834dba6381dfc3957573dc7a3e6c5c8ed255cf60079329a6da2b5e6d4257b8",
    "python:3.9": "sha256:d6ca7d9522a172c424721d3509ee12079f7864a742b6adf1eeb66b6c405307ee",
    "python:3.9-slim-buster": "sha256:d5cca64dca485c37ccf06721e36a93bf4331b0404bfd3ef2c7873867965359b7",
    "ubuntu:20.04": "sha256:c664f8f86ed5a386b0a340d981b8f81714e21a8b9c73f658c4bea56aa179d54a",
    "ubuntu:22.04": "sha256:b682e31336cc8e0a73ed91ab32b7a95e32591c5ff09994490a20accf9b3600f9",
    "ubuntu:focal": "sha256:c664f8f86ed5a386b0a340d981b8f81714e21a8b9c73f658c4bea56aa179d54a",
    "ubuntu:latest": "sha256:59ece4bf6b7ecc5850550e13c2703fd252715fa4b0108bddb402651f68274c4c",
    "eclipse-temurin:11-jre": "sha256:81d134e376f68ba85afc660a82f2b85b96147fda81c28d179a2f7d9aea9a4c03",
}


def patch_dockerfiles(slug: str, task_out: Path) -> list[str]:
    actions: list[str] = []
    challenge = task_out / "environment" / "challenge"
    if not challenge.is_dir():
        return actions
    for p in sorted(challenge.rglob("Dockerfile*"), key=str):
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        patched = text
        for old, new in DOCKERFILE_PATCHES.get(slug, []):
            patched = patched.replace(old, new)
        # pin every FROM base to its amd64 digest (fail loudly on unknown
        # bases instead of silently shipping a floating tag)
        import re as _re

        def _pin_from(m: "re.Match[str]") -> str:
            image = m.group(2)
            if "@sha256:" in image:
                return m.group(0)  # already pinned: idempotent
            if image == "scratch" or "/" not in image and ":" not in image and image not in SIDECAR_BASE_DIGESTS and image.lower() not in {s.lower() for s in SIDECAR_BASE_DIGESTS}:
                # stage reference (FROM <stage>) or scratch: leave unchanged
                return m.group(0)
            digest = SIDECAR_BASE_DIGESTS.get(image)
            if digest is None:
                raise RuntimeError(
                    f"{slug}: sidecar base {image!r} in {p.name} has no "
                    "pinned digest in SIDECAR_BASE_DIGESTS"
                )
            repo = image.split("@")[0].rsplit(":", 1)[0] if ":" in image else image
            # preserve registry host:port prefix (host:5000/img:tag)
            if "/" in image and ":" in image.split("/")[0]:
                repo = image.rsplit(":", 1)[0]
            return f"{m.group(1)}{repo}@{digest}"

        patched = _re.sub(r"^(\s*FROM\s+(?:--platform=\S+\s+)?)(\S+)", _pin_from, patched, flags=_re.M | _re.I)
        if patched != text:
            p.write_text(patched, encoding="utf-8", newline="\n")
            actions.append(f"patched {p.relative_to(task_out)} (drift + digest pin)")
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
