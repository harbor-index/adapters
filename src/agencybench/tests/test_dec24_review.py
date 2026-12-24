"""Receipt, continuation and generation regressions; no network or real models."""
import asyncio
import base64
import io
import json
from pathlib import Path
import tarfile
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from agencybench import agent, stage_worker
from agencybench.adapter import AgencyBenchAdapter


def transport(tmp, code, family="research_rubric", inner="sii"):
    def download(src, dst):
        Path(dst).write_bytes(b"synthetic")
    env = SimpleNamespace(upload_file=AsyncMock(), download_file=AsyncMock(side_effect=download),
        exec=AsyncMock(side_effect=[SimpleNamespace(return_code=0),
            SimpleNamespace(return_code=code, stdout="fixture"), SimpleNamespace(return_code=0)]))
    return agent.HarborContainerTransport(environment=env, inner_agent=inner, model_name="offline",
                                           runner_family=family, logs_dir=tmp)


def exchange(transport):
    return asyncio.run(transport.exchange(subtask="subtask1", attempt=1,
                         prompt="example", workspace_notice="", workspace=""))


@pytest.mark.parametrize("code,typ,valid", [(75, agent.ApiError, False),
    (76, agent.ContextWindowExceededError, True), (77, agent.ApiError, False)])
def test_sii_failure_policy(tmp_path, code, typ, valid):
    with pytest.raises(typ):
        exchange(transport(tmp_path, code))
    receipt = json.loads((tmp_path/"agencybench-turns.jsonl").read_text())
    assert receipt["exit_code"] == code and "example" not in str(receipt)
    pytest.importorskip("harbor")
    from harbor.models.trial.error_policy import policy_for
    assert policy_for(typ.__name__).has_valid_reward == valid


@pytest.mark.parametrize("family,continues", [("research_rubric", True), ("backend_java_rubric", True),
    ("backend_cpp_rubric", True), ("backend_py_rubric", True), ("code_mse_rubric", True),
    ("code_loss_single", False), ("mcp_filesystem", False)])
def test_ordinary_failed_turn(tmp_path, family, continues):
    tr = transport(tmp_path, 1, family=family, inner="fixture")
    if continues:
        result = exchange(tr)
        assert result["output"] == "" and base64.b64decode(result["workspace"]) == b"synthetic"
    else:
        with pytest.raises(agent.AgentOutputError):
            exchange(tr)


def test_venv_link_not_materialized(tmp_path):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        t = tarfile.TarInfo("answer.txt")
        t.size = 2
        tar.addfile(t, io.BytesIO(b"ok"))
        t = tarfile.TarInfo("venv/bin/python")
        t.type, t.linkname = tarfile.SYMTYPE, "python3"
        tar.addfile(t)
    stage_worker.unpack(base64.b64encode(buf.getvalue()).decode(), tmp_path)
    assert (tmp_path/"answer.txt").read_bytes() == b"ok"
    assert not (tmp_path/"venv/bin/python").is_symlink()


def test_cli_no_partial_generation(tmp_path, upstream_root):
    out = tmp_path/"new"
    with pytest.raises(NotImplementedError):
        AgencyBenchAdapter(out, upstream_dir=upstream_root, split="all").run()
    assert not out.exists()


def test_stale_task_requires_overwrite(tmp_path, upstream_root):
    a = AgencyBenchAdapter(tmp_path, upstream_dir=upstream_root, limit=1)
    target, = a.run()
    (target/"instruction.md").write_text("stale")
    with pytest.raises(FileExistsError, match="--overwrite"):
        a.run()
    assert (target/"instruction.md").read_text() == "stale"

@pytest.mark.parametrize("failure,expected", [("",0), ("HTTP 401",75), ("HTTP 429",75),
    ("HTTP 500",75), ("connection closed",75), ("maximum context length",76), ("wait",77), ("progress",0)])
def test_real_sdk_with_offline_bridge(tmp_path, failure, expected, monkeypatch):
    """Real pinned Python SDK over pipes; Node stand-in never opens a socket."""
    pytest.importorskip("sii_agent_sdk")
    import importlib
    import os
    import shutil
    from unittest.mock import patch
    from agencybench import sii_history as sh
    if not shutil.which("node"):
        pytest.skip("node not installed")
    q = importlib.import_module("sii_agent_sdk.query")
    bridge = tmp_path/"bridge.js"
    bridge.write_text("""
const rl=require('node:readline').createInterface({input:process.stdin});
rl.on('line', () => {
    const f=process.env.FIXTURE_REASON;
    if(f==='wait') return;
    if(f==='progress'){
        [150,300,450].forEach(x=>setTimeout(()=>process.stdout.write(JSON.stringify({type:'assistant_message',content:[{type:'text',text:'ok'}]})+'\\n'),x));
        setTimeout(()=>process.stdout.write(JSON.stringify({type:'completed',metadata:{session_id:'stub'}})+'\\n'),600);
        return;
    }
    if(f) process.stderr.write('[AgentService] Turn 1 failed: '+f+'\\n');
    process.stdout.write(JSON.stringify({type:'completed',metadata:{session_id:'stub'}})+'\\n');
});
""")
    prompt, state = tmp_path/"prompt", tmp_path/"state"
    prompt.write_text("ok")
    env = {"PATH":os.environ["PATH"], "SII_BRIDGE_PATH":str(bridge), "OPENAI_API_KEY":"offline",
           "SII_OPENAI_API_KEY":"offline", "SII_AGENT_API_KEY":"offline",
           "SII_TARGET_MODEL":"offline", "SII_OPENAI_BASE_URL":"https://offline.invalid/v1", "FIXTURE_REASON":failure,
           "BRIDGE_TIMEOUT_MS":"300" if failure in ("wait","progress") else "4000"}
    with patch.dict(os.environ, env, clear=True), patch.object(q, "BridgeProcess", q.BridgeProcess):
        failures = sh.monitor_bridge()
        if expected:
            with pytest.raises(sh.SiiTurnFailure) as exc:
                asyncio.run(sh.main(state,prompt))
            assert exc.value.code == expected and failures == [expected]
            assert not state.exists()
        else:
            asyncio.run(sh.main(state,prompt))
            assert json.loads(state.read_text())["session_id"] == "stub" and not failures

def test_receipt_redacts_configured_secrets(tmp_path):
    tr = transport(tmp_path, 0)
    tr._extra_env = {"SII_PASSWORD": "dummy123", "OPENAI_API_KEY": "not-a-real-key"}
    tr._record("subtask1", 1, 0, "completed", "Done. dummy123 not-a-real-key Bearer example")
    r = json.loads((tmp_path/"agencybench-turns.jsonl").read_text())
    assert r["assistant_text"] == "Done. [redacted] [redacted] Bearer [redacted]"


@pytest.mark.parametrize("code", [0, 101])
def test_codex_preflights_actual_workspace_sandbox(code):
    environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(return_code=code)))
    tr = agent.HarborContainerTransport(environment=environment, inner_agent="codex", model_name="fixture")
    if code:
        with pytest.raises(agent.HealthcheckError, match="workspace-write sandbox preflight"):
            asyncio.run(tr.validate_provider())
    else:
        asyncio.run(tr.validate_provider())
    environment.exec.assert_awaited_once_with("codex sandbox linux --full-auto -- /bin/true",
        cwd="/tmp", env={"HOME": "/home/agencyrunner"}, user="agencyrunner")
