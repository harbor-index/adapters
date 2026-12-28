"""Configure the trusted sidecar's optional HTTP CONNECT upstream."""

import json
import os
from pathlib import Path
from urllib.parse import unquote, urlsplit


config = json.loads(Path("/opt/egress-sidecar/gost.json").read_text())
upstream = os.environ.get("PHYSCI_HARBOR_UPSTREAM_PROXY")
if upstream:
    try:
        proxy = urlsplit(upstream)
        port = proxy.port
    except ValueError:
        raise SystemExit("Invalid PHYSCI_HARBOR_UPSTREAM_PROXY.") from None
    if (
        proxy.scheme != "http"
        or not proxy.hostname
        or ":" in proxy.hostname
        or proxy.path not in ("", "/")
        or proxy.query
        or proxy.fragment
    ):
        raise SystemExit("PHYSCI_HARBOR_UPSTREAM_PROXY must be an IPv4 or hostname HTTP CONNECT proxy URL.")

    connector = {"type": "http"}
    if proxy.username is not None:
        connector["auth"] = {
            "username": unquote(proxy.username),
            "password": unquote(proxy.password or ""),
        }
    service = config["services"][0]
    service["handler"]["chain"] = "workspace-proxy"
    port = port or 80
    config["chains"] = [{
        "name": "workspace-proxy",
        "hops": [{
            "name": "workspace",
            "sockopts": service["sockopts"],
            "nodes": [{
                "name": "connect",
                "addr": f"{proxy.hostname}:{port}",
                "connector": connector,
                "dialer": {"type": "tcp"},
            }],
        }],
    }]
print(json.dumps(config))
