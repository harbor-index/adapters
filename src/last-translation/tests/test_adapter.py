"""Adapter tests: upstream copies, prompts, splits, generated task files, verifier."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
from pathlib import Path

import pytest

from last_translation import adapter, upstream
from last_translation.adapter import Item

ROOT = Path(__file__).resolve().parents[1]
JUDGE = ROOT / "src" / "last_translation" / "task-template" / "tests" / "judge.py"
COPIED = ("verify_prompt", "parse_verdict", "is_doomlooped_entropy", "postprocess_reply", "client_reply",
          "upstream_reply")


def _data_path() -> Path | None:
    env = os.environ.get("LTB_DATA_PATH")
    cached = Path.home() / ".cache" / "harbor-last-translation" / upstream.HF_REVISION / "v1.json"
    for p in (Path(env) if env else None, cached):
        if p and p.is_file():
            return p
    return None


@pytest.fixture(scope="module")
def items() -> list[Item]:
    path = _data_path()
    if path is None:
        pytest.skip("set LTB_DATA_PATH to a copy of data/v1.json (or run the adapter once to cache it)")
    return adapter.eval_items(adapter.load_data(path))


def _load_judge():
    spec = importlib.util.spec_from_file_location("ltb_judge", JUDGE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _functions(path: Path) -> dict[str, str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {n.name: ast.dump(n) for n in tree.body if isinstance(n, ast.FunctionDef)}


# --- upstream copies ---------------------------------------------------------

def test_judge_carries_identical_copies_of_upstream_functions():
    up = _functions(ROOT / "src" / "last_translation" / "upstream.py")
    judge = _functions(JUDGE)
    for name in COPIED:
        assert judge[name] == up[name], name
    assert judge["clean_base_url"] == _functions(ROOT / "src" / "last_translation" / "adapter.py")["clean_base_url"]
    judge_mod = _load_judge()
    assert judge_mod.UPSTREAM_COMMIT == upstream.UPSTREAM_COMMIT
    assert (judge_mod.REJECTED_REPLY, judge_mod.REJECTED_STATUS) == (upstream.REJECTED_REPLY, upstream.REJECTED_STATUS)


def test_translation_prompt_matches_upstream_text():
    # server/services.py translate_openrouter, text-only branch, at the pinned commit
    assert upstream.translation_prompt("Hallo", "German", "English") == (
        "Translate the following text from German to English. Output only the translation and nothing else:\nHallo"
    )
    assert upstream.translation_prompt("Hallo", "German", "English", "keep it formal") == (
        "Translate the following text from German to English. Output only the translation and nothing else:\nHallo"
        '\nAdditional instructions for this translation are: "keep it formal"'
    )
    assert upstream.translation_prompt("x", "a", "b", "") == upstream.translation_prompt("x", "a", "b")


def test_verify_prompt_matches_upstream_text():
    # server/utils.py get_prompt_verify, no source media
    assert upstream.verify_prompt("SRC", "TR", "RULE") == (
        "Your goal is to verify whether a translation fulfills a criterion.\n\nCriterion: RULE\n\nInput: SRC\n\n"
        "Translation to verify: TR\n\nOutput only pass or fail and nothing else."
    )


@pytest.mark.parametrize("reply,verdict", [
    ("pass", True), ("Pass.", True), ("**PASS**", True), ("fail", False), ("FAIL!", False),
    ("The translation does not pass. fail", False),  # last token first
    ("It would fail, but overall: pass", True),
    ("passes", True),  # substring of the last token, as upstream
    ("fail\n\nexplanation", False),
    ("I cannot tell", False), ("", False), (None, False),
    ("Verdict: failed", False),
])
def test_parse_verdict(reply, verdict):
    assert upstream.parse_verdict(reply) is verdict


def test_doomloop_rule():
    assert upstream.postprocess_reply("na" * 5000) == '"teapot"'
    assert upstream.postprocess_reply("") == '"teapot"'
    text = "Der schnelle braune Fuchs springt über den faulen Hund."
    assert upstream.postprocess_reply(text) == text


def test_client_reply_rules():
    # scripts/utils.py: "our " 1,000 or more times -> "teapot"; server rule first
    varied = " ".join(f"our {i}" for i in range(1000))
    assert upstream.upstream_reply(varied) == "teapot"
    assert upstream.upstream_reply(" ".join(f"our {i}" for i in range(999))).startswith("our 0")
    assert upstream.upstream_reply("") == '"teapot"'
    assert upstream.upstream_reply(None) is None
    assert upstream.parse_verdict(upstream.REJECTED_REPLY) is False


def test_scrub_removes_key_and_tokens(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "abcd1234efgh5678")
    out = adapter.scrub("401: key abcd1234efgh5678 rejected; Received API Key = sk-proj-AbCdEf123456")
    assert "abcd1234efgh5678" not in out and "AbCdEf123456" not in out


def test_clean_base_url_drops_credentials_and_query():
    assert adapter.clean_base_url("https://user:secret@api.example.com:8443/v1/?key=abc") == "https://api.example.com:8443/v1"
    assert adapter.clean_base_url(None) == "https://api.openai.com/v1"


def test_read_id_list(tmp_path):
    f = tmp_path / "ids.txt"
    f.write_text("# header\n12\n\n7  # note\n")
    assert adapter.read_id_list(f) == [12, 7]
    f.write_text("1\n1\n")
    with pytest.raises(ValueError):
        adapter.read_id_list(f)


# --- data and splits ---------------------------------------------------------

def test_eval_items(items):
    assert len(items) == 911
    assert all(it.rules and it.reference for it in items)
    assert [it.id for it in items] == sorted(it.id for it in items)


def test_splits_are_fixed_and_match_the_id_lists(items):
    parity = adapter.select(items, "parity")
    sanity = adapter.select(items, "sanity")
    assert adapter.ID_LISTS == {"parity": ROOT / "parity" / "parity_ids.txt", "sanity": ROOT / "parity" / "sanity_ids.txt"}
    assert [it.id for it in parity] == adapter.read_id_list(ROOT / "parity" / "parity_ids.txt")
    assert [it.id for it in sanity] == adapter.read_id_list(ROOT / "parity" / "sanity_ids.txt")
    # how the lists were drawn: from all eval items, the excluded ones then left out
    drawn = adapter.stratified_sample(items, adapter.PARITY_SIZE)
    assert parity == [it for it in drawn if it.id not in adapter.EXCLUDED_IDS]
    assert sanity == adapter.stratified_sample(items, adapter.SANITY_SIZE, seed=adapter.SAMPLE_SEED + 1)
    assert len(drawn) == adapter.PARITY_SIZE and len(parity) == 69 and len(sanity) == adapter.SANITY_SIZE
    pairs = {it.pair for it in items}
    if len(pairs) <= adapter.PARITY_SIZE:
        assert {it.pair for it in drawn} == pairs  # every language pair at least once
    assert adapter.select(items, "parity") == parity  # deterministic


def test_full_split_is_every_item_but_the_excluded_ones(items):
    full = adapter.select(items, "full")
    assert adapter.EXCLUDED_IDS == {378, 3999, 4220, 4465} <= {it.id for it in items}
    assert full == [it for it in items if it.id not in adapter.EXCLUDED_IDS] and len(full) == 907
    assert {it.pair for it in full} == {it.pair for it in items}  # no language pair is lost


def test_an_excluded_item_cannot_be_generated(items, tmp_path):
    with pytest.raises(ValueError, match="excluded from this adapter"):
        adapter.generate(tmp_path, data_path=_data_path(), task_ids=["378"])
    assert not list(tmp_path.iterdir())


def test_overwrite_removes_excluded_tasks_of_an_earlier_version(items, tmp_path):
    (tmp_path / "ltbv1-378").mkdir()
    with pytest.raises(ValueError, match="holds excluded tasks"):
        adapter.generate(tmp_path, split="sanity", data_path=_data_path())
    adapter.generate(tmp_path, split="sanity", data_path=_data_path(), overwrite=True)
    assert len(list(tmp_path.iterdir())) == adapter.SANITY_SIZE and not (tmp_path / "ltbv1-378").exists()


def test_the_adapter_class_writes_the_same_tasks_as_generate(items, tmp_path):
    by_class = adapter.LastTranslationAdapter(tmp_path / "a", split="sanity", data_path=_data_path()).run()
    by_function = adapter.generate(tmp_path / "b", split="sanity", data_path=_data_path())
    assert [p.name for p in by_class] == [p.name for p in by_function] and len(by_class) == adapter.SANITY_SIZE
    for a, b in zip(by_class, by_function):
        files = sorted(f.relative_to(a) for f in a.rglob("*") if f.is_file())
        assert files == sorted(f.relative_to(b) for f in b.rglob("*") if f.is_file())
        assert all((a / f).read_bytes() == (b / f).read_bytes() for f in files)


# --- generated task ----------------------------------------------------------

ITEM = Item(id=42, source_text='Er sagte: "Hallo".', source_lang="German", target_lang="Czech",
            source_instructions="informal", rules=("Uses 'ty'.", "Keeps the quotes."), reference="Řekl: „Ahoj“.")


def test_write_task(tmp_path):
    task = adapter.write_task(ITEM, tmp_path)
    assert task.name == "ltbv1-42"
    toml = (task / "task.toml").read_text()
    assert 'name = "last-translation-benchmark/ltbv1__42"' in toml
    assert "{" + "task_name}" not in toml and 'source_lang = "German"' in toml
    import tomllib
    parsed = tomllib.loads(toml)
    assert parsed["agent"]["network_mode"] == "no-network"
    assert parsed["verifier"]["environment_mode"] == "separate"
    instr = (task / "instruction.md").read_text()
    assert instr.startswith(upstream.translation_prompt(ITEM.source_text, "German", "Czech", "informal"))
    assert adapter.OUTPUT_PATH in instr and adapter.ANSWER_HEADING in instr
    assert instr.endswith("Only that file is graded.\n")
    assert (task / "solution" / "reference.txt").read_text() == ITEM.reference
    item = json.loads((task / "tests" / "item.json").read_text())
    assert item["verification_rules"] == list(ITEM.rules) and "reference" not in json.dumps(item)
    assert os.access(task / "solution" / "solve.sh", os.X_OK) and os.access(task / "tests" / "test.sh", os.X_OK)
    adapter.check_task_ids([task])


# --- verifier ----------------------------------------------------------------

def _run_judge(tmp_path, translation: str | None, replies, monkeypatch):
    judge = _load_judge()
    (tmp_path / "item.json").write_text(json.dumps({
        "id": 42, "source_text": ITEM.source_text, "source_lang": "German", "target_lang": "Czech",
        "verification_rules": list(ITEM.rules)}))
    tr = tmp_path / "translation.txt"
    if translation is not None:
        tr.write_text(translation, encoding="utf-8")
    calls = []

    def fake(prompt, model, base_url, api_key):
        calls.append(prompt)
        r = replies[len(calls) - 1]
        if r == "UNAVAILABLE":
            raise judge.JudgeUnavailable("judge down")
        return r, "judge-served", None, None

    monkeypatch.setattr(judge, "call_judge", fake)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("LTB_JUDGE_MODEL", "judge-m")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://proxy.example/v1/")
    code = judge.main(["--translation", str(tr), "--item", str(tmp_path / "item.json"),
                       "--report", str(tmp_path / "score.json"), "--reward", str(tmp_path / "reward.txt")])
    return code, calls, judge


def test_judge_all_pass(tmp_path, monkeypatch):
    code, calls, _ = _run_judge(tmp_path, "Řekl: „Ahoj“.\n", ["pass", "Pass."], monkeypatch)
    assert code == 0 and (tmp_path / "reward.txt").read_text() == "1"
    assert calls[0] == upstream.verify_prompt(ITEM.source_text, "Řekl: „Ahoj“.", ITEM.rules[0])
    report = json.loads((tmp_path / "score.json").read_text())
    assert report["translation"] == "Řekl: „Ahoj“." and report["judge_api_base"] == "https://proxy.example/v1"
    assert report["rules_passed"] == 2


def test_judge_one_rule_fails(tmp_path, monkeypatch):
    code, _, _ = _run_judge(tmp_path, "x", ["pass", "fail"], monkeypatch)
    assert code == 0 and (tmp_path / "reward.txt").read_text() == "0"


@pytest.mark.parametrize("translation", [None, "", "\n"])
def test_judge_empty_translation_fails_without_calls(tmp_path, monkeypatch, translation):
    code, calls, _ = _run_judge(tmp_path, translation, [], monkeypatch)
    assert code == 0 and calls == [] and (tmp_path / "reward.txt").read_text() == "0"


def test_judge_unreachable_writes_no_reward(tmp_path, monkeypatch):
    code, _, _ = _run_judge(tmp_path, "x", ["pass", "UNAVAILABLE"], monkeypatch)
    assert code == 2 and not (tmp_path / "reward.txt").exists()


# --- verifier HTTP path against a local stub server ---------------------------

class _Stub:
    """A local chat-completions endpoint answering from a script of (status, body) pairs."""

    def __init__(self, script):
        import http.server
        import threading

        self.script, self.requests = list(script), []
        stub = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                stub.requests.append((self.headers.get("Authorization"), json.loads(self.rfile.read(n))))
                status, body = stub.script.pop(0)
                cut = isinstance(body, tuple)  # ("cut", bytes): the body stops before its announced length
                data = body[1] if cut else body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data) + (1000 if cut else 0)))
                self.end_headers()
                self.wfile.write(data)
                if cut:
                    self.close_connection = True

            def log_message(self, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def close(self):
        self.server.shutdown()


def _ok(content, model="judge-served"):
    return 200, {"id": "x", "model": model, "choices": [{"index": 0, "message": {"role": "assistant", "content": content}}]}


@pytest.fixture
def judge_mod(monkeypatch):
    mod = _load_judge()
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    return mod


def test_call_judge_request_and_reply(judge_mod):
    stub = _Stub([_ok("Pass.")])
    try:
        reply, served, rejected, error = judge_mod.call_judge("PROMPT", "judge-m", stub.url + "/", "k-123")
    finally:
        stub.close()
    assert (reply, served, rejected, error) == ("Pass.", "judge-served", None, None)
    auth, body = stub.requests[0]
    assert auth == "Bearer k-123"
    assert body == {"model": "judge-m", "messages": [{"role": "user", "content": "PROMPT"}], "seed": 0}


def test_call_judge_retries_outages_and_malformed_replies(judge_mod):
    stub = _Stub([(429, {"error": "slow down"}), (503, {}), (200, {"choices": []}), (200, b"not json"), _ok("fail")])
    try:
        assert judge_mod.call_judge("P", "m", stub.url, "k")[0] == "fail"
    finally:
        stub.close()
    assert len(stub.requests) == 5


@pytest.mark.parametrize("status", [400, 422])
def test_call_judge_rejection_is_upstreams_teapot(judge_mod, status):
    stub = _Stub([(status, {"error": "bad request"})])
    try:
        reply, _, rejected, error = judge_mod.call_judge("P", "m", stub.url, "k")
    finally:
        stub.close()
    assert (reply, rejected) == ("teapot", status) and upstream.parse_verdict(reply) is False
    assert error == {"message": "bad request"}


def test_rejection_error_keeps_the_kind_and_never_a_key(judge_mod):
    """A wrong judge setting and a request the endpoint will not judge can be told apart afterwards."""
    key = "k-secret-999"
    body = {"error": {"message": f"Unsupported parameter: 'seed' (key {key}, sk-proj-AbCdEf123456)" + " and more" * 40,
                      "type": "invalid_request_error", "param": "seed", "code": 400, "metadata": {"raw": key}}}
    stub = _Stub([(400, body), (422, b"not json"), (400, {"error": {"message": True}})])
    try:
        first = judge_mod.call_judge("P", "m", stub.url, key)
        second = judge_mod.call_judge("P", "m", stub.url, key)
        third = judge_mod.call_judge("P", "m", stub.url, key)
    finally:
        stub.close()
    assert first[:3] == ("teapot", None, 400)
    assert first[3]["type"] == "invalid_request_error" and first[3]["param"] == "seed" and first[3]["code"] == "400"
    assert first[3]["message"].startswith("Unsupported parameter: 'seed'") and len(first[3]["message"]) == 200
    assert key not in json.dumps(first[3]) and "AbCdEf" not in json.dumps(first[3]) and "metadata" not in first[3]
    assert second == ("teapot", None, 422, None) and third == ("teapot", None, 400, None)
    for raw in (b"", b"[1]", b'"text"', b"[" * 200_000):
        assert judge_mod.rejection_error(raw, key) is None


def test_rejection_error_keeps_the_providers_reason_from_the_metadata(judge_mod):
    """OpenRouter's own message is the same for every provider rejection; the reason is in error.metadata."""
    key = "sk-or-v1-0123456789abcdef0123456789abcdef"
    def body(raw):
        return {"error": {"code": 400, "message": "Provider returned error",
                          "metadata": {"provider_name": "Google", "raw": raw, "other": key}}}
    seed = judge_mod.rejection_error(json.dumps(body('{"error": "Unsupported parameter: seed"}')).encode(), key)
    blocked = judge_mod.rejection_error(json.dumps(body({"error": {"status": "content blocked " + key.upper()}})).encode(), key)
    assert seed == {"code": "400", "message": "Provider returned error", "provider_name": "Google",
                    "raw": '{"error": "Unsupported parameter: seed"}'}
    assert blocked["raw"].startswith('{"error": {"status": "content blocked [redacted]') and seed != blocked
    for text in (json.dumps(seed), json.dumps(blocked)):
        assert key.lower() not in text.lower() and "other" not in text


