"""Controller sidecar.

Attaches upstream's DesktopEnv to the VM service, runs the task's own setup once,
then reports readiness and serves /evaluate on localhost only. The adapter supplies the
attach provider and checks required clones and dependency installations.
"""
import json
import logging
import os
import socket
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import requests

from checked_setup import CheckedSetup

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(name)s %(levelname)s %(message)s",
    handlers=[logging.StreamHandler(), logging.FileHandler("/result/controller.log")],
)
log = logging.getLogger("controller")


class _Tee:
    """Copy print() output into the log file: some scorers report their checks with print()."""

    def __init__(self, stream, path):
        self.stream, self.file = stream, open(path, "a", buffering=1)

    def write(self, text):
        self.file.write(text)
        return self.stream.write(text)

    def flush(self):
        self.file.flush()
        self.stream.flush()


sys.stdout = _Tee(sys.stdout, "/result/controller.log")
sys.stderr = _Tee(sys.stderr, "/result/controller.log")

VM_SERVICE = os.environ.get("VM_HOST", "vm")
TASK_FILE = os.environ["TASK_FILE"]
CLIENT_PASSWORD = os.environ.get("CLIENT_PASSWORD", "osworld-public-evaluation")
# Upstream's runners wait this long between task setup and the agent's start
# ("the standard OSWorld stabilization interval"; lib_run_single.py, --setup_wait).
SETUP_WAIT_SECONDS = float(os.environ.get("SETUP_WAIT_SECONDS", "60"))
# Upstream's task-scoped proxy (DesktopEnv enable_proxy). Off unless set to 1/true/yes/on.
ENABLE_PROXY = os.environ.get("OSWORLD_ENABLE_PROXY", "").strip().lower() in ("1", "true", "yes", "on")
log.info("proxy for tasks that ask for it: %s", "on" if ENABLE_PROXY else "off")

# Names only, never values: lets a failed judge call be told apart from settings that never arrived.
_SETTINGS = sorted(
    k for k, v in os.environ.items()
    if v and (k.startswith(("OSWORLD_EVAL_MODEL_", "OSWORLD_USER_SIM_"))
              or k in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "ANTHROPIC_API_KEY"))
)
log.info("judge and simulated-user settings present: %s", ", ".join(_SETTINGS) or "none")

import desktop_env.desktop_env as de  # noqa: E402
from desktop_env.providers.base import Provider  # noqa: E402
from desktop_env.providers.volume import expand_guest_volume, normalize_volume_size  # noqa: E402
from task_loader import load_task_from_file  # noqa: E402


def vm_address() -> str:
    # Use the IP, not the service name: Chrome's DevTools endpoint rejects
    # requests whose Host header is a hostname other than localhost.
    return socket.gethostbyname(VM_SERVICE)


