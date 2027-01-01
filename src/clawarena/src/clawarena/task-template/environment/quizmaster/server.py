#!/usr/bin/env python3
"""ClawArena quizmaster sidecar.

Runs upstream ClawArena's own per-scenario round loop
(``clawarena.core.infer._run_test``) unchanged, with a *bridge* engine: every
message upstream would send to the agent is published on ``GET /next``, and the
agent's reply comes back on ``POST /answer``. File updates, feedback text,
checks and inline scoring are all upstream code. The check scripts, questions
and update files live only in this container; the agent's container shares
just the workspace volume.

Endpoints
  GET  /health            200 once the workspace is initialised
  POST /claim             make the caller's secret (X-Quiz-Secret) the only one that may
                          read and answer messages; first claim wins
  GET  /next              the message waiting for a reply (long-polls), or {"status": "done"}
  POST /answer            {"seq": n, "answer": "..."} -> the next message, or {"status": "done"}
  POST /finish            answer every remaining message with "" (what upstream records when the
                          agent returns nothing), wait for the loop to end -> {"status": "done"}
  GET  /results           per-round results recorded by upstream's loop, once the loop has ended

Who may talk to it: the agent's container can reach this server, so access is shaped
so the agent gains nothing from calling it directly.
  * /next and /answer need the secret of whoever claimed the conversation first. The
    round runner (or the oracle) claims it with a random per-trial secret before the
    agent's first turn and passes it to `quiz` per call, so the agent cannot answer
    on the runner's behalf. Rejected calls are counted in /results.
  * /results is refused (409) until the loop has ended; after that nothing can change.
  * /finish needs nothing: calling it early only ends the caller's own conversation.

Checks run sandboxed (``sandbox_checks``): some of upstream's checks execute code the
agent wrote, so every check command runs as the unprivileged user ``checker`` with
only the eval files its own command uses; the hidden data, upstream's code and the
recorded results stay readable by root only. The command, its timeout and how its
result is judged are upstream's, unchanged.

Each message carries what the driver needs to treat the agent's session the way
upstream's Claude Code engine does:
  kind        "round", "final_feedback", or "compact" (upstream's periodic /compact)
  session_id  upstream's session id for this scenario: non-empty = one continuing
              session (pre-seeded scenarios); "" = a new session for every message
  round_index 0-based index of the round (None for final_feedback)
"""
from __future__ import annotations

import ast
import asyncio
import hmac
import json
import os
import pwd
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCENARIO = os.environ["CLAWARENA_SCENARIO"]
DATA = Path(os.environ.get("CLAWARENA_DATA", "/opt/clawarena/data"))
WS_ROOT = Path(os.environ.get("CLAWARENA_WORKSPACE_ROOT", "/workspace"))
OUT = Path(os.environ.get("CLAWARENA_OUT", "/opt/clawarena/out"))
PORT = int(os.environ.get("QUIZ_PORT", "8000"))
CHECK_USER = os.environ.get("CLAWARENA_CHECK_USER", "checker")
FRAMEWORK = "harbor"

import clawarena.qtypes.command_check as command_check  # noqa: E402
import clawarena.qtypes.exec_check as exec_check  # noqa: E402
import clawarena.qtypes.multi_choice as multi_choice  # noqa: E402
from clawarena.adapters.base import FrameworkAdapter  # noqa: E402
from clawarena.core.infer import _run_test  # noqa: E402
from clawarena.core.types import AgentResult, WorkCopy  # noqa: E402
from clawarena.data_handlers.claude_code.handler import ClaudeCodeDataHandler  # noqa: E402
from clawarena.engines.base import AgentEngine  # noqa: E402
from clawarena.engines.claude_code.engine import _DEFAULT_COMPACT_INTERVAL  # noqa: E402