def test_without_key_removes_the_key_in_any_case_and_its_pieces(judge_mod):
    key = "Zq7-Lm2_Xp9Rt4Vb"  # 16 characters, not shaped like a token
    for leaked in (key, key.upper(), key.lower(), key[:13], key[2:], "x" + key + "y"):
        out = judge_mod.without_key(f"bad key {leaked} given", key)
        assert leaked.lower() not in out.lower() and "[redacted]" in out, out
    assert judge_mod.without_key("Unsupported parameter: 'seed'", key) == "Unsupported parameter: 'seed'"
    assert judge_mod.without_key("no key", "") == "no key"


def test_call_judge_counts_a_cut_off_error_body_as_a_rejection(judge_mod):
    stub = _Stub([(400, ("cut", b'{"error": {"message": "Unsupp'))])
    try:
        assert judge_mod.call_judge("P", "m", stub.url, "k") == ("teapot", None, 400, None)
    finally:
        stub.close()


@pytest.mark.parametrize("script", [[(401, {"error": "bad key"})], [(500, {})] * 6])
def test_call_judge_gives_up(judge_mod, script):
    stub = _Stub(script)
    try:
        with pytest.raises(judge_mod.JudgeUnavailable):
            judge_mod.call_judge("P", "m", stub.url, "k")
    finally:
        stub.close()
    assert len(stub.requests) == len(script)


