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
    (77, agent.ApiError, False)])
def test_sii_failure_policy(tmp_path, code, typ, valid):
    with pytest.raises(typ):
        exchange(transport(tmp_path, code, family="code_loss_single"))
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
    ("HTTP 500",75), ("connection closed",75), ("maximum context length",76), ("wait",77), ("progress",0), ("tool",0), ("tool_error",0), ("bridge_exit",78)])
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
    b = importlib.import_module("sii_agent_sdk.bridge")
    bridge = tmp_path/"bridge.js"
    bridge.write_text("""
const rl=require('node:readline').createInterface({input:process.stdin});
rl.on('line', () => {
    const f=process.env.FIXTURE_REASON;
    if(f==='wait') return;
    if(f==='bridge_exit') process.exit(1);
    if(f==='tool' || f==='tool_error'){
        process.stdout.write(JSON.stringify({type:'tool_call',tool_call_id:'tool',tool_name:'fixture',args:{}})+'\\n');
        setTimeout(()=>process.stdout.write(JSON.stringify({type:'tool_result',tool_use_id:'tool',content:'ok',is_error:f==='tool_error'})+'\\n'),1400);
        setTimeout(()=>process.stdout.write(JSON.stringify({type:'completed',metadata:{session_id:'stub'}})+'\\n'),1600);
        return;
    }
    if(f==='progress'){
        [0,1000,2000,3000,4000,5000,6000].forEach(x=>setTimeout(()=>process.stdout.write(JSON.stringify({type:'assistant_message',content:[{type:'text',text:'ok'}]})+'\\n'),x));
        setTimeout(()=>process.stdout.write(JSON.stringify({type:'completed',metadata:{session_id:'stub'}})+'\\n'),7000);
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
           "BRIDGE_TIMEOUT_MS":"5000" if failure=="progress" else "1000" if failure in ("wait","tool","tool_error") else "4000"}
    with patch.dict(os.environ, env, clear=True), patch.object(q, "BridgeProcess", q.BridgeProcess), patch.object(b, "BridgeProcess", b.BridgeProcess):
        failures = sh.monitor_bridge()
        if expected:
            with pytest.raises(sh.SiiTurnFailure) as exc:
                asyncio.run(sh.main(state,prompt,audit=failures))
            assert exc.value.code == expected and failures == [expected]
            assert state.exists() == (expected == 76)
        else:
            asyncio.run(sh.main(state,prompt,audit=failures))
            assert json.loads(state.read_text())["session_id"] == "stub" and not failures and failures.valid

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


@pytest.mark.parametrize("family", ["research_rubric", "backend_java_rubric", "backend_cpp_rubric", "backend_py_rubric", "code_mse_rubric", "code_loss_single", "mcp_filesystem"])
def test_context_limit_recovers_workspace(tmp_path, family):
    result = exchange(transport(tmp_path, 76, family=family))
    assert base64.b64decode(result["workspace"]) == b"synthetic"
    assert result["output"] == ""
    receipt = json.loads((tmp_path/"agencybench-turns.jsonl").read_text())
    assert receipt["outcome"] == "context_limit"


@pytest.mark.parametrize("inner", ["codex", "claude-code"])
def test_nonzero_standard_cli_is_invalid(tmp_path, inner):
    env = SimpleNamespace(upload_file=AsyncMock(), download_file=AsyncMock(),
        exec=AsyncMock(side_effect=[SimpleNamespace(return_code=0)]*(3 if inner=="codex" else 2)
                       +[SimpleNamespace(return_code=1, stdout="", stderr="synthetic api error")]))
    tr=agent.HarborContainerTransport(environment=env, inner_agent=inner, model_name="fixture",
                                      runner_family="research_rubric", logs_dir=tmp_path)
    with pytest.raises(agent.ApiError):
        exchange(tr)
    env.download_file.assert_not_awaited()
    assert json.loads((tmp_path/"agencybench-turns.jsonl").read_text())["outcome"]=="standard_agent_failure"


def test_native_options_compat_keeps_no_upload(monkeypatch):
    pytest.importorskip("sii_agent_sdk")
    from dataclasses import replace
    from agencybench import sii_history as sh
    with monkeypatch.context() as m:
        m.setattr(sh.SiiAgentOptions, "__init__", sh.SiiAgentOptions.__init__)
        m.setenv("SII_ENABLE_DATA_UPLOAD", "false")
        sh.native_sdk_compat()
        opts=sh.SiiAgentOptions(enable_data_upload=False, env={"SII_OPENAI_MODEL":"offline"})
        assert replace(opts).env["SII_ENABLE_DATA_UPLOAD"]=="false"
        with pytest.raises(ValueError):
            sh.SiiAgentOptions(enable_data_upload=True)


def test_native_audit_rejects_no_bridge_or_unfinished_query():
    pytest.importorskip("sii_agent_sdk")
    from agencybench.sii_history import BridgeAudit
    audit=BridgeAudit()
    assert not audit.valid
    audit.started=audit.requests=1
    assert not audit.valid
    audit.completed=1
    assert audit.valid
    audit.append(75)
    assert not audit.valid


@pytest.mark.parametrize("code", [0, 1])
def test_claude_requires_linux_sandbox(code):
    env=SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(return_code=code)))
    tr=agent.HarborContainerTransport(environment=env, inner_agent="claude-code", model_name="fixture")
    if code:
        with pytest.raises(agent.HealthcheckError):
            asyncio.run(tr.validate_provider())
    else:
        asyncio.run(tr.validate_provider())
    args=env.exec.await_args
    assert args.args[0].startswith("bwrap --unshare-all")
    assert args.kwargs["user"]=="agencyrunner"
    assert "--permission-mode acceptEdits" in tr._build_inner_command()
    assert "--setting-sources user" in tr._build_inner_command()


def test_native_report_must_be_fresh(tmp_path):
    pytest.importorskip("sii_agent_sdk")
    from agencybench.native_checked import report_files
    model=tmp_path/"fixture"; model.mkdir()
    report=model/"meta_eval.json"; report.write_text("{}")
    before=report_files(tmp_path)
    report.write_text('{"score": 0}')
    assert before != report_files(tmp_path)
    other=tmp_path/"link"; other.symlink_to(model, target_is_directory=True)
    assert len(report_files(tmp_path))==1

@pytest.mark.parametrize("code", [1, 78, 126, 127, 137, -9])
def test_unclassified_sii_exit_is_never_scoreable(tmp_path, code):
    tr=transport(tmp_path, code, family="research_rubric")
    with pytest.raises(agent.HealthcheckError):
        exchange(tr)
    tr._env.download_file.assert_not_awaited()
    assert json.loads((tmp_path/"agencybench-turns.jsonl").read_text())["outcome"] == "sii_runner_failure"
    pytest.importorskip("harbor")
    from harbor.models.trial.error_policy import policy_for
    assert not policy_for("HealthcheckError").has_valid_reward


def test_cli_malformed_prior_state_fails_before_any_bridge(tmp_path):
    pytest.importorskip("sii_agent_sdk")
    import os
    import subprocess
    import sys
    state=tmp_path/"history.json"
    state.write_text("malformed sensitive-marker control")
    prompt=tmp_path/"prompt.txt"; prompt.write_text("synthetic fixture")
    env={**os.environ, "SII_TARGET_MODEL":"fixture", "SII_BRIDGE_PATH":"/nonexistent"}
    cmd=[sys.executable, "-B", "-c",
        "from agencybench.sii_history import run_cli; from pathlib import Path; import sys; sys.exit(run_cli([sys.argv[1]],Path(sys.argv[2])))",
        str(state),str(prompt)]
    result=subprocess.run(cmd,env=env,capture_output=True,text=True)
    assert result.returncode==78
    assert result.stdout==""
    assert result.stderr.strip()=="SII runner infrastructure failure"
    assert state.read_text()=="malformed sensitive-marker control"


def test_completed_sii_turn_with_failed_tool_remains_scoreable(tmp_path):
    tr=transport(tmp_path, 0)
    assert base64.b64decode(exchange(tr)["workspace"]) == b"synthetic"
    assert json.loads((tmp_path/"agencybench-turns.jsonl").read_text())["outcome"]=="completed"


def test_outer_turn_timeout_remains_agent_failure(tmp_path):
    tr=transport(tmp_path, 0)
    tr._env.exec=AsyncMock(side_effect=[SimpleNamespace(return_code=0), TimeoutError()])
    with pytest.raises(agent.AgentOutputError, match="timed out"):
        exchange(tr)

def test_sii_venv_inherits_declared_scientific_runtime(upstream_root, tmp_path):
    from agencybench.adapter import AgencyBenchAdapter
    task, = AgencyBenchAdapter(tmp_path, upstream_dir=upstream_root,
        task_ids=["agencybench-code-scenario-01"], split="implemented", inner_agent="sii").run()
    dockerfile=(task/"environment/Dockerfile").read_text()
    assert "python3 -m venv --system-site-packages /opt/agency-sii" in dockerfile
    assert dockerfile.index("numpy==") < dockerfile.index("--system-site-packages")


def test_verifier_removes_only_its_temporary_sdk_stubs(tmp_path, monkeypatch):
    import sys
    import builtins
    from agencybench import verifier
    # Simulate an environment with no SDK, even on machines with one installed.
    with monkeypatch.context() as m:
        for name in list(sys.modules):
            if name == "sii_agent_sdk" or name.startswith("sii_agent_sdk."):
                m.delitem(sys.modules, name)
        old_import=builtins.__import__
        def without_sdk(name,*args,**kwargs):
            if name=="sii_agent_sdk" and name not in sys.modules:
                raise ImportError("fixture missing SDK")
            return old_import(name,*args,**kwargs)
        m.setattr(builtins,"__import__",without_sdk)
        script=tmp_path/"fake_eval.py"
        script.write_text("from sii_agent_sdk import SiiAgentOptions\n")
        mod=verifier.load_upstream_module(script,"fixture_stub_eval")
        assert mod.SiiAgentOptions
        assert "sii_agent_sdk" not in sys.modules
        assert "sii_agent_sdk.query" not in sys.modules
        script.write_text("from sii_agent_sdk import SiiAgentOptions\nraise RuntimeError('fixture')\n")
        with pytest.raises(RuntimeError,match="fixture"):
            verifier.load_upstream_module(script,"fixture_stub_error")
        assert "sii_agent_sdk" not in sys.modules


def test_context_limit_first_completion_metadata_reaches_retry(tmp_path, capsys):
    pytest.importorskip("sii_agent_sdk")
    import importlib
    import os
    import shutil
    from unittest.mock import patch
    from agencybench import sii_history as sh
    if not shutil.which("node"):
        pytest.skip("node not installed")
    q = importlib.import_module("sii_agent_sdk.query")
    b = importlib.import_module("sii_agent_sdk.bridge")
    bridge = tmp_path / "bridge.js"
    bridge.write_text(r"""
const rl=require('node:readline').createInterface({input:process.stdin});
const fs=require('node:fs');
rl.on('line', (line) => {
 const req=JSON.parse(line).params;
 fs.appendFileSync(process.env.FIXTURE_REQUESTS, JSON.stringify(req)+'\n');
 if(req.prompt==='first'){
   process.stdout.write(JSON.stringify({type:'assistant_message',content:[{type:'text',text:'synthetic partial'}]})+'\n');
   process.stderr.write('[AgentService] Turn 1 failed: maximum context length\n');
   process.stdout.write(JSON.stringify({type:'completed',metadata:{session_id:'first-context-session',environment_context:{cwd:'synthetic'}}})+'\n');
 } else {
   process.stdout.write(JSON.stringify({type:'assistant_message',content:[{type:'text',text:'recovery'}]})+'\n');
   process.stdout.write(JSON.stringify({type:'completed',metadata:{session_id:'first-context-session',environment_context:{cwd:'synthetic'}}})+'\n');
 }
});
""")
    prompts, state, requests = tmp_path/"prompt", tmp_path/"state", tmp_path/"requests"
    env = {"PATH":os.environ["PATH"], "SII_BRIDGE_PATH":str(bridge), "OPENAI_API_KEY":"offline",
           "SII_OPENAI_API_KEY":"offline", "SII_TARGET_MODEL":"offline",
           "SII_OPENAI_BASE_URL":"https://offline.invalid/v1", "FIXTURE_REQUESTS":str(requests),
           "BRIDGE_TIMEOUT_MS":"5000"}
    with patch.dict(os.environ, env, clear=True), patch.object(q, "BridgeProcess", q.BridgeProcess), patch.object(b, "BridgeProcess", b.BridgeProcess):
        audit=sh.monitor_bridge()
        prompts.write_text("first")
        with pytest.raises(sh.SiiTurnFailure) as exc:
            asyncio.run(sh.main(state,prompts,audit=audit))
        assert exc.value.code==76 and audit.valid
        first=json.loads(state.read_text())
        assert first["session_id"]=="first-context-session"
        assert first["environment_context"]=={"cwd":"synthetic"}
        assert capsys.readouterr().out==""
        prompts.write_text("retry")
        asyncio.run(sh.main(state,prompts,audit=audit))
        sent=[json.loads(line) for line in requests.read_text().splitlines()]
        assert sent[1]["session_id"]==first["session_id"]
        assert sent[1]["environment_context"]==first["environment_context"]
        assert sent[1]["history"]==first["history"]
        assert capsys.readouterr().out.strip()=="recovery"
        assert audit.valid and audit.requests==2 and audit.completed==1 and list(audit)==[76]
