"""Check required setup commands without holding a desktop API request open."""

import logging
import re
import time
from uuid import uuid4

import requests

log = logging.getLogger(__name__)
COMMAND_SECONDS = 900
POLL_SECONDS = 3
CLONE_TASKS = {"023", "033"}
INSTALL_TASKS = {"002", "022", "033"}

# The desktop API normally kills a command after 120 seconds. Run the original
# argv in the guest under its own deadline. Repeating this request after a lost
# response only polls the same job. Publish the exit status atomically.
_POLL = r"""
from pathlib import Path
import subprocess
import sys
import tempfile

state = Path(tempfile.gettempdir()) / sys.argv[1]
try:
    state.mkdir(mode=0o700)
except FileExistsError:
    pass
else:
    subprocess.Popen(
        ["bash", "-c", '''
            state=$1
            shift
            timeout --kill-after=5s "$@"
            echo "$?" > "$state/exit.tmp" && mv "$state/exit.tmp" "$state/exit"
        ''', "checked-setup", str(state), *sys.argv[2:]],
        cwd=Path.home(), start_new_session=True, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
result = state / "exit"
print(result.read_text().strip() if result.exists() else "running")
"""


def checked_execute(controller, command, operation):
    job = "checked-setup-" + uuid4().hex
    payload = {"command": ["python3", "-c", _POLL, job, str(COMMAND_SECONDS), *command],
               "shell": False, "timeout": 20}
    start = time.monotonic()
    failures = 0
    log.info("Starting setup %s (limit %ds)", operation, COMMAND_SECONDS)
    # Allow a final observation after the guest enforces the command deadline.
    while time.monotonic() - start < COMMAND_SECONDS + 30:
        try:
            response = requests.post(controller.http_server + "/execute", json=payload, timeout=30)
            response.raise_for_status()
            result = response.json()
        except requests.RequestException as exc:
            failures += 1
            if failures == 5:
                raise RuntimeError(f"Lost contact with guest during setup {operation}") from exc
            time.sleep(1)
            continue
        failures = 0
        if result.get("returncode") != 0:
            raise RuntimeError(f"Could not start or check setup {operation} in guest")
        status = result["output"].strip()
        if status == "running":
            time.sleep(POLL_SECONDS)
            continue
        if status in ("124", "137"):
            raise TimeoutError(f"Setup {operation} exceeded {COMMAND_SECONDS}s")
        if status != "0":
            raise RuntimeError(f"Setup {operation} failed with exit code {int(status)}")
        log.info("Setup %s completed in %.1fs", operation, time.monotonic() - start)
        return
    raise TimeoutError(f"No completion status from guest for setup {operation}")


def _is_install(command):
    # Only standalone installs. Leave compound scripts and optional steps
    # (e.g. an install followed by '|| true') under the task's own control.
    if command[:2] == ["pip3", "install"]:
        return True
    return (len(command) == 3 and command[:2] == ["bash", "-c"]
            and re.fullmatch(r"pip install(?: [\w.-]+(?:==[\w.]+)?)+", command[2]) is not None)


class _SetupController:
    def __init__(self, controller, task_id):
        self._controller = controller
        self._task_id = task_id

    def __getattr__(self, name):
        return getattr(self._controller, name)

    def execute(self, command, *args, **kwargs):
        if isinstance(command, list) and not args and kwargs.keys() <= {"quiet"}:
            if self._task_id in CLONE_TASKS and command[:2] == ["git", "clone"]:
                return checked_execute(self._controller, command, "clone")
            if self._task_id in INSTALL_TASKS and _is_install(command):
                return checked_execute(self._controller, command, "dependency install")
        return self._controller.execute(command, *args, **kwargs)


class CheckedSetup:
    """Limit the override to the selected tasks' setup calls."""

    def _call_task_setup(self, task_config, use_proxy):
        task_id = getattr(task_config, "id", None)
        if task_id not in CLONE_TASKS | INSTALL_TASKS:
            return super()._call_task_setup(task_config, use_proxy)
        controller = self.setup_controller
        self.setup_controller = _SetupController(controller, task_id)
        try:
            return super()._call_task_setup(task_config, use_proxy)
        finally:
            self.setup_controller = controller
