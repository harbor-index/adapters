"""WildAGTEval runtime sidecar.

Runs upstream WildAGTEval's own turn-level teacher-forcing evaluation for ONE
target point (`StepByStepLLMEvaluator.evaluate_jsonl_file_turn_level_tf`, the code
path behind paper Table 3), with the model call replaced by a bridge: every
time upstream asks the model for its next response, the bridge waits for the
agent's next action (`wildagt call` / `wildagt end-turn`) and returns it as that
response. Everything else (gold-prefix replay, complexity injection, the
15-step-per-turn limit, the cross-turn phase, result files) is upstream code.

After the conversation ends, `/score` runs upstream's analyzer exactly as
`scripts/run_isolated_eval_analysis.sh` does and returns the verdict. Harbor
calls it through settle.py (a collect hook, after the agent's container has
stopped) and hands the result to the separate verifier.

The agent's container can only reach this process over HTTP; upstream's code,
data and the gold answers stay in this container.
"""

import json
import os
import re
import subprocess
import sys
import threading
import traceback
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

UPSTREAM = Path(os.environ.get("WILDAGT_UPSTREAM", "/opt/wildagteval/API_Complexity"))
DATA_DIR = "atomic_conversation_units/success_conversations/Combined_transformed"
# Paper Table 3, complexity-injected columns (scripts/run_isolated_eval.sh,
# ABLATION_CONFIGS "ON" rows): prompt file, uncertainty config, target functions.
SETTINGS = {
    "adhoc": ("centralized_prompt.md", "adhoc.yaml", "target_functions_adhoc.yaml"),
    "unclear": ("centralized_prompt_unclear.md", "adhoc.yaml", "target_functions_unclear.yaml"),
    "info_notice": (
        "centralized_prompt_unclear.md",
        "informational_notice.yaml",
        "target_functions_informational_notice.yaml",
    ),
    "irrelevant": (
        "centralized_prompt_unclear.md",
        "partially_irrelevant.yaml",
        "target_functions_partially_irrelevant.yaml",
    ),
}
MAX_STEPS = 15  # scripts/run_isolated_eval.sh: --max-steps 15
MODEL_LABEL = "harbor-agent"
HUMAN_SEP = "\n\nHuman: "


class Bridge:
    """Hands upstream's model calls to the agent, one response at a time."""

    def __init__(self):
        self.cv = threading.Condition()
        self.action_lock = threading.Lock()
        self.seq = 0  # number of model calls upstream has made so far
        self.prompt = None  # prompt of the pending model call, if any
        self.response = None
        self.finished = False
        self.error = None
        self.system_prompt = ""
        self.base_humans = None  # "Human:" count when the agent first acts
        self.actions = []  # what the agent did, for the verifier log

    # -- upstream side (evaluation thread) --
    def llm(self, prompt):
        with self.cv:
            self.seq += 1
            self.prompt = prompt
            if self.base_humans is None:
                self.base_humans = prompt.count(HUMAN_SEP)
            self.cv.notify_all()
            while self.response is None:
                self.cv.wait()
            response, self.response, self.prompt = self.response, None, None
            return response

    def finish(self, error=None):
        with self.cv:
            self.finished = True
            self.error = error
            self.prompt = None
            self.cv.notify_all()

    # -- agent side (HTTP threads) --
    def _wait_ready(self):
        while self.prompt is None and not self.finished:
            self.cv.wait()

    def transcript(self, prompt):
        return prompt[len(self.system_prompt):].lstrip("\n")

    def state(self):
        with self.cv:
            self._wait_ready()
            return self._state_locked()

    def _state_locked(self):
        if self.finished:
            return {"state": "finished", "error": self.error}
        p = self.prompt
        i = p.rfind(HUMAN_SEP)
        return {
            "state": "waiting",
            "phase": "main" if p.count(HUMAN_SEP) <= self.base_humans else "next_turn",
            "calls_in_turn": p[i:].count("<API_RESPONSE>") if i >= 0 else 0,
        }

    def act(self, kind, response_text):
        with self.action_lock, self.cv:
            self._wait_ready()
            if self.finished:
                return {"state": "finished", "output": "The conversation is over. No further actions are possible."}
            before = self.prompt
            before_humans = before.count(HUMAN_SEP)
            seq = self.seq
            self.response = response_text
            self.actions.append({"kind": kind, "response": response_text})
            self.cv.notify_all()
            while self.seq == seq and not self.finished:
                self.cv.wait()
            if self.finished:
                out = ""
                if kind == "call":
                    out = RESULT.get("last_api_response", "")
                    out += "\n\n[This turn has ended: the limit of %d steps per turn was reached.]" % MAX_STEPS
                out += "\n\n[The conversation is over. No further actions are possible.]"
                return {"state": "finished", "output": out.strip()}
            after = self.prompt
            delta = after[len(before):].lstrip("\n") if after.startswith(before) else self.transcript(after)
            notes = []
            if kind == "call" and after.count(HUMAN_SEP) > before_humans:
                notes.append("[This turn has ended: the limit of %d steps per turn was reached.]" % MAX_STEPS)
            out = delta
            if notes:
                out = notes[0] + "\n\n" + delta
            return {"state": "waiting", "output": out.strip()}