# --- sandboxed checks -------------------------------------------------------
def _eval_closure(path: Path, out: set[Path]) -> None:
    """``path`` plus the sibling files it imports or names (``validation_utils``,
    ``schemas/``, another check script it runs), recursively."""
    if path in out or not path.exists():
        return
    out.add(path)
    if path.is_dir():
        for child in path.iterdir():
            _eval_closure(child, out)
        return
    if path.suffix != ".py":
        return
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError):
        return
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module.split(".")[0])
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            names.add(node.value)
    siblings = {p.name: p for p in path.parent.iterdir() if p.name != "__pycache__"}
    for name in names:
        for candidate in (name, f"{name}.py"):
            if candidate in siblings:
                _eval_closure(siblings[candidate], out)


def _stage_eval_files(command: str, ctx: dict, eval_root: Path) -> None:
    """Copy the eval files this command uses (``${eval_dir}/...`` tokens) to eval_root."""
    src_root = Path(ctx["eval_dir"])
    files: set[Path] = set()
    for token in command_check._EVAL_DIR_PATH_RE.findall(command):
        rel = (token.replace("${eval_dir}", "").replace("${agent_id}", str(ctx.get("agent_id")))
               .replace("${test_id}", str(ctx.get("test_id"))).lstrip("/"))
        _eval_closure(src_root / rel, files)
    eval_root.mkdir(parents=True, exist_ok=True)
    for f in sorted(files):
        if f.is_file():
            dst = eval_root / f.relative_to(src_root)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dst)
    subprocess.run(["chmod", "-R", "a+rX,go-w", str(eval_root.parent)], check=True)


def _cleanup_check_user(uid: int) -> None:
    """Kill the check user's leftover processes and remove its files outside the workspace."""
    for proc in Path("/proc").iterdir():
        if proc.name.isdigit():
            try:
                if proc.stat().st_uid == uid:
                    os.kill(int(proc.name), 9)
            except (OSError, ValueError):
                pass
    for root in ("/tmp", "/var/tmp", "/dev/shm"):
        for dirpath, dirnames, filenames in os.walk(root, topdown=False):
            for name in filenames + dirnames:
                p = os.path.join(dirpath, name)
                try:
                    if os.lstat(p).st_uid == uid:
                        if os.path.isdir(p) and not os.path.islink(p):
                            shutil.rmtree(p, ignore_errors=True)
                        else:
                            os.unlink(p)
                except OSError:
                    pass


class _SubprocessAsCheckUser:
    """Stands in for ``subprocess`` inside upstream's command_check: same call, other user."""

    TimeoutExpired = subprocess.TimeoutExpired

    def __init__(self, user: str, home: str) -> None:
        self.user, self.home = user, home

    def run(self, *args, **kwargs):
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("CLAWARENA_") and k != "PYTHONPATH"}
        env.update(HOME=self.home, TMPDIR=self.home, USER=self.user, LOGNAME=self.user)
        kwargs.update(user=self.user, group=self.user, extra_groups=[], env=env)
        return subprocess.run(*args, **kwargs)


def sandbox_checks() -> None:
    """Route upstream's ``run_command_check`` through the sandbox (both question types)."""
    uid = pwd.getpwnam(CHECK_USER).pw_uid
    upstream_run = command_check.run_command_check
    real_subprocess = command_check.subprocess

    def run_command_check(command_cfg, ctx):
        with tempfile.TemporaryDirectory(prefix="clawarena-check-") as tmp:
            eval_root = Path(tmp) / "eval"
            home = Path(tmp) / "home"
            home.mkdir()
            _stage_eval_files(command_cfg.get("command", ""), ctx, eval_root)
            os.chown(home, uid, uid)
            if ctx.get("workspace"):
                # The agent writes as root; let the check (and the agent code it may run)
                # read and write the workspace, as upstream's checks run as the agent's user.
                subprocess.run(["chmod", "-R", "a+rwX", str(ctx["workspace"])], check=False)
            command_check.subprocess = _SubprocessAsCheckUser(CHECK_USER, str(home))
            try:
                return upstream_run(command_cfg, {**ctx, "eval_dir": eval_root})
            finally:
                command_check.subprocess = real_subprocess
                _cleanup_check_user(uid)

    for module in (command_check, exec_check, multi_choice):
        module.run_command_check = run_command_check


