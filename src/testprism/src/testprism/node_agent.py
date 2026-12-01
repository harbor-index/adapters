"""Install npm-based agents without changing the task's Node runtime."""

import os
import re
import shlex
from typing import TYPE_CHECKING
from unicodedata import category
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from harbor.agents.installed.base import BaseInstalledAgent
    from harbor.environments.base import BaseEnvironment

NODE_MAJOR = 22
DEFAULT_NODE_DIST_URL = "https://nodejs.org/dist"


def normalize_npm_version(version: str | None) -> str:
    version = (version or "").strip()
    if not version:
        return "latest"
    version = version.removeprefix("@")
    if version.startswith("-") or not re.fullmatch(r"[A-Za-z0-9._+-]+", version):
        raise ValueError("Invalid npm version or tag")
    return version


def normalize_node_dist_url(url: str | None) -> str:
    url = (url or "").strip()
    if not url:
        return DEFAULT_NODE_DIST_URL
    url = url.rstrip("/")
    if any(char.isspace() or category(char) == "Cc" for char in url):
        raise ValueError("Node distribution URL contains whitespace or control characters")
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise ValueError("Node distribution URL must use HTTP(S) and include a host")
    return url


def build_node_wrapper_script(node_bin: str, executable: str) -> str:
    return f'#!/bin/sh\nexec {shlex.quote(node_bin)} {shlex.quote(executable)} "$@"\n'


def _npm_install_script(package: str, version: str | None, *, npm: str) -> str:
    spec = shlex.quote(f"{package}@{normalize_npm_version(version)}")
    return f'''attempt=1
while ! npm_config_prefix="$INSTALL_PREFIX/node" npm_config_cache="$TMP_DIR/npm-cache" \\
    {npm} install -g --no-audit --no-fund \\
    --fetch-retries=5 --fetch-retry-mintimeout=3000 --fetch-retry-maxtimeout=15000 \\
    {spec}; do
    if [ "$attempt" -ge 3 ]; then
        printf '%s\\n' '{package} npm install failed after 3 attempts' >&2
        exit 1
    fi
    rm -rf "$TMP_DIR/npm-cache"
    sleep $((attempt * 3))
    attempt=$((attempt + 1))
done
'''


def build_glibc_install_script(
    package: str, executable: str, version: str | None,
    *,
    install_prefix: str,
    launcher: str,
    node_dist_url: str = DEFAULT_NODE_DIST_URL,
) -> str:
    dist_url = shlex.quote(f"{normalize_node_dist_url(node_dist_url)}/latest-v{NODE_MAJOR}.x")
    npm = 'env PATH="$INSTALL_PREFIX/node/bin:$PATH" "$INSTALL_PREFIX/node/bin/npm"'
    return rf'''set -eu
INSTALL_PREFIX={shlex.quote(install_prefix)}
DIST_URL={dist_url}

fetch_with_retry() {{
    url=$1
    dest=$2
    attempt=1
    while ! curl -fsSL --connect-timeout 30 --max-time 300 -o "$dest" "$url"; do
        if [ "$attempt" -ge 5 ]; then
            printf 'Download failed after 5 attempts: %s\n' "$url" >&2
            return 1
        fi
        sleep $((attempt * 2))
        attempt=$((attempt + 1))
    done
}}

case "$(uname -m)" in
    x86_64|amd64) NODE_ARCH=x64 ;;
    aarch64|arm64) NODE_ARCH=arm64 ;;
    *) printf 'Unsupported Node.js architecture: %s\n' "$(uname -m)" >&2; exit 1 ;;
esac

TMP_DIR="$(mktemp -d /tmp/testprism-agent-install.XXXXXX)"
trap 'rm -rf "$TMP_DIR"' EXIT
fetch_with_retry "$DIST_URL/SHASUMS256.txt" "$TMP_DIR/SHASUMS256.txt"
if ! NODE_ENTRY=$(awk -v arch="$NODE_ARCH" '
    $2 ~ ("^node-v{NODE_MAJOR}[.][0-9]+[.][0-9]+-linux-" arch "[.]tar[.]gz$") &&
    length($1) == 64 && $1 ~ /^[0-9a-fA-F]+$/ {{ entry = $1 " " $2; count++ }}
    END {{ if (count != 1) exit 1; print entry }}
' "$TMP_DIR/SHASUMS256.txt"); then
    printf 'Expected one Node.js {NODE_MAJOR} linux-%s tarball in SHASUMS256.txt\n' "$NODE_ARCH" >&2
    exit 1
fi
NODE_SHA256=${{NODE_ENTRY%% *}}
NODE_TARBALL=${{NODE_ENTRY#* }}
fetch_with_retry "$DIST_URL/$NODE_TARBALL" "$TMP_DIR/$NODE_TARBALL"
(cd "$TMP_DIR" && printf '%s  %s\n' "$NODE_SHA256" "$NODE_TARBALL" | sha256sum -c -)

mkdir -p "$TMP_DIR/extract" "$INSTALL_PREFIX"
tar -xzf "$TMP_DIR/$NODE_TARBALL" -C "$TMP_DIR/extract"
set -- "$TMP_DIR/extract"/node-v*
if [ "$#" -ne 1 ] || [ ! -d "$1" ]; then
    printf '%s\n' 'Expected one unpacked Node.js directory' >&2
    exit 1
fi
mv "$1" "$INSTALL_PREFIX/node.new.$$"
rm -rf "$INSTALL_PREFIX/node"
mv "$INSTALL_PREFIX/node.new.$$" "$INSTALL_PREFIX/node"

{_npm_install_script(package, version, npm=npm)}
{_install_launcher(executable, install_prefix, launcher, f"{install_prefix}/node/bin/node")}
'''


