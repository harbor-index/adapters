"""One upstream stdio session per trial. Reconnecting never resets the lab."""

import json
import socketserver
import subprocess
import sys
from pathlib import Path

from opticslab.paths import load_task_index
from opticslab.scoring import _load_canonical_modules
from public_response import public_response

EXCHANGE = Path("/exchange")
TASK = load_task_index()[sys.argv[1]]
TASK_NAME = sys.argv[2]
RECORD = Path("/runs/trial") / (TASK["task_id"] + ".json")


def publish():
    # Same per-task scoring path as opticslab.scoring.score_run_dir.
    raw = json.loads(RECORD.read_text())
    normalize, score = _load_canonical_modules()
    row = normalize.normalize_record(TASK, raw, "trial")
    valid = not (row["crashed"] or raw.get("error")) and row["submitted"]
    verdict = {
        "task_name": TASK_NAME,
        "valid": bool(valid),
        "full_calib": bool(valid and score.is_full_calib(row)),
        "meets_spec": row["meets_spec"],
        "claim_calibration": row["claim_calibration"],
        "hours_used": row["hours_used"],
        "tool_calls": row["tool_calls"],
    }
    tmp = EXCHANGE / ".pending"
    tmp.write_text(json.dumps(verdict))
    tmp.replace(EXCHANGE / "verdict.json")


class Bridge(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(15)
        line = self.rfile.readline(1 << 20)
        if not line.endswith(b"\n"):
            return
        try:
            msg = json.loads(line)
        except (ValueError, UnicodeError):
            return
        if not isinstance(msg, dict):
            return
        # Notifications don't have replies. Keep the underlying stream aligned.
        if msg.get("id") is None or msg.get("method") in (
            "notifications/initialized",
            "notifications/cancelled",
        ):
            return
        child = self.server.upstream
        child.stdin.write(line)
        child.stdin.flush()
        response = child.stdout.readline()
        if not response:
            raise SystemExit("OpticsLab stdio process stopped")
        if RECORD.exists() and not (EXCHANGE / "verdict.json").exists():
            publish()
        self.wfile.write(public_response(msg, response))


if __name__ == "__main__":
    if any(EXCHANGE.iterdir()):
        raise SystemExit("Expected a fresh trial volume")
    command = [
        sys.executable,
        "-m",
        "opticslab",
        "stdio",
        "--task",
        TASK["task_id"],
        "--runs-dir",
        "/runs",
        "--run-tag",
        "trial",
    ]
    with subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as worker:
        # Don't expose the socket until the native worker is initialized.
        worker.stdin.write(b'{"jsonrpc":"2.0","id":0,"method":"tools/list"}\n')
        worker.stdin.flush()
        ready = json.loads(worker.stdout.readline())
        if not ready["result"]["tools"]:
            raise RuntimeError("No OpticsLab instruments available")
        path = EXCHANGE / "lab.sock"
        with socketserver.UnixStreamServer(str(path), Bridge) as server:
            server.upstream = worker
            path.chmod(0o666)
            server.serve_forever()
