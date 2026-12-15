import hashlib
import json
import os
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

HOME = Path(__file__).resolve().parent
SRC = HOME.parent / "src/axionlimitbench"
MODEL = "devin/deepseek-v4-1-flash-1017"
VERSION = "2.1.346"
URL = "http://127.0.0.1:18429"
UPSTREAM_COMMIT = "08e634dacf9e98632b6faa1c21338fb77294b83f"
DRIVER_SHA256 = "0cc61446a37d3ab2eed04b910e5a89a4dbbb54abeebbd2adabc432ddd34a2e4c"
IDS = (SRC / "parity_task_ids.txt").read_text().splitlines()
PINS = json.loads((SRC / "pdf_pins.json").read_bytes())


def gateway():
    url = os.environ["AXION_GATEWAY_URL"].rstrip("/")
    parsed = urlsplit(url)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("Use a local HTTP gateway")
    if parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path:
        raise ValueError("Expected a gateway origin without credentials or path")
    return url


def memory_for(key, run):
    if run == 1 and key != "2504-07279":
        return (4096, 4096)
    return 4096


def patched_driver(repo):
    revision = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    if revision != UPSTREAM_COMMIT:
        raise ValueError(f"Expected upstream {UPSTREAM_COMMIT}, got {revision}")
    source = (repo / "baselines/agent_claude_code/run_agent.py").read_text()
    anchor = '            env["ANTHROPIC_API_KEY"] = key'
    extra = f"""
            env["ANTHROPIC_BASE_URL"] = {URL!r}
            env["IS_SANDBOX"] = "1"
            for tier in ("HAIKU","SONNET","OPUS","FABLE"):
                env[f"ANTHROPIC_DEFAULT_{{tier}}_MODEL"] = {MODEL!r}"""
    driver = source.replace(anchor, anchor + extra)
    if hashlib.sha256(driver.encode()).hexdigest() != DRIVER_SHA256:
        raise ValueError("Patched driver does not match the evaluated file")
    card = (repo / "docs/TASK.md").read_bytes()
    if (
        hashlib.sha256(card).hexdigest()
        != "503a9033a0f9b64515fead0f9179cebeee02a6ccf2168878954aafa6e1a3ceeb"
    ):
        raise ValueError("Unexpected upstream task card")
    return driver


if __name__ == "__main__":
    patched_driver(Path(os.environ["UPSTREAM"]))
    print(f"Driver verified: {DRIVER_SHA256}")