BRIDGE = Bridge()
RESULT = {}
OUT_DIR = Path(os.environ.get("WILDAGT_OUT", "/var/lib/wildagt/results"))


def _call_llm(claude_client=None, prompt="", model_name="", model="", thinking=False, **kw):
    return BRIDGE.llm(prompt)


def load_upstream():
    os.chdir(UPSTREAM)
    sys.path.insert(0, str(UPSTREAM))
    fake = types.ModuleType("utils.litellm_api")
    fake.initialize_litellm_client = lambda: None
    fake.call_litellm_api = _call_llm
    import utils  # noqa: F401  (upstream package)

    sys.modules["utils.litellm_api"] = fake
    import step_by_step_llm_evaluator_teacher_forcing as ev

    return ev


def run_evaluation(setting, conversation, target):
    prompt_file, unc_file, tf_file = SETTINGS[setting]
    ev = load_upstream()
    jsonl = os.path.join(DATA_DIR, conversation + ".jsonl")
    tf_cfg = os.path.join("uncertainty_configs", tf_file)
    m = re.fullmatch(r"Turn(\d+)_Step(\d+)_([a-z_]+)", target)
    if not m:
        raise ValueError("bad target %r" % target)
    want = (int(m.group(1)), int(m.group(2)), m.group(3))

    evaluator = ev.StepByStepLLMEvaluator(
        max_steps=MAX_STEPS,
        step_timeout=130.0,
        uncertainty_config_path=os.path.join("uncertainty_configs", unc_file),
        model_id=MODEL_LABEL,
        enable_thinking=False,
        prompt_path=os.path.join("extracted_api", prompt_file),
        use_litellm=True,
    )
    BRIDGE.system_prompt = evaluator.centralized_prompt
    if not evaluator.validate_conversation_file(jsonl, "turn_level_teacher_forcing"):
        raise RuntimeError("upstream rejected the conversation file")

    orig_find = evaluator.find_target_points

    def only_target(jsonl_path, target_functions, target_config_path=None):
        points = orig_find(jsonl_path, target_functions, target_config_path)
        sel = [p for p in points if (p["turn_id"], p["step_id"], p["function_name"]) == want]
        if len(sel) != 1:
            raise RuntimeError("target %s not found among upstream target points" % target)
        return sel

    evaluator.find_target_points = only_target
    results = evaluator.evaluate_jsonl_file_turn_level_tf(jsonl, tf_cfg, MODEL_LABEL)
    qr = results["query_results"]
    if len(qr) != 1 or "error" in qr[0]:
        raise RuntimeError("upstream evaluation error: %s" % (qr[0].get("error") if qr else "no result"))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    evaluator.save_turn_level_results(
        qr, str(OUT_DIR), conversation, jsonl, results["filename"], results["user_id"], MODEL_LABEL
    )
    files = sorted(OUT_DIR.glob("*_TurnLevelTF_*.json"))
    if len(files) != 1:
        raise RuntimeError("expected one upstream result file, found %d" % len(files))
    RESULT["file"] = str(files[0])
    # When upstream stops right after the agent's last call (step limit, no next
    # turn), no later prompt carries that call's result; take it from the result file.
    saved = json.loads(files[0].read_text())
    results_seen = [
        s["api_result"] for q in saved["query_results"] for s in q.get("steps", []) if s.get("api_call") and s.get("api_result") is not None
    ]
    if results_seen:
        RESULT["last_api_response"] = "<API_RESPONSE>\nAPI Result: %s\n</API_RESPONSE>" % results_seen[-1]


