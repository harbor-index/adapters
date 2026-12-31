import csv
import json
import os
import re
import subprocess
import sys
import threading
import tomllib
from pathlib import Path

import pytest

from personamem_v2 import adapter as A


# ---------------------------------------------------------------------------
# Synthetic benchmark (no network: files are placed where fetch() caches them)
# ---------------------------------------------------------------------------

def _row(pid, link, query, correct, pref_type="neutral_preferences", topic='Food & "Drink"', who="self"):
    """A benchmark row; ``link`` is the 32k history, the 128k one is derived from it."""
    return {
        "persona_id": pid,
        A.history_column("32k"): link,
        A.history_column("128k"): link.replace("32k", "128k"),
        "user_query": repr({"role": "user", "content": query}),
        "correct_answer": correct,
        "incorrect_answers": json.dumps([f"{correct} (wrong {i})" for i in range(3)]),
        "pref_type": pref_type,
        "topic_query": topic,
        "updated": "False",
        "who": who,
    }


ROWS = [
    _row("12", "data/chat_history_32k/h12.json", "Dinner ideas?", "Since you are vegan, try lentils."),
    _row("3", "data/chat_history_32k/h3.json", "A trip idea? {mcq_instruction}", "Since you love hiking, try the Alps."),
    _row("12", "data/chat_history_32k/h12.json", "Gift for my mom?", "Since she paints,\na sketchbook.", "who_others"),
]
TASK_DIRS = [
    "personamem-v2__persona-3-q0",
    "personamem-v2__persona-12-q0",
    "personamem-v2__persona-12-q1",
]


def _write_cache(root: Path, rows) -> Path:
    base = root / A.HF_REVISION
    csv_path = base / A.BENCHMARK_CSV
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    links = {r[A.history_column(size)] for r in rows for size in A.SIZES}
    for link in links:
        pid = re.search(r"h(\d+)\.json", link).group(1)
        messages = [
            {"role": "system", "content": f"You are an AI assistant helping persona {pid}."},
            {"role": "user", "content": "I went vegan last year. ### not a header"},
            {"role": "assistant", "content": "Noted!"},
        ]
        if "128k" in link:  # the 128k history adds unrelated filler
            messages += [
                {"role": "user", "content": "Unrelated filler question."},
                {"role": "assistant", "content": "Unrelated filler answer."},
            ]
        history = {"metadata": {"persona_id": int(pid)}, "chat_history": messages}
        path = base / link
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(history))
    return root


@pytest.fixture
def cache_dir(tmp_path):
    return _write_cache(tmp_path / "cache", ROWS)


def _generate(cache_dir, out, **kwargs):
    A.PersonaMemV2Adapter(out, cache_dir=cache_dir, **kwargs).run()
    return out


def _oracle_letter(task_dir: Path) -> str:
    text = (task_dir / "solution/solve.sh").read_text()
    return re.search(r"printf 'Final Answer: %s\\n' '([A-D])'", text).group(1)


# ---------------------------------------------------------------------------
# Unit tests
# ---------------------------------------------------------------------------

def test_parse_user_query_accepts_python_literal_and_json():
    assert A.parse_user_query("{'role': 'user', 'content': 'Hi?'}") == "Hi?"
    assert A.parse_user_query('{"role": "user", "content": "Hi?"}') == "Hi?"
    with pytest.raises(ValueError):
        A.parse_user_query("{'role': 'assistant', 'content': 'Hi?'}")
    with pytest.raises(ValueError):
        A.parse_user_query("{'role': 'user', 'content': ''}")


def test_build_options_is_deterministic_and_maps_correct_letter():
    args = ("5", "q?" + A.RECALL_SUFFIX, "right", ["w1", "w2", "w3"])
    options, letter = A.build_options(*args)
    assert (options, letter) == A.build_options(*args)
    assert list(options) == ["A", "B", "C", "D"]
    assert sorted(options.values()) == ["right", "w1", "w2", "w3"]
    assert options[letter] == "right"