def test_judge_main_records_served_model_and_never_the_key(tmp_path, monkeypatch, judge_mod):
    stub = _Stub([_ok("pass"), (400, {"error": "key k-secret-999 rejected"})])
    (tmp_path / "item.json").write_text(json.dumps({
        "id": 42, "source_text": "s", "source_lang": "German", "target_lang": "Czech", "verification_rules": ["a", "b"]}))
    (tmp_path / "t.txt").write_text("x")
    monkeypatch.setenv("OPENAI_API_KEY", "k-secret-999")
    monkeypatch.setenv("LTB_JUDGE_MODEL", "judge-m")
    monkeypatch.setenv("OPENAI_BASE_URL", stub.url)
    try:
        code = judge_mod.main(["--translation", str(tmp_path / "t.txt"), "--item", str(tmp_path / "item.json"),
                               "--report", str(tmp_path / "score.json"), "--reward", str(tmp_path / "reward.txt")])
    finally:
        stub.close()
    report = (tmp_path / "score.json").read_text()
    assert code == 0 and (tmp_path / "reward.txt").read_text() == "0"
    assert "k-secret-999" not in report
    rules = json.loads(report)["rules"]
    assert rules[0]["served_model"] == "judge-served" and rules[1]["rejected_status"] == 400
    assert rules[0]["rejected_error"] is None and rules[1]["rejected_error"] == {"message": "key [redacted] rejected"}