def evaluation_thread(setting, conversation, target):
    try:
        run_evaluation(setting, conversation, target)
        BRIDGE.finish()
    except Exception as e:  # surfaced to the verifier as an infrastructure error
        traceback.print_exc()
        BRIDGE.finish(error="%s: %s" % (type(e).__name__, e))


def score():
    """Run upstream's analyzer as scripts/run_isolated_eval_analysis.sh does."""
    if BRIDGE.error:
        return {"error": BRIDGE.error}
    analysis_dir = str(OUT_DIR) + "_AdhocEval_analysis"
    proc = subprocess.run(
        [sys.executable, "unified_analyzer.py", str(OUT_DIR), "--batch", "--ad_hoc", "-o", analysis_dir, "--config", "configs"],
        cwd=str(UPSTREAM),
        capture_output=True,
        text=True,
    )
    name = Path(RESULT["file"]).name
    m = re.search(r"(✅|❌) " + re.escape(name), proc.stdout)
    report = Path(analysis_dir) / (Path(name).stem + "_unified_analysis.txt")
    out = {
        "analyzer_exit": proc.returncode,
        "result_file": name,
        "result": json.loads(Path(RESULT["file"]).read_text()),
        "analysis": report.read_text() if report.exists() else proc.stdout[-4000:],
        "actions": BRIDGE.actions,
    }
    if proc.returncode != 0 or not m:
        out["error"] = "analyzer did not report a verdict for %s" % name
    else:
        out["passed"] = m.group(1) == "✅"
    return out


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        if self.path == "/health":
            with BRIDGE.cv:
                ready = BRIDGE.prompt is not None or BRIDGE.finished
            return self._send(200 if ready else 503, {"ready": ready})
        if self.path == "/status":
            return self._send(200, BRIDGE.state())
        if self.path == "/show":
            with BRIDGE.cv:
                BRIDGE._wait_ready()
                if BRIDGE.finished:
                    return self._send(200, {"state": "finished", "output": "The conversation is over. No further actions are possible."})
                return self._send(200, {"state": "waiting", "output": BRIDGE.transcript(BRIDGE.prompt)})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        try:
            body = self._body()
        except Exception:
            return self._send(400, {"error": "request body must be JSON"})
        if self.path == "/call":
            call = body.get("call")
            if not (isinstance(call, dict) and isinstance(call.get("api"), str) and isinstance(call.get("params"), dict)):
                return self._send(400, {"error": 'expected {"api": "<name>", "params": {...}}'})
            text = "<API_CALL>\n" + json.dumps({"api": call["api"], "params": call["params"]}, ensure_ascii=False) + "\n</API_CALL>"
            return self._send(200, BRIDGE.act("call", text))
        if self.path == "/end_turn":
            return self._send(200, BRIDGE.act("end_turn", "<End of Turn>"))
        if self.path == "/score":
            # Ends any turn still open (an agent that stopped mid-conversation),
            # so scoring is final: once called, no further actions are possible.
            while True:
                with BRIDGE.cv:
                    if BRIDGE.finished:
                        break
                BRIDGE.act("auto_end_turn", "<End of Turn>")
            return self._send(200, score())
        self._send(404, {"error": "not found"})


def main():
    setting = os.environ["WILDAGT_SETTING"]
    conversation = os.environ["WILDAGT_CONVERSATION"]
    target = os.environ["WILDAGT_TARGET"]
    if setting not in SETTINGS:
        raise SystemExit("unknown WILDAGT_SETTING %r" % setting)
    threading.Thread(target=evaluation_thread, args=(setting, conversation, target), daemon=True).start()
    port = int(os.environ.get("WILDAGT_PORT", "8000"))
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
