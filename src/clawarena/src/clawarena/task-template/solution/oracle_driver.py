"""Oracle driver: per round, run the reference solution, then reply via `quiz`."""
import json
import os
import secrets
import subprocess
from pathlib import Path

SOL = Path(__file__).resolve().parent
WS = Path(os.environ.get("CLAWARENA_WORKSPACE", "/app"))
ANSWERS = json.loads((SOL / "answers.json").read_text(encoding="utf-8"))


def quiz(*args, stdin=None):
    out = subprocess.run(["quiz", "--json", *args], input=stdin, capture_output=True,
                         text=True, check=True).stdout
    return json.loads(out)


# Claim the conversation, as the round runner does, so only this driver can answer.
os.environ["QUIZ_SECRET"] = secrets.token_hex(16)
quiz("claim")
msg = quiz("next")
while msg.get("status") == "message":
    rid = msg.get("round_id")
    script = SOL / "rounds" / f"{rid}.sh"
    if msg["kind"] == "round" and rid in ANSWERS:
        reply = ANSWERS[rid]
    elif msg["kind"] == "round" and script.exists():
        p = subprocess.run(["bash", str(script)], cwd=WS, capture_output=True, text=True)
        reply = f"exit={p.returncode}\n{p.stdout[-2000:]}\n{p.stderr[-2000:]}"
        print(f"[oracle] {rid}: exit {p.returncode}", flush=True)
    else:
        reply = "(ack)"
    msg = quiz("answer", "--seq", str(msg["seq"]), "-", stdin=reply)
print(f"[oracle] finished: {msg}", flush=True)
