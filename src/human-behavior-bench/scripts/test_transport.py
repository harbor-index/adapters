"""Integration smoke using a loopback fixture. No external API or model is involved."""
import json
import os
import re
import subprocess
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from human_behavior_bench.adapter import PACKAGE

adapter = PACKAGE.parents[1]
case_id = "hbb-finance-0028"
model = "gpt-5.4-mini-2026-03-17"
run_id = uuid.uuid4().hex[:8]
job = f"fixture-harbor-{run_id}"
original = Path(f"evidence/fixture-original-{run_id}")
requests = []


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        n = int(re.search(r"exactly (\d+) floats", body["messages"][0]["content"]).group(1))
        # First attempt malformed on each side. The second is a uniform distribution.
        values = [] if len(requests) % 2 == 0 else [1 / n] * n
        requests.append(body)
        message = {"content": json.dumps({"values": values})}
        result = json.dumps({"choices": [{"message": message}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(result)))
        self.end_headers()
        self.wfile.write(result)


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        env = dict(os.environ, HBB_BASE_URL=f"http://127.0.0.1:{server.server_port}/v1",
                   HBB_API_KEY="local-fixture")
        original_args = [sys.executable, str(adapter / "scripts/run_original.py"), "--model",
                         model, "--output", str(original), "--notebooks", "upstream",
                         "--task-ids", case_id]
        subprocess.run(original_args, env=env, check=True)
        harbor = str(Path(sys.executable).parent / "harbor")
        subprocess.run([harbor, "run", "-c", str(adapter / "run_parity.yaml"), "-a",
                        "human_behavior_bench.agent:HumanBehaviorDirect", "-m", model,
                        "-p", str(Path("datasets/parity") / case_id),
                        "--jobs-dir", "evidence", "--job-name", job], env=env, check=True)
        server.shutdown()
    assert len(requests) == 4 and all(req == requests[0] for req in requests)
    body = requests[0]
    assert body["model"] == model and body["reasoning_effort"] == "low"
    assert body["max_completion_tokens"] == 2048
    assert {"temperature", "seed", "max_tokens"}.isdisjoint(body)
    trials = list((Path("evidence") / job).glob("*/verifier/case_result.json"))
    assert len(trials) == 1
    expected = json.loads((original / f"{case_id}.json").read_text())
    assert json.loads(trials[0].read_text()) == expected
    print(f"Identical requests, retry and result; fixture reward {expected['reward']}")
