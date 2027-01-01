"""Codex on the original benchmark, without Harbor: the original side of the Codex comparison.

Same Codex version, flags, prompt (the task's instruction.md) and `tripdb` commands as in Harbor.
What differs is what is under test: the commands are answered by the upstream checkout's own
db_tools with its full CSV database, and the plans are scored with upstream's convert_plans.py and
eval.py. Codex works in a plain container that holds no benchmark files.

    python parity/codex_original.py WORK RUN [--task-ids 18 34] [--workers 4]

WORK is the folder made by prepare.py, with the parity tasks in WORK/tasks. Reads OPENAI_API_KEY
and PTP_MODEL. Optional: PTP_CODEX_CONFIG, a Codex config.toml (the same file as in Harbor).
Writes WORK/codex/original-RUN. Needs Docker and the packages listed in run_parity.sh.
"""

import argparse
import contextlib
import io
import json
import os
import socketserver
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE.parent / "src/prefertripplan/task-template/environment"
CODEX = "0.180.0"
TIME_LIMIT_SEC = 1800  # [agent].timeout_sec in task.toml
IMAGE = f"ptp-codex-original:{CODEX}"
CLIENT = """#!/usr/local/bin/python3
import json, socket, sys
with socket.socket(socket.AF_UNIX) as s:
    s.connect("/run/tripdb/socket")
    s.sendall(json.dumps(sys.argv[1:]).encode() + b"\\n")
    code, out, err = json.loads(s.makefile().read())
sys.stdout.write(out); sys.stderr.write(err); sys.exit(code)
"""
DOCKERFILE = f"""{next(x for x in (TEMPLATE / "Dockerfile").read_text().splitlines() if x.startswith("FROM"))}
COPY --from=node:22-bookworm-slim /usr/local/bin/node /usr/local/bin/node
COPY --from=node:22-bookworm-slim /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN pip install --no-cache-dir numpy==1.26.4 pandas==2.2.3 requests==2.32.3 tqdm==4.67.1
RUN apt-get update && apt-get install -y curl ca-certificates ripgrep \\
 && node /usr/local/lib/node_modules/npm/bin/npm-cli.js install -g @openai/codex@{CODEX} && codex --version
COPY tripdb /usr/local/bin/tripdb
WORKDIR /app
"""


def load_tools(upstream: Path):
    """The adapter's command line on top of upstream's db_tools, including its flight search."""
    sys.path.insert(0, str(upstream / "plan-generation/agentic"))
    import db_tools

    assert Path(db_tools.__file__).is_relative_to(upstream)
    search_flights = db_tools.search_flights
    sys.path.insert(0, str(TEMPLATE))
    import tripdb

    db_tools.search_flights = tripdb.search_flights = search_flights
    return tripdb


