"""Smoke-test one generated DevRev oracle with the released CRM and submission services."""

import argparse

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from contextlib import contextmanager
from zipfile import ZipFile

import uvicorn


@contextmanager
def service(app):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 60
            while not server.started:
                if not thread.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError("The local benchmark service failed to start")
                time.sleep(0.1)
            yield f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            if thread.is_alive():
                raise RuntimeError("The local benchmark service failed to stop")


def expected_rows(data, task_id):
    def load(name):
        return json.loads((data / "crm_json_data" / (name + ".json")).read_text("utf-8"))

    accounts = load("accounts")
    tickets = load("tickets")
    total = Counter(t["account_id"] for t in tickets)
    open_tickets = [t for t in tickets if t["status"] in {"open", "in_progress"}]
    active = Counter(t["account_id"] for t in open_tickets)
    if task_id == "eng-l1-b":
        rows = [(a["account_name"], str(total[a["account_id"]]), str(active[a["account_id"]])) for a in accounts]
        return sorted(rows, key=lambda row: (-int(row[2]), row[0]))
    if task_id == "support-l1-a":
        rows = []
        for account in accounts:
            found = sorted((t["ticket_id"], t["subject"]) for t in open_tickets
                           if t["account_id"] == account["account_id"] and "refund" in t["subject"].casefold())
            if found:
                rows.append((account["account_name"], str(len(found)), "; ".join(f"{i} ({s})" for i, s in found)))
        return sorted(rows, key=lambda row: (-int(row[1]), row[0]))
    rep, = [u["user_id"] for u in load("users") if (u["first_name"], u["last_name"]) == ("Marcus", "Webb")]
    by_account = {}
    for deal in load("opportunities"):
        if deal["owner_id"] == rep and deal["stage"] not in {"closed_won", "closed_lost"}:
            by_account.setdefault(deal["account_id"], []).append(deal["opportunity_id"])
    rows = [(a["account_name"], str(total[a["account_id"]]), str(active[a["account_id"]]), a["owner_id"],
             ", ".join(sorted(by_account[a["account_id"]])))
            for a in accounts if a["account_id"] in by_account]
    return sorted(rows, key=lambda row: (-int(row[2]), row[0]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True, help="Original v1 Hub export")
    parser.add_argument("--tasks", type=Path, required=True, help="Adapter output directory")
    parser.add_argument("--task-id", required=True, choices=("eng-l1-b", "sales-l1-a", "support-l1-a"))
    args = parser.parse_args()
    solver = (args.tasks / args.task_id / "solution" / "solve.py").resolve()
    with tempfile.TemporaryDirectory(prefix="devrev-crm-") as tmp:
        root = Path(tmp)
        # Extract only the known application modules and the four CRM tables.
        with ZipFile(args.bundle / "base-image.zip") as base, ZipFile(args.bundle / "mcp-servers.zip") as servers:
            for name in ["base-image/app/main.py", "base-image/app/mcp_server.py"]:
                base.extract(name, root)
            for name in ["mcp-servers/crm/mcp_server.py", "mcp-servers/crm/server.py"]:
                servers.extract(name, root)
        with ZipFile(args.bundle / "data.zip") as data:
            for table in ["accounts", "users", "opportunities", "tickets"]:
                data.extract(f"crm_json_data/{table}.json", root)
        log = root / "responses.jsonl"
        os.environ.update(DATA_DIR=str(root), AGENT_LOG_PATH=str(log))
        sys.path[:0] = [str(root / "mcp-servers" / "crm"), str(root / "base-image")]
        from app.main import app as submission_app
        from mcp_server import _load_data, mcp

        _load_data()
        with service(mcp.http_app()) as crm:
            with service(submission_app) as app:
                env = {**os.environ, "PYTHONUTF8": "1", "NO_PROXY": "127.0.0.1,localhost",
                       "no_proxy": "127.0.0.1,localhost", "ENTERPRISEBENCH_CRM_MCP_URL": crm + "/mcp",
                       "ENTERPRISEBENCH_SUBMIT_URL": app + "/submit_agent_response"}
                subprocess.run([sys.executable, str(solver)], env=env, cwd=root, check=True, timeout=180)
        entry, = [json.loads(line) for line in log.read_text("utf-8").splitlines() if line.strip()]
        rows = [tuple(v.strip() for v in line.strip("|").split("|"))
                for line in entry["assistant"].splitlines() if line.startswith("| ")][2:]
        if rows != expected_rows(root, args.task_id) or not rows:
            raise AssertionError("Submitted rows differ from the independent fixture aggregation")
        print(f"PASS {args.task_id}: CRM MCP queried, one submission accepted, {len(rows)} ranked rows match the fixture.")


if __name__ == "__main__":
    main()