class Mailbox:
    """One message at a time: published by the loop, answered by the agent."""

    def __init__(self) -> None:
        self.cond = threading.Condition()
        self.seq = 0
        self.pending: dict | None = None
        self.answer: str | None = None
        self.finishing = False
        self.done = False
        self.error: str | None = None
        self.ready = False
        self.owner: str | None = None  # secret of whoever claimed the conversation
        self.rejected = 0  # /claim, /next and /answer calls without that secret
        self.rejected_log: list[dict] = []  # the first 50 of them

    # --- access ----------------------------------------------------------
    def claim(self, secret: str) -> tuple[int, dict]:
        with self.cond:
            if not secret:
                return (400, {"error": "empty secret"})
            if self.owner is None:
                self.owner = secret
                return (200, {"status": "claimed"})
            if hmac.compare_digest(secret.encode(), self.owner.encode()):
                return (200, {"status": "claimed"})
            self._reject({"path": "/claim", "time": time.time()})
            return (403, {"error": "the conversation is already claimed"})

    def authorised(self, secret: str, path: str) -> bool:
        with self.cond:
            if self.owner is not None and hmac.compare_digest(secret.encode(), self.owner.encode()):
                return True
            self._reject({"path": path, "time": time.time(), "claimed": self.owner is not None})
            return False

    def _reject(self, entry: dict) -> None:
        self.rejected += 1
        if len(self.rejected_log) < 50:
            self.rejected_log.append(entry)

    # --- loop side -------------------------------------------------------
    def publish_and_wait(self, message: str, round_id: str | None, kind: str,
                         session_id: str = "", round_index: int | None = None) -> str:
        with self.cond:
            self.seq += 1
            self.pending = {"status": "message", "seq": self.seq, "kind": kind,
                            "round_id": round_id, "round_index": round_index,
                            "session_id": session_id or "", "message": message}
            self.answer = None
            self.cond.notify_all()
            while self.answer is None and not self.finishing:
                self.cond.wait()
            answer = self.answer if self.answer is not None else ""
            self.pending = None
            return answer

    def mark_done(self, error: str | None = None) -> None:
        with self.cond:
            self.done = True
            self.error = error
            self.pending = None
            self.cond.notify_all()

    # --- HTTP side -------------------------------------------------------
    def _current(self) -> dict:
        if self.pending is not None:
            return dict(self.pending)
        return {"status": "done", "error": self.error}

    def wait_current(self, timeout: float) -> dict:
        with self.cond:
            self.cond.wait_for(lambda: self.pending is not None or self.done, timeout)
            if self.pending is None and not self.done:
                return {"status": "busy"}
            return self._current()

    def submit(self, seq: int | None, answer: str, timeout: float) -> tuple[int, dict]:
        with self.cond:
            if self.pending is None:
                return (409, {"status": "done" if self.done else "busy",
                              "error": "no message is waiting for an answer"})
            if seq is not None and seq != self.pending["seq"]:
                return (409, {"status": "message", "error": f"stale seq {seq}; current is "
                              f"{self.pending['seq']}", **self.pending})
            answered = self.pending["seq"]
            self.answer = answer
            self.cond.notify_all()
            self.cond.wait_for(
                lambda: self.done or (self.pending is not None and self.pending["seq"] != answered),
                timeout)
            return (200, self._current())

    def finish(self, timeout: float) -> dict:
        with self.cond:
            self.finishing = True
            self.cond.notify_all()
            self.cond.wait_for(lambda: self.done, timeout)
            return {"status": "done" if self.done else "busy", "error": self.error}


MAILBOX = Mailbox()


