#!/bin/bash
# Exercise the generated verifier and its shell entry point, without a simulator or GPU.
# Usage: scripts/test_verifier.sh ../../datasets/embodiedlab/pendulum-g
set -euo pipefail
task=$(cd "${1:?usage: $0 <generated task directory>}" && pwd)
image=$(docker build -q --network "${BUILD_NETWORK:-default}" --build-arg PIP_INDEX_URL="${PIP_INDEX_URL:-}" "$task/tests")
docker run --rm -i --network none "$image" python3 - <<'PY'
import json
import shutil
import subprocess
from pathlib import Path

capture = Path("/opt/embodiedlab/capture")
process = capture / "process"
out = Path("/logs/verifier")
instance = json.loads(Path("/opt/el/instance.json").read_text())
stopped = dict(schema_version="embodiedlab.process-record/v1", exp_id=instance["exp_id"],
               instance_id=instance["instance_id"], physics_hz=240, horizon_ticks=48000,
               end_tick=2400, end_reason="stopped", submitted=False, termination_detail=None, calls=[])


def check(name, episode=stopped, *, logs="{}", error=False, diagnostic=None, status="not_scored",
          broken_manifest=False):
    shutil.rmtree(capture, ignore_errors=True)
    shutil.rmtree(out, ignore_errors=True)
    process.mkdir(parents=True)
    if episode is not None:
        text = episode if isinstance(episode, str) else json.dumps(episode)
        (process / "episode.json").write_text(text)
    if logs is not None:
        (process / "bench_logs.json").write_text(logs)
    if error:
        (process / "error.txt").write_text("failed to finish the process record")
    if broken_manifest:
        (process / "manifest.json").write_text("{")
    result = subprocess.run(["bash", "/tests/test.sh"], capture_output=True, text=True)
    details = json.loads((out / "details.json").read_text())
    reward = out / "reward.txt"
    got = (result.returncode, reward.read_text().strip() if reward.exists() else None, details.get("status"))
    expected = (1, None, status) if status == "not_scored" else (0, "0", status)
    assert got == expected, (name, got, expected, details, result.stderr)
    if diagnostic:
        assert diagnostic in details.get("status_error", ""), (name, details)
    else:
        assert "status_error" not in details, (name, details)
    if broken_manifest:
        assert details["process_error"] and details["process_score"] is None, (name, details)
        assert not (out / "process_score.json").exists(), name
    elif "process_error" not in details:
        score = json.loads((out / "process_score.json").read_text())
        assert details["process_score"] == round(score["process_score"], 4), (name, details)
    print("ok", name, flush=True)


check("normal stop", status="not_submitted")
check("truncated process manifest", status="not_submitted", broken_manifest=True)
check("near budget", dict(stopped, end_tick=47999), status="budget_exhausted")
check("physical termination", dict(stopped, end_reason="sim_diverged"), status="agent_terminated")
check("GPU failure", dict(stopped, end_reason="physics_backend_failure", termination_detail="CUDA error"))
check("render failure", dict(stopped, end_reason="physics_backend_failure"),
      logs='{"backend_failure":{"where":"after_step"}}')
check("salvaged", dict(stopped, end_reason="sim_diverged", salvaged=True))
check("missing record", None, diagnostic="episode.json")
check("truncated record", "{", diagnostic="episode.json")
check("empty record", {}, diagnostic="end_reason")
check("non-object record", [], diagnostic="episode.json")
check("invalid reason", dict(stopped, end_reason=1), diagnostic="end_reason")
check("missing tick", {k: v for k, v in stopped.items() if k != "end_tick"}, diagnostic="end_tick")
check("invalid frequency", dict(stopped, physics_hz=False), diagnostic="physics_hz")
check("missing logs", logs=None, diagnostic="bench_logs.json")
check("truncated logs", dict(stopped, end_reason="physics_backend_failure"), logs="{", diagnostic="bench_logs.json")
check("invalid failure", logs='{"backend_failure":[]}', diagnostic="backend_failure")
check("recording error", error=True, diagnostic="error.txt")
check("inconsistent submission", dict(stopped, submitted=True), diagnostic="submitted")
check("missing seal", dict(stopped, end_reason="submitted", submitted=True), diagnostic="manifest.json")
PY