def test_request_timeout_is_the_same_everywhere():
    judge = _load_judge()
    assert judge.TIMEOUT_SEC == adapter.REQUEST_TIMEOUT_SEC and judge.MAX_ATTEMPTS == adapter.JUDGE_ATTEMPTS


def test_verifier_time_limit_covers_every_rule(tmp_path):
    import tomllib

    task = adapter.write_task(ITEM, tmp_path)
    limit = tomllib.loads((task / "task.toml").read_text())["verifier"]["timeout_sec"]
    worst_per_rule = adapter.JUDGE_ATTEMPTS * adapter.REQUEST_TIMEOUT_SEC + sum(min(60, 2**a) for a in range(6))
    assert limit > len(ITEM.rules) * worst_per_rule


@pytest.mark.parametrize("value", [None, "", "  "])
def test_judge_without_a_model_name_writes_no_reward(tmp_path, monkeypatch, value):
    """No silent default judge: an unset or empty LTB_JUDGE_MODEL is a verifier error, even for an empty answer."""
    _run_judge(tmp_path, "x", ["pass", "pass"], monkeypatch)
    for name in ("score.json", "reward.txt"):
        (tmp_path / name).unlink()
    if value is None:
        monkeypatch.delenv("LTB_JUDGE_MODEL")
    else:
        monkeypatch.setenv("LTB_JUDGE_MODEL", value)
    for answer in ("x", ""):
        (tmp_path / "translation.txt").write_text(answer)
        code = _load_judge().main(["--translation", str(tmp_path / "translation.txt"), "--item", str(tmp_path / "item.json"),
                                   "--report", str(tmp_path / "score.json"), "--reward", str(tmp_path / "reward.txt")])
        assert code == 2 and not (tmp_path / "reward.txt").exists() and not (tmp_path / "score.json").exists()
    template = (ROOT / "src" / "last_translation" / "task-template" / "task.toml").read_text()
    assert 'LTB_JUDGE_MODEL = "${LTB_JUDGE_MODEL}"' in template  # Harbor refuses to start when it is unset


