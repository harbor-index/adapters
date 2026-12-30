"""Generate the task state, then serve the simulated apps over HTTP.

State is generated when the container starts because some LOCA-bench tasks are relative
to the current date ("in stock for more than 90 days").
"""

import asyncio
import contextlib
import importlib
import json
import os
import shutil
import sys
from pathlib import Path

import uvicorn
from fastmcp import Client
from fastmcp.client.transports import StdioTransport
from fastmcp.server import create_proxy
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Mount, Route

REPO = Path(os.environ.get("LOCA_REPO", "/opt/loca-bench"))
TASK_DIR = Path(os.environ.get("LOCA_TASK_DIR", "/loca/task"))
CONFIG = Path(__file__).with_name("task_config.json")
SERVICE_USER = "loca"
DATA_DIR_ENV = {
    "calendar": "CALENDAR_DATA_DIR",
    "canvas": "CANVAS_DATA_DIR",
    "email": "EMAIL_DATA_DIR",
    "google_cloud": "GOOGLE_CLOUD_DATA_DIR",
    "google_sheet": "GOOGLE_SHEET_DATA_DIR",
    "snowflake": "SNOWFLAKE_DATA_DIR",
    "woocommerce": "WOOCOMMERCE_DATA_DIR",
}


def generate_state(config: dict) -> None:
    """Run the upstream generator in a scratch directory, then move the result."""
    # Some generators start a subprocess, so set PYTHONPATH as well.
    os.environ["PYTHONPATH"] = str(REPO)
    sys.path.insert(0, str(REPO))
    module, cls = config["env_class"].rsplit(".", 1)
    env_class = getattr(importlib.import_module(module), cls)
    # Upstream deletes and recreates its task directory, which is impossible for the
    # mounted workspace, so generate next to it. Only unused .env files record the path.
    scratch = TASK_DIR.parent / "scratch" / TASK_DIR.name
    shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir(parents=True)
    env_class(task_dir=str(scratch), **config["env_params"])

    # Upstream logs generation errors and carries on, so check explicitly.
    log = (scratch / "logs" / "env.log").read_text(encoding="utf-8")
    if " - ERROR - " in log or not (scratch / "agent_workspace").is_dir():
        raise RuntimeError(f"LOCA-bench failed to generate the task:\n{log[-4000:]}")

    TASK_DIR.mkdir(parents=True, exist_ok=True)
    for item in scratch.iterdir():
        target = TASK_DIR / item.name
        if item.name == "agent_workspace":
            shutil.copytree(item, target, dirs_exist_ok=True)
        else:
            shutil.rmtree(target, ignore_errors=True)
            shutil.move(item, target)
    shutil.rmtree(scratch.parent)


def restrict_permissions() -> None:
    """Apps may use their databases and the workspace, nothing else."""
    for item in TASK_DIR.iterdir():
        if item.name == "agent_workspace":
            for path in (item, *item.rglob("*")):
                path.chmod(0o777 if path.is_dir() else 0o666)
        elif item.name == "local_db":
            for path in (item, *item.rglob("*")):
                shutil.chown(path, SERVICE_USER, SERVICE_USER)
        else:
            item.chmod(0o700 if item.is_dir() else 0o600)


def app_transport(kind: str, params: dict) -> StdioTransport:
    args = [str(REPO / "mcp_convert/mcps" / kind / "server.py")]
    for flag in ("login_id", "email", "password"):
        if flag in params:
            args += [f"--{flag}", params[flag]]
    data_dir = params["data_dir"].replace("{task_workspace}", str(TASK_DIR))
    drop = ["--reuid", SERVICE_USER, "--regid", SERVICE_USER, "--clear-groups"]
    return StdioTransport(
        "setpriv",
        [*drop, "--no-new-privs", sys.executable, *args],
        env={
            "PATH": os.environ["PATH"],
            "HOME": "/tmp",
            "LOCA_QUIET": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            DATA_DIR_ENV[kind]: data_dir,
        },
        cwd=str(TASK_DIR / "agent_workspace"),
    )


async def serve(config: dict) -> None:
    async with contextlib.AsyncExitStack() as stack:
        routes = [Route("/health", lambda _: PlainTextResponse("ok"))]
        for name, cfg in config["services"].items():
            # One long-lived process per app, as upstream does: the apps keep their
            # database in memory and would lose updates if several ran at once.
            client = Client(app_transport(cfg["type"], cfg["params"]))
            await stack.enter_async_context(client)
            app = create_proxy(client, name=name).http_app(path="/mcp")
            await stack.enter_async_context(app.lifespan(app))
            routes.append(Mount(f"/{name}", app=app))
        server = uvicorn.Server(
            uvicorn.Config(
                Starlette(routes=routes), host="0.0.0.0", port=8000, log_level="warning"
            )
        )
        await server.serve()


if __name__ == "__main__":
    task_config = json.loads(CONFIG.read_text())
    generate_state(task_config)
    restrict_permissions()
    asyncio.run(serve(task_config))