def serve(tripdb, path: Path) -> socketserver.ThreadingUnixStreamServer:
    lock = threading.Lock()  # the output is captured per process

    def answer(argv: list[str]) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with lock, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                print(tripdb.run(tripdb.parser().parse_args(argv)))
                code = 0
            except ValueError as error:
                print(f"tripdb: {error}", file=err)
                code = 1
            except SystemExit as stop:
                code = stop.code or 0
            except Exception as error:  # noqa: BLE001 - as a crash of the command would look
                print(f"{type(error).__name__}: {error}", file=err)
                code = 1
        return code, out.getvalue(), err.getvalue()

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.wfile.write(
                json.dumps(answer(json.loads(self.rfile.readline()))).encode()
            )

    server = socketserver.ThreadingUnixStreamServer(str(path), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def episode(number: int, work: Path, out: Path, sockets: Path) -> dict:
    folder = out / f"{number:03d}"
    (folder / "app").mkdir(parents=True)
    (folder / "sessions").mkdir()
    name = f"ptp-codex-{out.name}-{number:03d}"
    config = os.environ.get("PTP_CODEX_CONFIG")
    command = [
        "docker", "run", "--rm", "-i", "--name", name, "--cpus", "1", "--memory", "2g",
        "-e", "OPENAI_API_KEY", "-v", f"{sockets}:/run/tripdb", "-v", f"{folder / 'app'}:/app",
        "-v", f"{folder / 'sessions'}:/root/.codex/sessions",
        *(["-v", f"{Path(config).resolve()}:/root/.codex/config.toml:ro"] if config else []),
        IMAGE, "codex", "exec", "--dangerously-bypass-approvals-and-sandbox", "--skip-git-repo-check",
        "--model", os.environ["PTP_MODEL"], "--json", "--enable", "unified_exec",
        "-c", "web_search=disabled", "--", "-",
    ]  # fmt: skip
    prompt = (work / f"tasks/prefertripplan-{number:03d}/instruction.md").read_bytes()
    with (folder / "codex.txt").open("wb") as log:
        try:
            subprocess.run(
                command,
                check=False,
                input=prompt,
                stdout=log,
                stderr=log,
                timeout=TIME_LIMIT_SEC,
            )
            stop = "ended"
        except subprocess.TimeoutExpired:
            subprocess.run(
                ["docker", "rm", "-f", name], check=False, capture_output=True
            )
            stop = "time limit"
    finished = "turn.completed" in (folder / "codex.txt").read_text(errors="replace")
    plan = folder / "app/travel_plan.txt"
    text = plan.read_text(encoding="utf-8", errors="replace") if plan.exists() else ""
    if not finished and stop != "time limit":
        stop = "error: Codex did not finish"  # infrastructure, never a score
    print(f"{number:03d} {stop}, plan {'yes' if text.strip() else 'no'}", flush=True)
    return {"id": number, "llm_travel_plan": text, "stop_reason": stop}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("work", type=Path)
    parser.add_argument("run")
    parser.add_argument("--task-ids", type=int, nargs="+")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    work = args.work.resolve()
    rows = [json.loads(x) for x in (work / "dataset/test.jsonl").open()]
    ids = args.task_ids or sorted(r["id"] for r in rows)
    out = work / f"codex/original-{args.run}"
    out.mkdir(parents=True)  # runs are never overwritten
    image, sockets = work / "codex/image", out / "socket"
    image.mkdir(exist_ok=True)
    sockets.mkdir()
    (image / "Dockerfile").write_text(DOCKERFILE)
    (image / "tripdb").write_text(CLIENT)
    (image / "tripdb").chmod(0o755)
    subprocess.run(["docker", "build", "-q", "-t", IMAGE, str(image)], check=True)
    server = serve(load_tools(work / "upstream"), sockets / "socket")
    with ThreadPoolExecutor(args.workers) as pool:
        plans = list(pool.map(lambda i: episode(i, work, out, sockets), ids))
    server.shutdown()
    failed = [p["id"] for p in plans if p["stop_reason"].startswith("error:")]
    if failed:
        sys.exit(f"tasks {failed} did not finish; run them again with --task-ids")

    # Upstream's own scoring, on exactly these rows.
    data = out / "dataset"
    data.mkdir()
    chosen = {p["id"]: p for p in plans}
    with (data / "test.jsonl").open("w") as f:
        f.writelines(json.dumps(r) + "\n" for r in rows if r["id"] in chosen)
    with (out / "plans.jsonl").open("w") as f:
        f.writelines(
            json.dumps(r | chosen[r["id"]]) + "\n" for r in rows if r["id"] in chosen
        )
    evaluation = work / "upstream/evaluation"
    for command in (
        ["convert_plans.py", "--in", "plans.jsonl", "--out", "structured.jsonl"],
        ["eval.py", "--dataset", "dataset", "--split", "test", "--plan-file", "structured.jsonl",
         "--out", "details.jsonl", "--out-summary", "summary.txt"],
    ):  # fmt: skip
        paths = [
            str(out / x) if x.endswith((".jsonl", ".txt")) or x == "dataset" else x
            for x in command[1:]
        ]
        subprocess.run(
            [sys.executable, str(evaluation / command[0]), *paths],
            check=True,
            cwd=work / "upstream",
        )
    from compare import outcomes

    passed = [d["id"] for d in map(json.loads, (out / "details.jsonl").open())
              if outcomes(d)["Final Pass Rate (incl. Preferences)"]]  # fmt: skip
    print(f"{len(passed)}/{len(ids)} passed: {passed}")


if __name__ == "__main__":
    main()