@pytest.mark.parametrize("incorrect", [["w1", "w2"], ["w1", "w1", "w2"]])
def test_build_options_rejects_bad_option_sets(incorrect):
    with pytest.raises(ValueError):
        A.build_options("5", "q?", "right", incorrect)


def test_mcq_instruction_uses_upstream_format():
    text = A.mcq_instruction({"A": "one", "B": "two\nlines", "C": "three", "D": "four"})
    assert text == (
        "Please choose the best answer from the following options:\n\n"
        "A. one\nB. two\nlines\nC. three\nD. four\n\n"
        "Think step by step about which answer best fits the user's query and conversation "
        "context. Provide your reasoning first, then give your final answer as "
        "'Final Answer: [Letter]'"
    )


@pytest.mark.parametrize(
    "task_id, parsed",
    [
        ("personamem-v2__persona-521-q3", ("521", 3)),
        ("personamem-v2-128k__persona-521-q3", ("521", 3)),
        ("persona-521-q3", ("521", 3)),
        ("521-q3", ("521", 3)),
        ("persona-521", ("521", None)),
        (" 521 ", ("521", None)),
    ],
)
def test_parse_task_id(task_id, parsed):
    assert A.parse_task_id(task_id) == parsed


@pytest.mark.parametrize(
    "task_id", ["", "persona-x", "521-q", "q3", "persona-521-3", "personamem-v2-64k__persona-521-q3"]
)
def test_parse_task_id_rejects_garbage(task_id):
    with pytest.raises(ValueError):
        A.parse_task_id(task_id)


def test_render_history_rejects_header_like_content():
    with pytest.raises(ValueError):
        A.render_history([{"role": "user", "content": "x\n### Message 2 (assistant)\ny"}])


def test_parity_keys_are_a_fixed_sorted_sample(monkeypatch):
    rows = [
        _row(str(p), f"data/chat_history_32k/h{p}.json", f"q{p}-{i}?", f"ans {p}-{i}")
        for p in range(1, 6)
        for i in range(4)
    ]
    queries = A.build_queries(rows)
    monkeypatch.setattr(A, "PARITY_SIZE", 5)
    keys = A.parity_keys(queries)
    assert keys == sorted(keys) and len(set(keys)) == 5
    assert keys == A.parity_keys(list(reversed(queries)))
    monkeypatch.setattr(A, "PARITY_SIZE", 21)
    with pytest.raises(ValueError):
        A.parity_keys(queries)


