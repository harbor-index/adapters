"""Parity tooling tests: the original-side runner and the collector, on synthetic data."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from last_translation.adapter import Item
from last_translation.upstream import UPSTREAM_COMMIT, verify_prompt

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"ltb_{name}", ROOT / "parity" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


run_original = _load("run_original")
collect = _load("collect_parity")

ITEM = Item(id=7, source_text="src", source_lang="German", target_lang="Czech", source_instructions=None,
            rules=("r1", "r2"), reference="ref")


class FakeClient:
    """chat.completions.create returning scripted replies; records the requests."""

    def __init__(self, replies):
        self.replies, self.requests = list(replies), []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.requests.append(kwargs)
        content = self.replies.pop(0)
        if isinstance(content, Exception):
            raise content
        return SimpleNamespace(model=kwargs["model"] + "-served",
                               choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


# --- run_original ------------------------------------------------------------

def test_run_item_sends_upstream_requests():
    client = FakeClient(["Překlad\n", "pass", "fail"])
    rec = run_original.run_item(client, ITEM, "gpt-6-luna", "judge-x")
    assert client.requests[0]["seed"] == 0 and client.requests[0]["model"] == "gpt-6-luna"
    assert client.requests[0]["messages"][0]["content"].startswith("Translate the following text from German to Czech.")
    assert client.requests[1]["messages"] == [{"role": "user", "content": verify_prompt("src", "Překlad", "r1")}]
    assert rec["translation"] == "Překlad" and rec["pass"] is False
    assert [r["pass"] for r in rec["rules"]] == [True, False]
    assert rec["served_model"] == "gpt-6-luna-served" and rec["judge_served_models"] == ["judge-x-served"]


def test_run_item_none_reply_is_empty_translation_without_judge_calls():
    client = FakeClient([None])
    rec = run_original.run_item(client, ITEM, "m", "j")
    assert rec["translation"] == "" and rec["translation_was_none"] and rec["pass"] is False
    assert len(client.requests) == 1 and all(r["reply"] is None for r in rec["rules"])


def test_run_item_doomloop_becomes_teapot():
    client = FakeClient(["ab" * 5000, "fail", "fail"])
    assert run_original.run_item(client, ITEM, "m", "j")["translation"] == '"teapot"'


def _status_error(status: int, text: str = "error"):
    import httpx
    import openai

    response = httpx.Response(status, request=httpx.Request("POST", "http://stub/v1/chat/completions"))
    cls = {400: openai.BadRequestError, 401: openai.AuthenticationError, 404: openai.NotFoundError,
           422: openai.UnprocessableEntityError, 429: openai.RateLimitError}.get(status, openai.InternalServerError)
    return cls(text, response=response, body=None)


def test_call_llm_retries_then_fails(monkeypatch):
    monkeypatch.setattr(run_original.time, "sleep", lambda s: None)
    client = FakeClient([RuntimeError("connection reset")] * run_original.MAX_ATTEMPTS)
    with pytest.raises(run_original.CallFailed):
        run_original.call_llm(client, "m", "p")
    client = FakeClient([_status_error(429), _status_error(502), "ok text"])
    assert run_original.call_llm(client, "m", "p") == ("ok text", "m-served")


@pytest.mark.parametrize("status", [400, 422])
def test_call_llm_rejection_is_upstreams_teapot(status):
    client = FakeClient([_status_error(status)])
    assert run_original.call_llm(client, "m", "p") == ("teapot", None)
    assert len(client.requests) == 1


def test_call_llm_key_error_is_not_retried_and_key_is_scrubbed(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret-123456789")
    client = FakeClient([_status_error(401, "Incorrect API key sk-secret-123456789")])
    with pytest.raises(run_original.CallFailed) as err:
        run_original.call_llm(client, "m", "p")
    assert len(client.requests) == 1 and "sk-secret-123456789" not in str(err.value)


def test_run_item_rejected_translation_is_judged():
    client = FakeClient([_status_error(400), "fail", "fail"])
    rec = run_original.run_item(client, ITEM, "m", "j")
    assert rec["translation"] == "teapot" and len(client.requests) == 3


def _main_args(tmp_path, data, ids, model="m"):
    return ["--data", str(data), "--ids", str(ids), "--model", model, "--judge-model", "j",
            "--out", str(tmp_path / "run"), "--rerun-failed"]


def test_main_resume_checks_settings_and_drops_cut_off_line(tmp_path, monkeypatch):
    import hashlib as _h

    data = tmp_path / "v1.json"
    data.write_text("[]")
    monkeypatch.setattr(run_original, "DATA_SHA256", _h.sha256(b"[]").hexdigest())
    monkeypatch.setattr(run_original, "eval_items", lambda recs: [ITEM])
    ids = tmp_path / "ids.txt"
    ids.write_text("7\n")
    run = tmp_path / "run"
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.example/v1")
    monkeypatch.setattr("openai.OpenAI", lambda **kw: FakeClient([_status_error(401)]))
    assert run_original.main([a for a in _main_args(tmp_path, data, ids) if a != "--rerun-failed"]) == 1
    (run / "results.jsonl").write_text('{"id": 7, "transl')  # cut off mid-write
    fake = FakeClient(["Překlad", "pass", "pass"])
    monkeypatch.setattr("openai.OpenAI", lambda **kw: fake)
    assert run_original.main(_main_args(tmp_path, data, ids)) == 0
    recs = [json.loads(x) for x in (run / "results.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["id"] for r in recs] == [7] and recs[0]["translation"] == "Překlad"
    # continuing with another model is refused, and the run's files stay as they were
    (run / "results.jsonl").write_text((run / "results.jsonl").read_text(encoding="utf-8") + '{"id": 9, "cut',
                                       encoding="utf-8")
    before = (run / "results.jsonl").read_bytes(), (run / "settings.json").read_bytes()
    assert run_original.main(_main_args(tmp_path, data, ids, model="other")) == 2
    assert ((run / "results.jsonl").read_bytes(), (run / "settings.json").read_bytes()) == before


def test_main_resume_after_record_without_newline(tmp_path, monkeypatch):
    import hashlib as _h

    item8 = Item(id=8, source_text="s8", source_lang="German", target_lang="Czech", source_instructions=None,
                 rules=("r",), reference="ref")
    data = tmp_path / "v1.json"
    data.write_text("[]")
    monkeypatch.setattr(run_original, "DATA_SHA256", _h.sha256(b"[]").hexdigest())
    monkeypatch.setattr(run_original, "eval_items", lambda recs: [ITEM, item8])
    ids = tmp_path / "ids.txt"
    ids.write_text("7\n8\n")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.example/v1")
    # first attempt, one item at a time: item 7 (a line separator in its translation) is scored,
    # item 8's call is refused (401) and left for --rerun-failed
    first = FakeClient(["a\u2028b", "pass", "pass", _status_error(401)])
    monkeypatch.setattr("openai.OpenAI", lambda **kw: first)
    args = [*_main_args(tmp_path, data, ids), "--workers", "1"]
    assert run_original.main([a for a in args if a != "--rerun-failed"]) == 1
    run = tmp_path / "run"
    # killed after the record but before its newline
    (run / "results.jsonl").write_bytes((run / "results.jsonl").read_bytes().rstrip(b"\n"))
    second = FakeClient(["b", "fail"])
    monkeypatch.setattr("openai.OpenAI", lambda **kw: second)
    assert run_original.main(args) == 0
    recs = [json.loads(x) for x in (run / "results.jsonl").read_bytes().split(b"\n") if x]
    assert [r["id"] for r in recs] == [7, 8] and recs[0]["translation"] == "a\u2028b"


def test_main_resume_drops_record_cut_inside_a_character(tmp_path, monkeypatch):
    import hashlib as _h

    data = tmp_path / "v1.json"
    data.write_text("[]")
    monkeypatch.setattr(run_original, "DATA_SHA256", _h.sha256(b"[]").hexdigest())
    monkeypatch.setattr(run_original, "eval_items", lambda recs: [ITEM])
    ids = tmp_path / "ids.txt"
    ids.write_text("7\n")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.example/v1")
    monkeypatch.setattr("openai.OpenAI", lambda **kw: FakeClient([_status_error(401)]))
    assert run_original.main([a for a in _main_args(tmp_path, data, ids) if a != "--rerun-failed"]) == 1
    run = tmp_path / "run"
    (run / "results.jsonl").write_bytes('{"id": 7, "translation": "Př'.encode()[:-1])  # half of "ř"
    monkeypatch.setattr("openai.OpenAI", lambda **kw: FakeClient(["Překlad", "pass", "pass"]))
    assert run_original.main(_main_args(tmp_path, data, ids)) == 0
    recs = [json.loads(x) for x in (run / "results.jsonl").read_bytes().split(b"\n") if x]
    assert [r["translation"] for r in recs] == ["Překlad"]


def test_main_resume_without_settings_is_refused(tmp_path, monkeypatch):
    import hashlib as _h

    data = tmp_path / "v1.json"
    data.write_text("[]")
    monkeypatch.setattr(run_original, "DATA_SHA256", _h.sha256(b"[]").hexdigest())
    monkeypatch.setattr(run_original, "eval_items", lambda recs: [ITEM])
    ids = tmp_path / "ids.txt"
    ids.write_text("7\n")
    (tmp_path / "run").mkdir()
    (tmp_path / "run" / "results.jsonl").write_text("")
    assert run_original.main(_main_args(tmp_path, data, ids)) == 2


# --- collect_parity: synthetic runs -----------------------------------------

IDS = [1, 2, 3, 4]
RULES = {i: [f"rule {i}a", f"rule {i}b"] for i in IDS}
PROV = {"upstream_commit": UPSTREAM_COMMIT, "model": "gpt-6-luna", "judge_model": "gpt-6-luna",
        "api_base": "https://api.example/v1", "openai_version": "2.43.0"}


def _ids_file(tmp_path: Path) -> Path:
    f = tmp_path / "ids.txt"
    f.write_text("# test ids\n" + "\n".join(map(str, IDS)) + "\n")
    return f


def _rules(i: int, passed: bool, translation: str = "t") -> list[dict]:
    if translation == "":
        return [{"rule": r, "reply": None, "pass": False} for r in RULES[i]]
    return [{"rule": RULES[i][0], "reply": "pass", "pass": True},
            {"rule": RULES[i][1], "reply": "pass" if passed else "fail", "pass": passed}]


def make_original(tmp_path: Path, name: str, passes: dict[int, bool], ids_file: Path, **prov) -> Path:
    d = tmp_path / "original" / name
    d.mkdir(parents=True)
    settings = {**PROV, **prov, "ids_sha256": hashlib.sha256(ids_file.read_bytes()).hexdigest(),
                "data_sha256": "x", "n_items": len(IDS)}
    (d / "settings.json").write_text(json.dumps(settings))
    lines = [json.dumps({"id": i, "translation": "t", "translation_was_none": False, "served_model": "gpt-6-luna-2026",
                         "judge_served_models": ["gpt-6-luna-2026"], "rules": _rules(i, p), "pass": p})
             for i, p in passes.items()]
    (d / "results.jsonl").write_text("\n".join(lines) + "\n")
    return d


def make_job(tmp_path: Path, name: str, passes: dict[int, bool | str], judge_served: str = "gpt-6-luna-2026",
             **meta_over) -> Path:
    """passes: item -> True/False (scored) or "api_failure" (agent failed)."""
    job = tmp_path / "jobs" / name
    job.mkdir(parents=True)
    (job / "result.json").write_text(json.dumps({"id": f"job-{name}", "started_at": f"2026-11-28T00:00:0{len(name) % 10}"}))
    for i, p in passes.items():
        trial = job / f"ltbv1-{i}__abc"
        for sub in ("agent", "verifier", "artifacts/app/output"):
            (trial / sub).mkdir(parents=True)
        meta = {"agent": "ltb-direct@1.0.0", "harbor_version": "0.27.0", "outcome": "ok",
                "served_model": "gpt-6-luna-2026", **PROV, **meta_over}
        meta.pop("judge_model")
        result = {"id": f"trial-{name}-{i}", "task_name": f"last-translation-benchmark/ltbv1__{i}",
                  "task_checksum": f"sum{i}", "exception_info": None, "reward_valid": True}
        if p == "api_failure":
            meta["outcome"] = "api_failure"
            result.update(exception_info={"exception_type": "UnknownApiError"}, reward_valid=False)
        else:
            (trial / "agent" / "translation.txt").write_text("t")
            (trial / "artifacts/app/output/translation.txt").write_text("t")
            rules = [{**r, "served_model": judge_served} for r in _rules(i, p)]
            (trial / "verifier" / "score.json").write_text(json.dumps({
                "id": i, "judge_model": PROV["judge_model"], "judge_api_base": PROV["api_base"],
                "translation": "t", "rules": rules, "reward": 1 if p else 0}))
            result["verifier_result"] = {"rewards": {"reward": 1.0 if p else 0.0}}
        (trial / "agent" / "request_meta.json").write_text(json.dumps(meta))
        (trial / "result.json").write_text(json.dumps(result))
    return job


def _all(v):
    return {i: v[k] for k, i in enumerate(IDS)} if isinstance(v, list) else {i: v for i in IDS}


def test_collect_match(tmp_path):
    ids = _ids_file(tmp_path)
    o = [make_original(tmp_path, "run_1", _all([True, True, False, False]), ids),
         make_original(tmp_path, "run_2", _all([True, False, False, False]), ids)]
    h = [[make_job(tmp_path, "h1", _all([True, True, True, False]))],
         [make_job(tmp_path, "h2", _all([True, True, False, False]))]]
    s = collect.collect(ids, o, h)
    assert s["complete"], s["problems"]
    assert s["original"]["pass_rate_pct_runs"] == [50.0, 25.0] and s["harbor"]["pass_rate_pct_runs"] == [75.0, 50.0]
    assert s["parity_match"] is True


def test_collect_no_overlap(tmp_path):
    ids = _ids_file(tmp_path)
    o = [make_original(tmp_path, f"run_{k}", _all(False), ids) for k in (1, 2)]
    h = [[make_job(tmp_path, f"h{k}", _all(True))] for k in (1, 2)]
    s = collect.collect(ids, o, h)
    assert s["complete"] and s["ranges_overlap"] is False and not s["parity_match"]


def test_collect_retry_job_fills_failed_item(tmp_path):
    ids = _ids_file(tmp_path)
    o = [make_original(tmp_path, f"run_{k}", _all(True), ids) for k in (1, 2)]
    first = make_job(tmp_path, "h1", {**_all(True), 3: "api_failure"})
    retry = make_job(tmp_path, "h1-retry", {3: True})
    s = collect.collect(ids, o, [[first, retry], [make_job(tmp_path, "h2", _all(True))]])
    assert s["complete"], s["problems"]
    assert s["harbor"]["pass_rate_pct_runs"] == [100.0, 100.0]


def test_collect_incomplete_cases(tmp_path):
    ids = _ids_file(tmp_path)
    o = [make_original(tmp_path, "run_1", _all(True), ids),
         make_original(tmp_path, "run_2", {1: True, 2: True, 3: True}, ids)]  # item 4 missing
    h = [[make_job(tmp_path, "h1", _all(True))], [make_job(tmp_path, "h2", _all(True), model="other-model")]]
    s = collect.collect(ids, o, h)
    assert not s["complete"] and not s["parity_match"]
    text = " ".join(s["problems"])
    assert "1 of 4 items not scored" in text and "did not use one and the same" in text


def test_collect_rejects_a_verdict_that_is_not_upstreams_reading(tmp_path):
    ids = _ids_file(tmp_path)
    d = make_original(tmp_path, "run_1", _all(True), ids)
    lines = (d / "results.jsonl").read_text().splitlines()
    rec = json.loads(lines[0])
    rec["rules"][0]["reply"] = "fail"  # still marked pass
    lines[0] = json.dumps(rec)
    (d / "results.jsonl").write_text("\n".join(lines) + "\n")
    with pytest.raises(collect.DataError):
        collect.collect(ids, [d, make_original(tmp_path, "run_2", _all(True), ids)],
                        [[make_job(tmp_path, "h1", _all(True))], [make_job(tmp_path, "h2", _all(True))]])


def test_collect_harbor_answer_file_must_be_the_agent_reply(tmp_path):
    ids = _ids_file(tmp_path)
    o = [make_original(tmp_path, f"run_{k}", _all(True), ids) for k in (1, 2)]
    job = make_job(tmp_path, "h1", _all(True))
    (next(job.glob("ltbv1-2__*")) / "artifacts/app/output/translation.txt").write_text("changed")
    s = collect.collect(ids, o, [[job], [make_job(tmp_path, "h2", _all(True))]])
    assert not s["complete"]
    assert "not the reply the agent recorded" in " ".join(s["problems"])


def test_collect_exit_codes(tmp_path):
    ids = _ids_file(tmp_path)
    o = [str(make_original(tmp_path, f"run_{k}", _all(True), ids)) for k in (1, 2)]
    h = [str(make_job(tmp_path, f"h{k}", _all(True))) for k in (1, 2)]
    assert collect.main(["--ids", str(ids), "--original", *o, "--harbor", *h,
                         "--json", str(tmp_path / "s.json"), "--export-dir", str(tmp_path / "exp")]) == 0
    assert json.loads((tmp_path / "s.json").read_text())["parity_match"] is True
    assert len(list((tmp_path / "exp").glob("result_*_trial*.json"))) == 4
    assert collect.main(["--ids", str(ids), "--original", o[0], "--harbor", h[0]]) == 1


def test_collect_judge_served_model_checked_on_both_sides(tmp_path):
    ids = _ids_file(tmp_path)
    o = [make_original(tmp_path, f"run_{k}", _all(True), ids) for k in (1, 2)]
    h = [[make_job(tmp_path, "h1", _all(True))], [make_job(tmp_path, "h2", _all(True), judge_served="other-judge")]]
    s = collect.collect(ids, o, h)
    assert not s["complete"] and "more than one judge model name" in " ".join(s["problems"])


def test_collect_trial_with_error_needs_harbors_reward(tmp_path):
    ids = _ids_file(tmp_path)
    o = [make_original(tmp_path, f"run_{k}", _all(True), ids) for k in (1, 2)]
    job = make_job(tmp_path, "h1", _all(True))
    res = next(job.glob("ltbv1-3__*")) / "result.json"
    rec = json.loads(res.read_text())
    rec.update(exception_info={"exception_type": "RuntimeError"}, reward_valid=False)
    rec.pop("verifier_result")
    res.write_text(json.dumps(rec))
    s = collect.collect(ids, o, [[job], [make_job(tmp_path, "h2", _all(True))]])
    assert not s["complete"] and "no reward recorded by Harbor" in " ".join(s["problems"])
    rec["verifier_result"] = {"rewards": {"reward": 1.0}}
    res.write_text(json.dumps(rec))
    s = collect.collect(ids, o, [[job], [make_job(tmp_path, "h2b", _all(True))]])
    assert s["complete"] and s["warnings"]


def test_collect_cut_off_last_line_is_unscored(tmp_path):
    ids = _ids_file(tmp_path)
    d = make_original(tmp_path, "run_1", {1: True, 2: True, 3: True}, ids)
    with (d / "results.jsonl").open("a") as fh:
        fh.write('{"id": 4, "tra')
    s = collect.collect(ids, [d, make_original(tmp_path, "run_2", _all(True), ids)],
                        [[make_job(tmp_path, "h1", _all(True))], [make_job(tmp_path, "h2", _all(True))]])
    assert not s["complete"] and "1 of 4 items not scored" in " ".join(s["problems"])


# --- ltb-direct agent --------------------------------------------------------

class FakeEnv:
    def __init__(self):
        self.uploaded = {}

    async def exec(self, cmd, **kw):
        return None

    async def upload_file(self, src, dst):
        self.uploaded[dst] = Path(src).read_bytes()


def _run_agent(tmp_path, monkeypatch, replies):
    import asyncio

    pytest.importorskip("harbor")
    from harbor.models.agent.context import AgentContext

    from last_translation.adapter import instruction_text
    from last_translation.parity_agent import LTBDirectAgent

    pytest.importorskip("litellm")  # Harbor imports it lazily; load it before openai.OpenAI is replaced
    fake = FakeClient(replies)
    monkeypatch.setattr("openai.OpenAI", lambda **kw: fake)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-agent-secret-0001")
    agent = LTBDirectAgent(logs_dir=tmp_path / "agent", model_name="openai/gpt-6-luna")
    env = FakeEnv()
    err = None
    try:
        asyncio.run(agent.run(instruction_text(ITEM), env, AgentContext()))
    except Exception as exc:  # noqa: BLE001
        err = exc
    meta = json.loads((tmp_path / "agent" / "request_meta.json").read_text())
    return fake, env, meta, err


def test_agent_sends_upstream_request_and_uploads_reply(tmp_path, monkeypatch):
    fake, env, meta, err = _run_agent(tmp_path, monkeypatch, ["Překlad"])
    assert err is None and meta["outcome"] == "ok" and meta["served_model"] == "gpt-6-luna-served"
    assert fake.requests == [{"model": "gpt-6-luna", "seed": 0, "messages": [
        {"role": "user", "content": "Translate the following text from German to Czech. "
                                    "Output only the translation and nothing else:\nsrc"}]}]
    assert env.uploaded["/app/output/translation.txt"] == "Překlad".encode()


def test_agent_rejected_request_writes_teapot(tmp_path, monkeypatch):
    _, env, meta, err = _run_agent(tmp_path, monkeypatch, [_status_error(400)])
    assert err is None and meta["outcome"] == "ok" and meta["rejected_status"] == 400
    assert env.uploaded["/app/output/translation.txt"] == b"teapot"


def test_agent_outage_is_an_invalid_trial_without_the_key(tmp_path, monkeypatch):
    from harbor.models.trial.error_policy import policy_for

    _, env, meta, err = _run_agent(tmp_path, monkeypatch, [_status_error(503, "upstream down sk-agent-secret-0001")])
    assert err is not None and not policy_for(type(err).__name__).has_valid_reward
    assert meta["outcome"] == "api_failure" and env.uploaded == {}
    assert "sk-agent-secret-0001" not in json.dumps(meta) and "sk-agent-secret-0001" not in str(err)


def test_collect_reads_records_with_line_separators(tmp_path):
    ids = _ids_file(tmp_path)
    d = make_original(tmp_path, "run_1", _all(True), ids)
    lines = (d / "results.jsonl").read_text().split("\n")
    rec = json.loads(lines[0])
    rec["translation"] = "t\u2028more"
    lines[0] = json.dumps(rec, ensure_ascii=False)
    (d / "results.jsonl").write_text("\n".join(lines), encoding="utf-8")
    s = collect.collect(ids, [d, make_original(tmp_path, "run_2", _all(True), ids)],
                        [[make_job(tmp_path, "h1", _all(True))], [make_job(tmp_path, "h2", _all(True))]])
    assert s["complete"], s["problems"]


def test_agent_none_reply_is_an_empty_translation(tmp_path, monkeypatch):
    _, env, meta, err = _run_agent(tmp_path, monkeypatch, [None])
    assert err is None and meta["reply_was_none"] is True
    assert env.uploaded["/app/output/translation.txt"] == b""


@pytest.mark.parametrize("status", [401, 404])
def test_agent_key_or_model_error_is_not_scored(tmp_path, monkeypatch, status):
    from harbor.models.trial.error_policy import policy_for

    _, env, meta, err = _run_agent(tmp_path, monkeypatch, [_status_error(status)])
    assert err is not None and not policy_for(type(err).__name__).has_valid_reward
    assert meta["outcome"] == "api_failure" and meta["status"] == status and env.uploaded == {}


def test_collect_record_cut_inside_a_character_is_unscored(tmp_path):
    ids = _ids_file(tmp_path)
    d = make_original(tmp_path, "run_1", {1: True, 2: True, 3: True}, ids)
    with (d / "results.jsonl").open("ab") as fh:
        fh.write('{"id": 4, "translation": "ř'.encode()[:-1])
    s = collect.collect(ids, [d, make_original(tmp_path, "run_2", _all(True), ids)],
                        [[make_job(tmp_path, "h1", _all(True))], [make_job(tmp_path, "h2", _all(True))]])
    assert not s["complete"] and "1 of 4 items not scored" in " ".join(s["problems"])