class AttachProvider(Provider):
    """The VM is a Compose service that is already running."""

    def __init__(self):
        super().__init__(None)
        self.ip = None

    def prepare_volume(self, path_to_vm, volume_size, os_type):
        pass  # disk size is set on the VM service in docker-compose.yaml

    def finalize_volume(self, path_to_vm, volume_size, os_type, controller, setup_controller, client_password):
        if normalize_volume_size(volume_size) is None:
            return
        expand_guest_volume(os_type=os_type, controller=controller,
                            setup_controller=setup_controller, client_password=client_password)

    def start_emulator(self, path_to_vm, headless, os_type=None):
        deadline = time.time() + 900
        while time.time() < deadline:
            try:
                self.ip = vm_address()
                if requests.get(f"http://{self.ip}:5000/screenshot", timeout=(10, 10)).status_code == 200:
                    self._wait_package_manager_idle()
                    return
            except Exception:
                pass
            log.info("waiting for VM service %s", VM_SERVICE)
            time.sleep(5)
        raise TimeoutError("VM not ready")

    def _wait_package_manager_idle(self, limit=300):
        # Right after boot a background updater holds the apt locks; task setups that
        # install packages then fail without failing setup. Wait until the locks are free.
        probe = (
            "import fcntl\n"
            "for p in ('/var/lib/apt/lists/lock', '/var/lib/dpkg/lock-frontend', '/var/lib/dpkg/lock'):\n"
            "    fcntl.lockf(open(p, 'a'), fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
        )
        cmd = f"echo {CLIENT_PASSWORD} | sudo -S python3 -c \"{probe}\""
        deadline, free = time.time() + limit, 0
        while time.time() < deadline and free < 2:
            try:
                r = requests.post(f"http://{self.ip}:5000/execute",
                                  json={"command": cmd, "shell": True}, timeout=30).json()
                free = free + 1 if r.get("returncode") == 0 else 0
            except Exception:
                free = 0
            if free < 2:
                time.sleep(5)
        log.info("package manager idle: %s", free >= 2)

    def get_ip_address(self, path_to_vm):
        return f"{self.ip}:5000:9222:8006:8080"

    def save_state(self, path_to_vm, snapshot_name):
        raise NotImplementedError

    def revert_to_snapshot(self, path_to_vm, snapshot_name):
        # Upstream's reset() calls this only when a task's setup has failed and is
        # about to be retried, and upstream then retries on a VM reverted to a clean
        # state (desktop_env.py, reset). The VM here is another Compose service that
        # this controller cannot revert, so a retry would run setup again on a partly
        # set-up VM. Report a failed setup so Harbor can retry on a fresh VM.
        raise RuntimeError(
            "task setup failed and the VM cannot be reverted from the controller; "
            "failing the trial so that a retry starts from a fresh VM"
        )

    def stop_emulator(self, path_to_vm, *a, **k):
        pass


de.create_vm_manager_and_provider = lambda *a, **k: (None, AttachProvider())

state = {"ready": False, "error": None, "env": None}
SETUP_STATUS = Path("/taskinfo/setup-status")
lock = threading.Lock()
# Multi-phase tasks: the phases, the index of the phase the agent is working on, the sum
# of phase scores so far, one row per scored phase, and whether a gate stopped the task.
phased = {"phases": None, "index": 0, "total": 0.0, "rows": [], "stopped": False}


def _get(task, key, default=None):
    return task.get(key, default) if isinstance(task, dict) else getattr(task, key, default)


def evaluate_phase(env):
    """Score the current phase and prepare the next one, as upstream's runner loop does
    (lib_run_single.py, _run_multi_phase_task_example): phase scores are summed, a phase
    below its gate ends the task, and the next phase's setup runs once the gate has passed.
    Returns upstream's running total, which after the last executed phase is the task's score.
    An error in a phase's scorer or in the next phase's setup is an error of the task, as upstream.
    """
    phases, i = phased["phases"], phased["index"]
    if phased["stopped"] or i >= len(phases):
        raise RuntimeError("no phase left to score")
    phased["stopped"] = True  # until this phase is scored and the next one is set up
    phase = phases[i]
    name = phase.get("name", f"Phase {i + 1}")
    score = float(phase["evaluate"](env))
    phased["total"] += score
    phased["rows"].append({"phase_index": i + 1, "phase_name": name, "score": score})
    log.info("phase %d (%s) -> %.4f", i + 1, name, score)

    gate_min = phase.get("gate_min_score")
    gated = (gate_min is not None and score < float(gate_min)) or (phase.get("gate") and score <= 0.0)
    phased["index"] = i + 1
    if not gated and phased["index"] < len(phases):
        nxt = phases[phased["index"]]
        env._step_no = 0
        env.action_history.clear()
        env._traj_no += 1
        use_proxy = bool(getattr(env.task_config, "proxy", False) and env.enable_proxy)
        nxt["setup"](env.setup_controller, use_proxy=use_proxy)
        env.is_environment_used = True
        pause = nxt.get("pause_after_setup_seconds", 5)
        if pause:
            time.sleep(pause)
        env.instruction = nxt["instruction"]
        phased["stopped"] = False
        log.info("phase %d set up", phased["index"] + 1)
    total = round(max(0.0, min(1.0, phased["total"])), 4)
    return {"score": total, "phase_results": list(phased["rows"])}