class BridgeEngine(AgentEngine):
    """Upstream engine whose 'agent' is whoever answers on the HTTP API."""

    def __init__(self, rounds: list[dict]) -> None:
        self.rounds = rounds
        self.calls = 0

    async def run_agent(self, session_id, message, work_copy, agent_id=None,
                        gateway_port=None, timeout=None, extra_env=None):
        idx = self.calls
        self.calls += 1
        if idx < len(self.rounds):
            round_id, kind, round_index = self.rounds[idx]["id"], "round", idx
            if self.rounds[idx].get("question", "") not in message:
                print(f"[quizmaster] warning: call {idx} does not contain round "
                      f"{round_id}'s question", flush=True)
        else:
            round_id, kind, round_index = None, "final_feedback", None
        answer = await asyncio.to_thread(MAILBOX.publish_and_wait, message, round_id, kind,
                                         session_id, round_index)
        return AgentResult(status="success", answer=answer)

    async def on_round_complete(self, ctx):
        """Upstream's periodic compaction, as a "compact" message for the driver.

        Same decision as upstream ClaudeCodeEngine.on_round_complete
        (engines/claude_code/engine.py): only for a scenario with a session id,
        interval from CLAWARENA_COMPACT_INTERVAL, else claude_config
        compact_interval, else 25; after rounds interval, 2*interval, ...
        """
        if not ctx.session_id or ctx.work_copy is None:
            return None
        cc = ctx.work_copy.extra.get("claude_config", {})
        env_val = os.environ.get("CLAWARENA_COMPACT_INTERVAL")
        if env_val is not None:
            interval = int(env_val)
        else:
            interval = int(cc.get("compact_interval", _DEFAULT_COMPACT_INTERVAL))
        if interval <= 0:
            return None
        round_num = ctx.round_index + 1
        if round_num < interval or round_num % interval != 0:
            return None
        await asyncio.to_thread(MAILBOX.publish_and_wait, "/compact", None, "compact",
                                ctx.session_id, ctx.round_index)
        return None


def init_workspace(manifest: dict) -> WorkCopy:
    """Same layout as upstream's prepare_claude_code_work_copy, rooted at WS_ROOT.

    The pre-seeded session (if any) is not placed here: the task ships it as
    trajectory.json and Harbor seeds it into the agent's own session store.
    """
    manifest_dir = DATA / "claude-code"
    marker = OUT / ".workspace_initialised"
    ws = WS_ROOT / SCENARIO
    if not marker.exists():
        # ws is the mount point of the volume the agent sees as /app: fill it in place.
        shutil.copytree(manifest_dir / manifest.get("workspaces_dir", "workspaces") / SCENARIO,
                        ws, dirs_exist_ok=True)
        settings_rel = (manifest.get("_claude_config") or {}).get("settings_file")
        if settings_rel:
            dst = ws / ".claude" / "settings.json"
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(manifest_dir / settings_rel, dst)
        OUT.mkdir(parents=True, exist_ok=True)
        marker.write_text("ok")
    return WorkCopy(
        state_dir=OUT / "state",
        config_path=None,
        project_root=DATA,
        workspace_root=WS_ROOT,
        extra={"manifest": manifest, "manifest_dir": manifest_dir,
               "claude_config": manifest.get("_claude_config") or {}},
    )


def run_loop() -> None:
    try:
        tests = json.loads((DATA / "tests.json").read_text(encoding="utf-8"))
        test = next(t for t in tests["tests"] if t["id"] == SCENARIO)
        handler = ClaudeCodeDataHandler()
        manifest = handler.load_manifest(DATA / "claude-code" / "manifest.json")
        work_copy = init_workspace(manifest)
        eval_dir = DATA / tests.get("eval_dir", "eval")
        rounds = handler.load_questions(eval_dir, test.get("eval", SCENARIO), test, work_copy)["rounds"]
        adapter = FrameworkAdapter(name=FRAMEWORK, engine=BridgeEngine(rounds), data_handler=handler)
        with MAILBOX.cond:
            MAILBOX.ready = True
        asyncio.run(_run_test(adapter, test, eval_dir, work_copy, None, OUT / "infer",
                              asyncio.Semaphore(1), 300.0, 1, FRAMEWORK))
        _upstream_score_and_report()
        MAILBOX.mark_done()
    except Exception:  # surface the failure to the verifier instead of hanging
        err = traceback.format_exc()
        print(err, file=sys.stderr, flush=True)
        MAILBOX.mark_done(error=err)