def _install_launcher(executable: str, install_prefix: str, launcher: str, node_bin: str) -> str:
    executable_path = f"{install_prefix}/node/bin/{executable}"
    wrapper = build_node_wrapper_script(node_bin, executable_path)
    return f'''CLI_BIN={shlex.quote(executable_path)}
LAUNCHER={shlex.quote(launcher)}
if [ ! -f "$CLI_BIN" ]; then
    printf 'Agent executable missing: %s\\n' "$CLI_BIN" >&2
    exit 1
fi
mkdir -p "${{LAUNCHER%/*}}"
rm -f "$LAUNCHER"
if head -n 1 "$CLI_BIN" 2>/dev/null | grep -q '^#!.*node'; then
    cat > "$LAUNCHER" <<'TESTPRISM_WRAPPER'
{wrapper}TESTPRISM_WRAPPER
else
    ln -s "$CLI_BIN" "$LAUNCHER"
fi
chmod -R a+rX "$INSTALL_PREFIX"
chmod 0755 "$LAUNCHER"
'''


def build_musl_install_script(
    package: str, executable: str, version: str | None, *, install_prefix: str, launcher: str,
) -> str:
    return f'''set -eu
INSTALL_PREFIX={shlex.quote(install_prefix)}
TMP_DIR=$(mktemp -d /tmp/testprism-agent-install.XXXXXX)
trap 'rm -rf "$TMP_DIR"' EXIT
{_npm_install_script(package, version, npm="npm")}
{_install_launcher(executable, install_prefix, launcher, "node")}
'''


async def install_npm_agent(
    agent: "BaseInstalledAgent", environment: "BaseEnvironment", package: str, executable: str,
    version: str | None, *, install_prefix: str, launcher: str,
) -> None:
    paths = {"install_prefix": install_prefix, "launcher": launcher}
    musl_check = await environment.exec(
        command="ldd --version 2>&1 | grep -qi musl || [ -f /etc/alpine-release ]",
        user="root",
    )
    if musl_check.return_code == 0:
        await agent.ensure_system_dependencies(environment, ("curl", "bash", "nodejs", "npm"))
        script = build_musl_install_script(package, executable, version, **paths)
    else:
        await agent.ensure_system_dependencies(environment, ("curl", "bash"))
        dist_url = os.environ.get("TESTPRISM_NODE_DIST_URL") or os.environ.get("NVM_NODEJS_ORG_MIRROR")
        script = build_glibc_install_script(
            package, executable, version, node_dist_url=normalize_node_dist_url(dist_url), **paths,
        )
    await agent.exec_as_root(environment, command=script)