class HarborDesktop(CheckedSetup, de.DesktopEnv):
    pass


def boot():
    try:
        task = load_task_from_file(TASK_FILE)
        # The instruction as loaded here is the authoritative one: some tasks generate
        # values in it at load time. Publish it to the agent's container.
        try:
            with open("/taskinfo/instruction.md", "w") as f:
                f.write(str(_get(task, "instruction")).rstrip() + "\n")
        except OSError as exc:
            log.warning("could not publish instruction: %s", exc)
        t0 = time.time()
        env = HarborDesktop(
            provider_name="docker", path_to_vm="attached", os_type="Ubuntu",
            action_space="pyautogui", headless=True, require_a11y_tree=False,
            client_password=CLIENT_PASSWORD, cache_dir="/tmp/osworld-cache",
            volume_size=_get(task, "volume_size"), enable_proxy=ENABLE_PROXY,
            # Upstream's benchmark runners switch VNC and screen recording off for
            # every task unless asked otherwise (run_multienv.py, run_multienv_claude_code.py
            # and the others pass both as True by default).
            force_disable_vnc=True, force_disable_recording=True,
        )
        log.info("attached to VM in %.1fs", time.time() - t0)
        t1 = time.time()
        env.reset(task_config=task)
        log.info("task setup done in %.1fs", time.time() - t1)
        if SETUP_WAIT_SECONDS:
            log.info("waiting %.0fs after setup, as upstream's runners do", SETUP_WAIT_SECONDS)
            time.sleep(SETUP_WAIT_SECONDS)
        get_phases = getattr(task, "get_phases", None)
        if callable(get_phases):
            # env.reset() has run the task's setup(), which is the first phase's setup.
            phased["phases"] = get_phases()
            env.instruction = phased["phases"][0]["instruction"]
            log.info("multi-phase task: %d phases", len(phased["phases"]))
        state["env"] = env
        state["ready"] = True
    except Exception:
        state["error"] = traceback.format_exc()
        log.error("boot failed:\n%s", state["error"])
    # Keep the controller available for diagnostics. Only the outcome belongs
    # on the agent's read-only volume. The traceback stays in the controller.
    pending = SETUP_STATUS.with_suffix(".tmp")
    pending.write_text("ready\n" if state["ready"] else "failed\n")
    pending.replace(SETUP_STATUS)


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        body = json.dumps(obj, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/setup-complete":
            # Compose waits for a result. Harbor decides whether to start the agent.
            self._send(200 if SETUP_STATUS.is_file() else 503, {})
        elif self.path == "/health":
            # 500 on setup failure so the healthcheck can tell "failed" from "not yet".
            code = 200 if state["ready"] else (500 if state["error"] else 503)
            self._send(code, {"ready": state["ready"], "error": state["error"]})
        else:
            self._send(404, {})

    def do_POST(self):
        if self.path != "/evaluate":
            return self._send(404, {})
        if not state["ready"]:
            return self._send(200, {"score": None, "raw": None, "error": state["error"] or "setup not finished"})
        with lock:
            try:
                env = state["env"]
                raw = evaluate_phase(env) if phased["phases"] else env.evaluate()
                score = raw.get("score") if isinstance(raw, dict) else raw
                log.info("evaluate -> %r", raw)
                self._send(200, {"score": float(score), "raw": raw, "error": None})
            except Exception as exc:
                err = traceback.format_exc()
                # Upstream's infrastructure errors carry the cause in .details.
                details = getattr(exc, "details", None)
                if details:
                    err += f"\ndetails: {details!r}"
                log.error("evaluate failed:\n%s", err)
                self._send(200, {"score": None, "raw": None, "error": err})


SETUP_STATUS.parent.mkdir(exist_ok=True)
SETUP_STATUS.unlink(missing_ok=True)
threading.Thread(target=boot, daemon=True).start()
HTTPServer(("127.0.0.1", 7000), Handler).serve_forever()