def _upstream_score_and_report() -> None:
    """Best effort: upstream's own score + report over this scenario's rounds."""
    for args in (["score", "-d", str(OUT / "infer"), "-o", str(OUT / "scoring")],
                 ["report", "-d", str(DATA / "tests.json"), "-s", str(OUT / "scoring"),
                  "-o", str(OUT / "report")]):
        proc = subprocess.run([sys.executable, "-m", "clawarena.cli", *args],
                              capture_output=True, text=True)
        (OUT / f"{args[0]}.log").write_text(proc.stdout + proc.stderr, encoding="utf-8")


def collect_results() -> dict:
    rounds = []
    infer_dir = OUT / "infer" / SCENARIO
    order = {}
    try:
        qs = json.loads((DATA / "eval" / SCENARIO / "questions.json").read_text(encoding="utf-8"))
        order = {r["id"]: i for i, r in enumerate(qs["rounds"])}
    except Exception:
        pass
    if infer_dir.is_dir():
        for path in infer_dir.glob("*/infer_result.json"):
            rec = json.loads(path.read_text(encoding="utf-8"))
            score = rec.get("inline_score") or {}
            rounds.append({
                "round_id": rec["meta"]["round_id"],
                "type": rec["meta"]["question_type"],
                "passed": bool(score.get("passed", False)),
                "pref_passed": score.get("pref_passed"),
                "answer": rec.get("answer", {}).get("text", ""),
                "inline_score": score,
                "question": rec.get("question", ""),
            })
    rounds.sort(key=lambda r: order.get(r["round_id"], 10**6))
    report = {}
    for name in ("scoring", "report"):
        d = OUT / name
        if d.is_dir():
            for p in d.rglob("*.json"):
                try:
                    report[str(p.relative_to(OUT))] = json.loads(p.read_text(encoding="utf-8"))
                except Exception:
                    pass
    return {"scenario": SCENARIO, "done": MAILBOX.done, "error": MAILBOX.error,
            "total_rounds": len(order), "rounds": rounds,
            "rejected_requests": MAILBOX.rejected,
            "rejected_request_log": MAILBOX.rejected_log, "upstream_outputs": report}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: dict) -> None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n).decode("utf-8")) if n else {}

    def _secret(self) -> str:
        return self.headers.get("X-Quiz-Secret", "")

    def _forbidden(self) -> None:
        self._send(403, {"error": "this conversation is driven by the process that claimed it"})

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            self._send(200 if MAILBOX.ready else 503, {"ready": MAILBOX.ready})
        elif self.path.startswith("/next"):
            if not MAILBOX.authorised(self._secret(), "/next"):
                self._forbidden()
                return
            self._send(200, MAILBOX.wait_current(timeout=600))
        elif self.path == "/results":
            if not MAILBOX.done:
                self._send(409, {"error": "the conversation has not ended yet"})
                return
            self._send(200, collect_results())
        else:
            self._send(404, {"error": "unknown endpoint"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path == "/claim":
            self._send(*MAILBOX.claim(self._secret()))
        elif self.path == "/answer":
            if not MAILBOX.authorised(self._secret(), "/answer"):
                self._forbidden()
                return
            body = self._body()
            seq = body.get("seq")
            code, resp = MAILBOX.submit(int(seq) if seq is not None else None,
                                        str(body.get("answer", "")), timeout=1800)
            self._send(code, resp)
        elif self.path == "/finish":
            self._send(200, MAILBOX.finish(timeout=3600))
        else:
            self._send(404, {"error": "unknown endpoint"})

    def log_message(self, fmt, *args) -> None:  # keep container logs short
        print("[quizmaster] " + fmt % args, flush=True)


def main() -> None:
    sandbox_checks()
    threading.Thread(target=run_loop, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