def test_id_list_must_exist_and_hold_ids(tmp_path):
    with pytest.raises(FileNotFoundError, match="id list not found"):
        adapter.read_id_list(tmp_path / "parity_ids.txt")
    (tmp_path / "ids.txt").write_text("# nothing\n\n")
    with pytest.raises(ValueError, match="no item ids"):
        adapter.read_id_list(tmp_path / "ids.txt")


def test_judge_keeps_line_endings_as_written(tmp_path, monkeypatch):
    _, calls, _ = _run_judge(tmp_path, None, ["pass", "pass"], monkeypatch)  # no file: 0 calls
    assert calls == []
    (tmp_path / "translation.txt").write_bytes("řádek 1\r\nřádek 2\r\n".encode())
    judge = _load_judge()
    seen = []
    monkeypatch.setattr(judge, "call_judge", lambda p, *a: (seen.append(p), ("pass", "m", None, None))[1])
    judge.main(["--translation", str(tmp_path / "translation.txt"), "--item", str(tmp_path / "item.json"),
                "--report", str(tmp_path / "score.json"), "--reward", str(tmp_path / "reward.txt")])
    assert json.loads((tmp_path / "score.json").read_text())["translation"] == "řádek 1\r\nřádek 2\r"
    assert seen[0] == upstream.verify_prompt(ITEM.source_text, "řádek 1\r\nřádek 2\r", ITEM.rules[0])


def test_write_task_leaves_out_compiled_python_files(tmp_path):
    cache = adapter.TEMPLATE_DIR / "tests" / "__pycache__"
    made = not cache.exists()
    cache.mkdir(exist_ok=True)
    marker = cache / "judge.test-marker.pyc"
    marker.write_bytes(b"x")
    try:
        task_dir = adapter.write_task(ITEM, tmp_path)
    finally:
        marker.unlink()
        if made:
            cache.rmdir()
    assert not list(task_dir.rglob("__pycache__"))
    assert not list(task_dir.rglob("*.pyc"))