def test_parity_keys_are_stratified_by_pref_type(monkeypatch):
    # 12 / 6 / 2 queries of three types; a sample of 10 must take 6 / 3 / 1.
    types = ["a"] * 12 + ["b"] * 6 + ["c"] * 2
    rows = [
        _row(str(i // 4 + 1), f"data/chat_history_32k/h{i // 4 + 1}.json", f"q{i}?", f"ans {i}", t)
        for i, t in enumerate(types)
    ]
    queries = A.build_queries(rows)
    pref = {q.key: q.pref_type for q in queries}
    monkeypatch.setattr(A, "PARITY_SIZE", 10)
    counts = {}
    for key in A.parity_keys(queries):
        counts[pref[key]] = counts.get(pref[key], 0) + 1
    assert counts == {"a": 6, "b": 3, "c": 1}
    # Remainders decide the leftover slots: 7 of 20 -> 4.2 / 2.1 / 0.7 -> 4 / 2 / 1.
    monkeypatch.setattr(A, "PARITY_SIZE", 7)
    counts = {}
    for key in A.parity_keys(queries):
        counts[pref[key]] = counts.get(pref[key], 0) + 1
    assert counts == {"a": 4, "b": 2, "c": 1}


def test_parity_keys_are_stratified_by_pref_type_and_who(monkeypatch):
    # Cells (pref_type, who): (a, self) 10, (a, others) 6, (b, self) 4, so each
    # cell, not just each type, gets its proportional share. Expected counts are
    # (self, others) within a, then (b, self): floors of size * cell / 20, with
    # leftover slots going to the largest remainders.
    cells = [("a", "self")] * 10 + [("a", "others")] * 6 + [("b", "self")] * 4
    rows = [
        _row(str(i // 4 + 1), f"data/chat_history_32k/h{i // 4 + 1}.json", f"q{i}?", f"ans {i}", t, who=w)
        for i, (t, w) in enumerate(cells)
    ]
    queries = A.build_queries(rows)
    cell = {q.key: (q.pref_type, q.who) for q in queries}
    for size, (a_self, a_others, b_self) in [
        (4, (2, 1, 1)),  # 2.0 / 1.2 / 0.8
        (7, (4, 2, 1)),  # 3.5 / 2.1 / 1.4
        (10, (5, 3, 2)),
        (13, (6, 4, 3)),  # 6.5 / 3.9 / 2.6
        (16, (8, 5, 3)),  # 8.0 / 4.8 / 3.2
    ]:
        expected = {("a", "self"): a_self, ("a", "others"): a_others, ("b", "self"): b_self}
        monkeypatch.setattr(A, "PARITY_SIZE", size)
        counts = {}
        for key in A.parity_keys(queries):
            counts[cell[key]] = counts.get(cell[key], 0) + 1
        assert counts == expected, size


# ---------------------------------------------------------------------------
# End-to-end generation
# ---------------------------------------------------------------------------

def test_generates_one_task_per_query(cache_dir, tmp_path, verifier):
    out = _generate(cache_dir, tmp_path / "out")
    assert sorted(p.name for p in out.iterdir()) == sorted(TASK_DIRS)

    for name in TASK_DIRS:
        task = out / name
        files = sorted(str(p.relative_to(task)) for p in task.rglob("*") if p.is_file())
        assert files == [
            "environment/Dockerfile",
            "environment/chat_history.md",
            "instruction.md",
            "solution/solve.sh",
            "task.toml",
            "tests/ground_truth.json",
            "tests/test.sh",
            "tests/verifier.py",
        ]
        for script in ("solution/solve.sh", "tests/test.sh"):
            assert os.access(task / script, os.X_OK)

        gt = json.loads((task / "tests/ground_truth.json").read_text())
        toml = tomllib.loads((task / "task.toml").read_text())
        assert toml["task"]["name"] == f"personamem-v2/{name}"
        assert re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*/[a-zA-Z0-9][a-zA-Z0-9._-]*", toml["task"]["name"])
        assert toml["metadata"]["persona_id"] == gt["persona_id"]
        assert toml["metadata"]["query_index"] == gt["query_index"]
        assert toml["metadata"]["topic_query"] == 'Food & "Drink"'
        assert toml["metadata"]["hf_revision"] == A.HF_REVISION

        # The oracle answer is correct under the shipped verifier.
        letter = _oracle_letter(task)
        assert letter == gt["correct_letter"]
        assert gt["options"][letter] == gt["correct_answer"]
        assert verifier.grade(gt, f"Final Answer: {letter}\n")["reward"] == 1.0


def test_instruction_contains_query_and_upstream_options_block(cache_dir, tmp_path):
    out = _generate(cache_dir, tmp_path / "out")
    task = out / "personamem-v2__persona-3-q0"
    instruction = (task / "instruction.md").read_text()
    gt = json.loads((task / "tests/ground_truth.json").read_text())
    query = "A trip idea? {mcq_instruction}" + A.RECALL_SUFFIX
    # A placeholder inside the query text is left as is (single-pass rendering).
    assert f"The user's next message is:\n\n{query}\n\n" in instruction
    assert A.mcq_instruction(gt["options"]) in instruction
    assert instruction.count("Please choose the best answer") == 1
    assert "/workspace/answer.txt" in instruction
    assert "{query}" not in instruction


def test_history_file_keeps_system_message_and_nothing_leaks(cache_dir, tmp_path):
    out = _generate(cache_dir, tmp_path / "out")
    for name in TASK_DIRS:
        env = out / name / "environment"
        assert sorted(p.name for p in env.iterdir()) == ["Dockerfile", "chat_history.md"]
        history = (env / "chat_history.md").read_text()
        headers = re.findall(r"^### Message \d+ \((\w+)\)$", history, re.M)
        assert headers == ["system", "user", "assistant"]
        assert "You are an AI assistant helping persona" in history
        gt = json.loads((out / name / "tests/ground_truth.json").read_text())
        assert gt["correct_answer"] not in history
        assert "ground_truth" not in (env / "Dockerfile").read_text()


def test_task_id_selection_limit_and_errors(cache_dir, tmp_path):
    out = _generate(cache_dir, tmp_path / "a", task_ids=["persona-12"])
    assert sorted(p.name for p in out.iterdir()) == TASK_DIRS[1:]
    out = _generate(cache_dir, tmp_path / "b", task_ids=["12-q1", "personamem-v2__persona-3-q0"])
    assert sorted(p.name for p in out.iterdir()) == sorted([TASK_DIRS[0], TASK_DIRS[2]])
    out = _generate(cache_dir, tmp_path / "c", limit=2)
    assert sorted(p.name for p in out.iterdir()) == sorted(TASK_DIRS[:2])
    for bad in (["persona-99"], ["12-q7"]):
        with pytest.raises(ValueError):
            _generate(cache_dir, tmp_path / "d", task_ids=bad)
    with pytest.raises(ValueError):
        A.PersonaMemV2Adapter(tmp_path / "e", split="nope")


def test_skip_and_overwrite(cache_dir, tmp_path, capsys):
    out = _generate(cache_dir, tmp_path / "out")
    _generate(cache_dir, out)
    assert "wrote 0 task(s), skipped 3 existing" in capsys.readouterr().out
    marker = out / TASK_DIRS[0] / "instruction.md"
    marker.write_text("edited")
    with pytest.raises(FileExistsError, match=TASK_DIRS[0]):
        _generate(cache_dir, out)
    assert marker.read_text() == "edited"
    _generate(cache_dir, out, overwrite=True)
    assert marker.read_text() != "edited"


def test_existing_tasks_from_another_option_seed_are_rejected(cache_dir, tmp_path, capsys):
    # Resuming into a folder with another --option-seed used to keep the old
    # tasks silently, mixing seeds in one dataset (PR #69 review).
    out = _generate(cache_dir, tmp_path / "out", option_seed=1, limit=1)
    _generate(cache_dir, out, option_seed=1, limit=2)
    assert "wrote 1 task(s), skipped 1 existing" in capsys.readouterr().out
    before = _tree(out)
    with pytest.raises(FileExistsError, match="option seed 2"):
        _generate(cache_dir, out, option_seed=2, limit=3)
    assert _tree(out) == before  # nothing written
    _generate(cache_dir, out, option_seed=2, limit=3, overwrite=True)
    seeds = [json.loads((out / d / "tests/ground_truth.json").read_text())["option_seed"] for d in TASK_DIRS]
    assert seeds == [2, 2, 2]


class _FakeResponse:
    def __init__(self, data: bytes, barrier: threading.Barrier | None = None):
        self.data, self.barrier = data, barrier

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self) -> bytes:
        if self.barrier:
            self.barrier.wait(timeout=5)  # both downloads in flight at once
        return self.data


def test_fetch_is_safe_when_two_generators_share_a_cache(tmp_path, monkeypatch):
    barrier = threading.Barrier(2)
    monkeypatch.setattr(A.urllib.request, "urlopen", lambda url, timeout: _FakeResponse(b"history", barrier))
    results, errors = [], []

    def download():
        try:
            results.append(A.fetch("data/h1.json", tmp_path))
        except BaseException as e:  # noqa: BLE001 - report any failure from the thread
            errors.append(e)

    threads = [threading.Thread(target=download) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == [] and len(results) == 2 and results[0] == results[1]
    assert results[0].read_bytes() == b"history"
    assert [p.name for p in results[0].parent.iterdir()] == ["h1.json"]  # no temp files left


def test_fetch_failure_removes_only_its_own_temp_file(tmp_path, monkeypatch):
    dest_dir = tmp_path / A.HF_REVISION / "data"
    dest_dir.mkdir(parents=True)
    other = dest_dir / "h1.json.part"  # e.g. another generator's download in progress
    other.write_bytes(b"partial")

    def fail(url, timeout):
        raise OSError("network down")

    monkeypatch.setattr(A.urllib.request, "urlopen", fail)
    with pytest.raises(OSError, match="network down"):
        A.fetch("data/h1.json", tmp_path, retries=1)
    assert [p.name for p in dest_dir.iterdir()] == ["h1.json.part"]
    assert other.read_bytes() == b"partial"


def _tree(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def test_output_is_byte_identical_across_runs_and_hash_seeds(cache_dir, tmp_path):
    first = _tree(_generate(cache_dir, tmp_path / "one"))
    assert first == _tree(_generate(cache_dir, tmp_path / "two"))

    code = (
        "import sys; from pathlib import Path; from personamem_v2.adapter import PersonaMemV2Adapter as P; "
        "P(Path(sys.argv[1]), cache_dir=Path(sys.argv[2])).run()"
    )
    for seed in ("1", "12345"):
        out = tmp_path / f"seed{seed}"
        env = dict(os.environ, PYTHONHASHSEED=seed)
        subprocess.run([sys.executable, "-c", code, str(out), str(cache_dir)], check=True, env=env)
        assert _tree(out) == first


def test_parity_split_writes_only_the_sampled_tasks(tmp_path, monkeypatch):
    rows = [
        _row(str(p), f"data/chat_history_32k/h{p}.json", f"q{p}-{i}?", f"ans {p}-{i}")
        for p in range(1, 4)
        for i in range(3)
    ]
    cache = _write_cache(tmp_path / "cache", rows)
    monkeypatch.setattr(A, "PARITY_SIZE", 4)
    expected = {f"personamem-v2__persona-{p}-q{i}" for p, i in A.parity_keys(A.build_queries(rows))}
    out = _generate(cache, tmp_path / "parity", split="parity")
    assert {p.name for p in out.iterdir()} == expected


# ---------------------------------------------------------------------------
# History size (--size) and option seed (--option-seed)
# ---------------------------------------------------------------------------

def test_option_seed_default_is_the_unsalted_md5_key():
    import hashlib

    key = "5_q?" + A.RECALL_SUFFIX
    expected = int(hashlib.md5(key.encode()).hexdigest(), 16) % 2**32
    assert A.option_seed("5", "q?" + A.RECALL_SUFFIX) == expected
    assert A.option_seed("5", "q?" + A.RECALL_SUFFIX, 0) == expected
    salted = A.option_seed("5", "q?" + A.RECALL_SUFFIX, 3)
    assert salted == A.option_seed("5", "q?" + A.RECALL_SUFFIX, 3) != expected


def test_option_seed_changes_order_not_content():
    args = ("5", "q?" + A.RECALL_SUFFIX, "right", ["w1", "w2", "w3"])
    orders = set()
    for seed in range(20):
        options, letter = A.build_options(*args, seed=seed)
        assert sorted(options.values()) == ["right", "w1", "w2", "w3"]
        assert options[letter] == "right"
        orders.add(tuple(options.values()))
    assert A.build_options(*args, seed=0) == A.build_options(*args)
    assert len(orders) > 1


def test_128k_uses_its_own_history_and_names_but_the_same_question(cache_dir, tmp_path, verifier):
    small = _generate(cache_dir, tmp_path / "32k")
    large = _generate(cache_dir, tmp_path / "128k", size="128k")
    assert sorted(p.name for p in large.iterdir()) == sorted(
        d.replace("personamem-v2__", "personamem-v2-128k__") for d in TASK_DIRS
    )
    for name in TASK_DIRS:
        a, b = small / name, large / name.replace("personamem-v2__", "personamem-v2-128k__")
        # Same instruction (query + option order), oracle letter and ground truth.
        for rel in ("instruction.md", "solution/solve.sh", "tests/ground_truth.json"):
            assert (a / rel).read_bytes() == (b / rel).read_bytes(), rel
        history = (b / "environment/chat_history.md").read_text()
        assert "Unrelated filler answer." in history
        assert "Unrelated filler" not in (a / "environment/chat_history.md").read_text()
        toml = tomllib.loads((b / "task.toml").read_text())
        assert toml["task"]["name"] == f"personamem-v2/{b.name}"
        assert "128k history" in toml["task"]["description"]
        assert "32k history" in tomllib.loads((a / "task.toml").read_text())["task"]["description"]
        # The Dockerfile comment names the history size; nothing else differs.
        dockerfiles = [(d / "environment/Dockerfile").read_text() for d in (a, b)]
        assert "32k-token" in dockerfiles[0] and "128k" not in dockerfiles[0]
        assert "128k-token" in dockerfiles[1] and "32k" not in dockerfiles[1]
        assert dockerfiles[0].replace("32k", "128k") == dockerfiles[1]
        assert "{" not in dockerfiles[1]
        gt = json.loads((b / "tests/ground_truth.json").read_text())
        assert verifier.grade(gt, f"Final Answer: {_oracle_letter(b)}")["reward"] == 1.0


def test_parity_split_is_the_same_queries_at_both_sizes(tmp_path, monkeypatch):
    rows = [
        _row(str(p), f"data/chat_history_32k/h{p}.json", f"q{p}-{i}?", f"ans {p}-{i}")
        for p in range(1, 4)
        for i in range(3)
    ]
    cache = _write_cache(tmp_path / "cache", rows)
    monkeypatch.setattr(A, "PARITY_SIZE", 4)
    small = _generate(cache, tmp_path / "p32", split="parity")
    large = _generate(cache, tmp_path / "p128", split="parity", size="128k")
    assert {p.name.replace("personamem-v2__", "") for p in small.iterdir()} == {
        p.name.replace("personamem-v2-128k__", "") for p in large.iterdir()
    }


def test_option_seed_is_recorded_only_when_not_default(cache_dir, tmp_path, verifier):
    default = _generate(cache_dir, tmp_path / "s0")
    seeded = _generate(cache_dir, tmp_path / "s7", option_seed=7)
    changed = 0
    for name in TASK_DIRS:
        gt0 = json.loads((default / name / "tests/ground_truth.json").read_text())
        gt7 = json.loads((seeded / name / "tests/ground_truth.json").read_text())
        assert "option_seed" not in gt0
        assert gt7.pop("option_seed") == 7
        assert sorted(gt7["options"].values()) == sorted(gt0["options"].values())
        changed += gt7["options"] != gt0["options"]
        letter = _oracle_letter(seeded / name)
        assert letter == gt7["correct_letter"]
        assert verifier.grade({**gt7, "option_seed": 7}, f"Final Answer: {letter}")["reward"] == 1.0
        assert A.mcq_instruction(gt7["options"]) in (seeded / name / "instruction.md").read_text()
    assert changed > 0


def test_rejects_unknown_size_and_negative_seed(tmp_path):
    with pytest.raises(ValueError):
        A.PersonaMemV2Adapter(tmp_path / "a", size="64k")
    with pytest.raises(ValueError):
        A.PersonaMemV2Adapter(tmp_path / "b", option_seed=-1)


def test_cli_passes_size_and_seed_and_picks_the_default_dir(cache_dir, tmp_path, monkeypatch):
    from personamem_v2 import main as M

    out = tmp_path / "cli"
    argv = ["personamem-v2", "--cache-dir", str(cache_dir), "--output-dir", str(out),
            "--size", "128k", "--option-seed", "7"]
    monkeypatch.setattr(sys, "argv", argv)
    M.main()
    task = out / "personamem-v2-128k__persona-3-q0"
    assert json.loads((task / "tests/ground_truth.json").read_text())["option_seed"] == 7
    assert M.default_output_dir("32k").name == "personamem-v2"
    assert M.default_output_dir("128k").name == "personamem-v2-128k"
