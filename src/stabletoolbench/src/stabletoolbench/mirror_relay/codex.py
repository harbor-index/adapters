"""Prepare supplementary Codex tasks and relay bounded model calls from the controller."""

import argparse
import asyncio
import base64
import json
import re
import shlex
import shutil
from contextlib import closing
from copy import deepcopy
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

HERE = Path(__file__).parent
MODEL = "gpt-5.4-mini"
REQUEST_LIMIT = 12
OUTPUT_LIMIT = 2048
LOCAL_TOOLS = {"function", "custom", "local_shell", "namespace", "tool_search"}
ERROR = b'400\n{"error":{"message":"CLI request unavailable","type":"invalid_request_error"}}'


def prepare(source, output):
    # PyYAML comes with Harbor. The regular generator needs no extra packages.
    import yaml

    tasks = sorted(path.parent for path in source.glob("g1-instruction-*/task.toml"))
    if not tasks or output.resolve().is_relative_to(source.resolve()):
        raise ValueError("Specify generated tasks and a separate new output directory")
    output.mkdir(mode=0o700, parents=True)
    for task in tasks:
        target = output / task.name
        if any(p.is_symlink() for p in [task, *task.rglob("*")]):
            raise ValueError("Expected a clean, generated task without symlinks")
        shutil.copytree(task, target, ignore=shutil.ignore_patterns("__pycache__", "*.py[co]"))
        env = target / "environment"
        compose = env / "docker-compose.yaml"
        config = yaml.safe_load(compose.read_text())
        main = config["services"]["main"]
        network = config["networks"]["tools"]
        if main["networks"] != ["tools"] or network.get("internal") is not True:
            raise ValueError("Expected the isolated tool network")
        config["networks"]["cli"] = deepcopy(network)
        main["networks"].append("cli")
        main["depends_on"]["inference"] = {"condition": "service_started"}
        config["services"]["inference"] = {
            "networks": ["cli"], "build": {"context": "${CONTEXT_DIR}/inference"}
        }
        compose.write_text(yaml.safe_dump(config, sort_keys=False))
        docker = env / "Dockerfile"
        image = docker.read_text().splitlines()[0]
        if not image.startswith("FROM python:") or "@sha256:" not in image:
            raise ValueError("Expected the pinned Python image")
        shutil.copyfile(HERE / "codex_install.py", env / "codex_install.py")
        with docker.open("a") as out:
            out.write("\nCOPY codex_install.py /tmp/codex_install.py\n")
            out.write("RUN python /tmp/codex_install.py && codex --version\n")
        box = env / "inference"
        box.mkdir()
        (box / "Dockerfile").write_text(
            f'{image}\nCOPY mailbox.py /mailbox.py\nCMD ["python", "/mailbox.py", "serve"]\n'
        )
        shutil.copyfile(HERE / "codex_mailbox.py", box / "mailbox.py")


def check_inputs(value):
    if isinstance(value, list):
        for item in value:
            check_inputs(item)
    if not isinstance(value, dict):
        return
    if value.get("type") == "item_reference":
        raise ValueError("Stored input")
    for name, item in value.items():
        if name in {"file_id", "file_url", "container_id", "previous_response_id", "conversation"} and item:
            raise ValueError("External reference")
        if name == "image_url" and not str(item).startswith("data:image/"):
            raise ValueError("External image")
        if name == "tools" and any(tool.get("type") not in LOCAL_TOOLS for tool in item):
            raise ValueError("Hosted tool")
        check_inputs(item)


def forward(raw, endpoint, key, index, log):
    """The controller sets the URL, authorization and limits for each trial."""
    info = {"index": index, "requested": MODEL}
    try:
        if not 1 <= index <= REQUEST_LIMIT or len(raw) > 8 << 20:
            raise ValueError("Budget exhausted")
        data = json.loads(raw)
        if data.get("model") != MODEL or data.get("stream") is not True or data.get("prompt"):
            raise ValueError("Expected a streaming request for the configured model")
        choice = data.get("tool_choice")
        if isinstance(choice, dict) and choice.get("type") not in LOCAL_TOOLS | {"allowed_tools"}:
            raise ValueError("Hosted tool choice")
        check_inputs(data)
        data["max_output_tokens"] = min(OUTPUT_LIMIT, int(data.get("max_output_tokens", OUTPUT_LIMIT)))
        data["store"] = False
        body = json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
        if len(body) > 8 << 20:
            raise ValueError("Oversized request")
        with closing(HTTPSConnection(endpoint.netloc, timeout=110)) as conn:
            conn.request("POST", endpoint.path.rstrip("/") + "/responses", body=body, headers={
                "Authorization": "Bearer " + key, "Content-Type": "application/json",
                "Accept": "text/event-stream", "Accept-Encoding": "identity",
            })
            reply = conn.getresponse()
            info["status"] = reply.status
            stream = reply.read((4 << 20) + 1)
        if reply.status != 200 or len(stream) > 4 << 20 or key.encode() in stream or b"data:" not in stream:
            return ERROR
        for line in stream.splitlines():
            if line.startswith(b"data:") and line[5:].strip() != b"[DONE]":
                event = json.loads(line[5:])
                if event.get("type") in {"response.completed", "response.failed", "response.incomplete"}:
                    response = event["response"]
                    usage = response.get("usage") or {}
                    info.update(event=event["type"], returned=response.get("model"),
                                usage={k: v for k, v in usage.items() if type(v) is int})
        return b"200\n" + stream
    except (AttributeError, KeyError, TypeError, ValueError, OSError, HTTPException, RecursionError, OverflowError):
        return ERROR
    finally:
        with log.open("a") as out:
            out.write(json.dumps(info) + "\n")


async def run_mailbox(environment, endpoint, key):
    log = environment.trial_paths.trial_dir / "cli-usage.jsonl"

    async def run(*args):
        result = await environment.service_exec(
            shlex.join(["python", "/mailbox.py", *args]), service="inference", timeout_sec=25
        )
        if result.return_code != 0:
            raise RuntimeError("Inference mailbox unavailable")
        return (result.stdout or "").strip()

    index = 0
    while True:
        token = await run("take")
        if not token:
            continue
        if not re.fullmatch("[a-f0-9]{32}", token):
            raise ValueError("Invalid request ID")
        index += 1
        with TemporaryDirectory() as tmp:
            request = Path(tmp) / "request"
            await environment.service_download_file(
                f"/tmp/cli/{token}.claimed", request, service="inference"
            )
            reply = await asyncio.to_thread(forward, request.read_bytes(), endpoint, key, index, log)
        chunk = 42000
        for pos in range(0, len(reply), chunk):
            data = base64.b64encode(reply[pos:pos+chunk]).decode()
            result = await run("append", token, data, "last" if pos + chunk >= len(reply) else "more")
            if result == "expired":
                break


def provider(base_url):
    endpoint = urlsplit(base_url)
    if (endpoint.scheme != "https" or not endpoint.hostname or endpoint.username is not None
            or endpoint.query or endpoint.fragment):
        raise ValueError("STB_CLI_BASE_URL must be a trusted HTTPS base URL")
    return endpoint


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    prepare(args.source, args.output)
