"""Generation tests on a tiny fake task repo (no network)."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest

from workspacebench import adapter as ad
from workspacebench.prompt import wrap_prompt


def _fake_repo(root: Path, language: str, ids=range(1, 389)) -> Path:
    tasks = root / ad.TASK_DIRS[language]
    personas = list(ad.PERSONA_DIRS)
    for i in ids:
        d = tasks / str(i)
        (d / "data").mkdir(parents=True)
        (d / "data" / f"abc_in{i}.txt").write_text("input")
        # Like upstream's metadata.json: no "id" key (the adapter adds it), and the
        # difficulty varies with the task.
        meta = {
            "language": language, "persona": personas[i % len(personas)],
            "task": f"Task {i}: write `out{i}.md`.", "task_diff": ("easy", "medium", "hard")[i % 3],
            "output_files": [f"out{i}.md"], "rubrics": ["r1", "r2"], "rubric_types": ["Basic Evaluation"] * 2,
            "data_manifest": [{"filename": f"in{i}.txt", "stored_relpath": f"data/abc_in{i}.txt"}],
        }
        (d / "metadata.json").write_text(json.dumps(meta))
    return root


@pytest.fixture
def repo(tmp_path):
    _fake_repo(tmp_path / "repo", "en")
    _fake_repo(tmp_path / "repo", "cn")
    return tmp_path / "repo"


def test_full_split_generates_both_languages(repo, tmp_path):
    out = tmp_path / "out"
    ad.WorkspaceBenchAdapter(out, tasks_root=repo, limit=None).run()
    names = sorted(p.name for p in out.iterdir())
    assert len(names) == 776 - len(ad.EXCLUDED_TASKS) == 708
    assert names[0] == "cn-001" and "en-388" in names
    assert not set(names) & ad.EXCLUDED_TASKS.keys()


def test_parity_split_is_english_subset(repo, tmp_path):
    out = tmp_path / "out"
    ad.WorkspaceBenchAdapter(out, tasks_root=repo, split="parity").run()
    names = {p.name for p in out.iterdir()}
    assert len(names) == 50 == len(ad.PARITY_IDS)
    assert names == {f"en-{i:03d}" for i in ad.PARITY_IDS}
    assert ad.PARITY_IDS <= ad.PARITY_POOL and len(ad.PARITY_POOL - ad.LITE_IDS) == 10
    assert set(ad.PARITY_REPLACEMENTS.values()) == ad.PARITY_POOL - ad.LITE_IDS
    assert not names & ad.EXCLUDED_TASKS.keys()


def test_task_contents(repo, tmp_path):
    out = tmp_path / "out"
    oracle = tmp_path / "oracle" / "en-033"
    oracle.mkdir(parents=True)
    (oracle / "out33.md").write_text("answer")
    ad.WorkspaceBenchAdapter(out, tasks_root=repo, task_ids=["en-033"], oracle_dir=tmp_path / "oracle").run()
    t = out / "en-033"

    toml = tomllib.loads((t / "task.toml").read_text())
    assert toml["task"]["name"] == "workspacebench/en-033"
    persona = ad.PERSONA_DIRS[list(ad.PERSONA_DIRS)[33 % 5]]
    assert toml["environment"]["storage_mb"] == ad.PERSONA_STORAGE_MB[persona]

    instruction = (t / "instruction.md").read_text()
    assert instruction == wrap_prompt(prompt="Task 33: write `out33.md`.", work_dir="/app",
                                      task_target_output_dir="model_output", language="en")
    assert (t / "tests" / "instruction.md").read_text() == instruction
    assert f"--language en --persona {persona}" in (t / "environment" / "Dockerfile").read_text()
    assert toml["metadata"]["difficulty"] == "easy"  # 33 % 3 == 0 in the fake repo
    assert (t / "tests" / "task" / "data" / "abc_in33.txt").exists()
    assert json.loads((t / "tests" / "task" / "metadata.json").read_text())["id"] == "33"
    assert (t / "solution" / "output" / "out33.md").read_text() == "answer"
    assert "{" not in (t / "task.toml").read_text().split("[verifier.env]")[0].replace("{ name", "")


def test_verifier_is_isolated(repo, tmp_path):
    """Grading runs in a separate container; the collect hook carries output names only, never rubrics."""
    import base64
    out = tmp_path / "out"
    ad.WorkspaceBenchAdapter(out, tasks_root=repo, task_ids=["en-033"]).run()
    t = out / "en-033"
    toml = tomllib.loads((t / "task.toml").read_text())
    assert toml["verifier"]["environment_mode"] == "separate"
    assert "/logs/wsb_collected" in toml["artifacts"]
    (hook,) = toml["verifier"]["collect"]
    meta = json.loads(base64.b64decode(hook["command"].split("--meta-b64 ")[1]))
    assert meta == {"output_files": ["out33.md"]}
    assert "rubrics" not in hook["command"] and "r1" not in json.dumps(meta)
    assert "COPY collect_outputs.py" in (t / "environment" / "Dockerfile").read_text()
    assert toml["verifier"]["env"]["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] == "1"
    # The judge reads agent-written files with its credential set, so it reaches only the model API.
    assert toml["verifier"]["network_mode"] == "allowlist"
    assert toml["verifier"]["allowed_hosts"] == ["api.anthropic.com"]
    assert "network_mode" not in toml.get("environment", {}) and "network_mode" not in toml.get("agent", {})


def test_skills_split_per_tool_like_upstream(repo, tmp_path):
    """Claude gets docx/pdf/pptx/xlsx, Codex gets docx/pdfs/slides/spreadsheets (upstream's image)."""
    out = tmp_path / "out"
    ad.WorkspaceBenchAdapter(out, tasks_root=repo, task_ids=["en-033"]).run()
    df = (out / "en-033" / "environment" / "Dockerfile").read_text()
    assert not list(out.rglob("__pycache__"))
    assert "for s in docx pdf pptx xlsx; do" in df
    assert "for s in docx pdfs slides spreadsheets; do" in df
    assert "/root/.agents/skills" in df
    assert "skills/office/. " not in df  # no wholesale copy of all 7


def test_prompt_matches_upstream_shape():
    en = wrap_prompt(prompt=" do it ", work_dir="/app", task_target_output_dir="model_output", language="en")
    assert en.startswith("[Important Requirement 1: Working Directory]\n")
    assert "Place all output files under: /app/model_output\n\ndo it\n" in en
    cn = wrap_prompt(prompt="做", work_dir="/app", task_target_output_dir="model_output", language="cn")
    assert "/app/model_output下" in cn and cn.rstrip().endswith("['output/a.txt','report.md']")


def test_wrong_task_count_fails(tmp_path):
    _fake_repo(tmp_path / "small", "en", ids=range(1, 10))
    with pytest.raises(RuntimeError, match="Expected 388"):
        ad.WorkspaceBenchAdapter(tmp_path / "out", tasks_root=tmp_path / "small", languages=["en"]).run()


def _fetch_module():
    import importlib.util

    import sys

    spec = importlib.util.spec_from_file_location("fetch_workspace", ad.TEMPLATE_DIR / "environment" / "fetch_workspace.py")
    mod = importlib.util.module_from_spec(spec)
    before, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # no __pycache__ inside the task template
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.dont_write_bytecode = before
    return mod


def test_chunked_fetch_unpacks_identical_files_and_resumes(tmp_path, monkeypatch):
    """Range-request unpacking matches zipfile byte for byte, also after a dropped connection."""
    import os
    import random
    import zipfile

    fw = _fetch_module()
    rnd = random.Random(0)
    src = {
        "P/": None,
        "P/a.txt": b"hello " * 1000,
        "P/sub/": None,
        "P/sub/b.bin": rnd.randbytes(300_000),
        "P/sub/c.txt": "中文 ".encode() * 5000,
        "Q/other.txt": b"not this persona",
    }
    zpath = tmp_path / "w.zip"
    with zipfile.ZipFile(zpath, "w") as z:
        for i, (name, data) in enumerate(src.items()):
            if data is None:
                z.writestr(zipfile.ZipInfo(name), b"")
            else:
                z.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED if i % 2 else zipfile.ZIP_STORED)
    blob = zpath.read_bytes()
    with zipfile.ZipFile(zpath) as z:
        infos = sorted(z.infolist(), key=lambda i: i.header_offset)
        ends = [i.header_offset for i in infos[1:]] + [z.start_dir]
    dest = tmp_path / "dest"
    entries = []
    for i, end in zip(infos, ends):
        if not i.filename.startswith("P/"):
            continue
        rel = i.filename[2:]
        out = None if not rel or i.is_dir() else str(dest / rel)
        if out:
            os.makedirs(os.path.dirname(out), exist_ok=True)
        entries.append(fw.Entry(i, end, out))

    calls = []

    def fetch(start, end):
        calls.append((start, end))
        data = blob[start:end]
        for k in range(0, len(data), 4096):
            if len(calls) == 1 and k >= 200_000:
                raise ConnectionError("simulated drop")
            yield data[k:k + 4096]

    monkeypatch.setattr(fw.time, "sleep", lambda s: None)
    chunks = fw.plan_chunks(entries)
    assert len(chunks) == 1  # persona entries are adjacent
    total = sum(fw.unpack_chunk(fetch, c, log=lambda *a, **k: None) for c in chunks)
    files = {n: d for n, d in src.items() if n.startswith("P/") and d is not None}
    assert total == sum(len(d) for d in files.values())
    for name, data in files.items():
        assert (dest / name[2:]).read_bytes() == data
    assert len(calls) == 2 and calls[1][0] > calls[0][0]  # resumed at the entry in progress, not from the start
    q_start = next(i.header_offset for i in infos if i.filename.startswith("Q/"))
    assert max(e for _, e in calls) <= q_start  # never reads another persona's bytes

    assert len(fw.plan_chunks(entries, limit=1)) == len(entries)  # one run per entry when the limit is tiny


def test_skip_reads_past_a_file_and_writes_the_rest(tmp_path):
    """--skip leaves one file out of the workspace (and so out of the snapshot)."""
    import zipfile

    fw = _fetch_module()
    src = {"P/": None, "P/a.txt": b"keep " * 100, "P/t1/data/generate.py": b"print('answer')" * 50,
           "P/t1/data/in.csv": b"x,y\n" * 100}
    zpath = tmp_path / "w.zip"
    with zipfile.ZipFile(zpath, "w") as z:
        for i, (name, data) in enumerate(src.items()):
            if data is None:
                z.writestr(zipfile.ZipInfo(name), b"")
            else:
                z.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED if i % 2 else zipfile.ZIP_STORED)
    blob = zpath.read_bytes()
    with zipfile.ZipFile(zpath) as z:
        infos = sorted(z.infolist(), key=lambda i: i.header_offset)
        ends = [i.header_offset for i in infos[1:]] + [z.start_dir]
    dest = tmp_path / "dest"
    dest.mkdir()

    entries, skipped = fw.select_entries(infos, ends, "P/", str(dest.resolve()), {"t1/data/generate.py"})
    assert skipped == {"t1/data/generate.py"}
    total = sum(fw.unpack_chunk(lambda s, e: iter([blob[s:e]]), c) for c in fw.plan_chunks(entries))

    assert total == len(src["P/a.txt"]) + len(src["P/t1/data/in.csv"])
    assert (dest / "a.txt").read_bytes() == src["P/a.txt"]
    assert (dest / "t1/data/in.csv").read_bytes() == src["P/t1/data/in.csv"]
    assert not (dest / "t1/data/generate.py").exists()
    assert set(fw.snapshot(str(dest))) == {"a.txt", "t1/data/in.csv"}
    with pytest.raises(SystemExit):
        fw.select_entries(infos, ends, "P/", str(dest.resolve()), {"t1/data/missing.py"})


def test_leaked_files_are_skipped_only_in_their_tasks(repo, tmp_path):
    out = tmp_path / "out"
    ad.WorkspaceBenchAdapter(out, tasks_root=repo, task_ids=["en-388", "cn-388", "en-033"]).run()
    en, cn, other = ((out / n / "environment" / "Dockerfile").read_text() for n in ("en-388", "cn-388", "en-033"))
    assert "--dest /app --skip Desktop/project/t1/data/generate_pptx.py \\\n" in en
    assert "--dest /app --skip '桌面/project/t1/data/generate_pptx.py' \\\n" in cn
    assert "--dest /app \\\n" in other and "--skip" not in other
    assert "{skip_args}" not in en + cn + other


def test_leaked_file_paths_are_relative_to_the_persona_folder():
    assert set(ad.LEAKED_FILES) == {"en-388", "cn-388", "cn-039", "en-133", "cn-133"}
    for name, paths in ad.LEAKED_FILES.items():
        assert name not in ad.EXCLUDED_TASKS
        for path in paths:
            assert path and not path.startswith("/") and "_Workdir" not in path and ".." not in path.split("/")


def test_excluded_tasks_have_reasons():
    assert len(ad.EXCLUDED_TASKS) == 68
    raw = json.loads((Path(ad.__file__).parent / "excluded_tasks.json").read_text(encoding="utf-8"))
    assert all(n[:3] in ("en-", "cn-") for n in raw)
    assert all(len(str(e["reason"]).strip()) > 30 for e in raw.values())


def test_input_exclusions_match_the_mismatch_list():
    """The 2026-12-16 exclusions are exactly the tasks input_mismatches.json marks as excluded."""
    here = Path(ad.__file__).parent
    raw = json.loads((here / "excluded_tasks.json").read_text(encoding="utf-8"))
    tasks = json.loads((here.parents[1] / "input_mismatches.json").read_text(encoding="utf-8"))["tasks"]
    by_input = {name for name, e in raw.items() if e["decided"] == "2026-12-16"}
    assert by_input == {name for name, v in tasks.items() if v["outcome"] == "excluded"}
    assert len(by_input) == 15
    assert all(e["decided"] in ("2026-11-20", "2026-12-16") for e in raw.values())


def test_metadata_normalized_like_upstream(repo, tmp_path):
    """The judge reads the same metadata fields upstream's downloader adds (id, job, file_system, user_profit)."""
    out = tmp_path / "out"
    ad.WorkspaceBenchAdapter(out, tasks_root=repo, task_ids=["en-033"]).run()
    meta = json.loads((out / "en-033" / "tests" / "task" / "metadata.json").read_text())
    assert meta["id"] == "33"
    assert meta["job"] == meta["persona"]
    assert meta["file_system"] == meta["user_profit"] == ad.PERSONA_TO_FILE_SYSTEM[meta["persona"]]


def test_difficulty_maps_chinese_levels_to_harbor_labels():
    assert ad._difficulty("中等（步骤不超过10步且包含协同类型2）") == "medium"
    assert ad._difficulty("简单（步骤不超过5步且包含协同类型1）") == "easy"
    assert ad._difficulty("困难（步骤超过10步且包含协同类型3）") == "hard"
    assert ad._difficulty("hard") == "hard"
    assert ad._difficulty(None) == "medium"
    with pytest.raises(ValueError):
        ad._difficulty("extreme")


def test_a_chinese_task_builds_the_chinese_workspace(repo, tmp_path):
    out = tmp_path / "out"
    ad.WorkspaceBenchAdapter(out, tasks_root=repo, task_ids=["cn-034"]).run()
    t = out / "cn-034"
    assert "--language cn " in (t / "environment" / "Dockerfile").read_text()
    assert tomllib.loads((t / "task.toml").read_text())["metadata"]["difficulty"] == "medium"


def test_a_missing_oracle_dir_fails_before_writing(repo, tmp_path):
    out = tmp_path / "out"
    with pytest.raises(FileNotFoundError):
        ad.WorkspaceBenchAdapter(out, tasks_root=repo, task_ids=["en-033"], oracle_dir=tmp_path / "typo").run()
    assert not out.exists()


def test_a_negative_limit_writes_nothing(repo, tmp_path):
    out = tmp_path / "out"
    ad.WorkspaceBenchAdapter(out, tasks_root=repo, task_ids=["en-003", "en-033"], limit=-1).run()
    assert not any(out.iterdir())


def test_a_failed_task_leaves_nothing_a_rerun_would_skip(repo, tmp_path):
    out, oracle = tmp_path / "out", tmp_path / "oracle"
    (oracle / "en-033").mkdir(parents=True)
    (oracle / "en-033" / "broken.md").symlink_to(tmp_path / "missing")
    with pytest.raises(Exception):
        ad.WorkspaceBenchAdapter(out, tasks_root=repo, task_ids=["en-033"], oracle_dir=oracle).run()
    assert not (out / "en-033").exists()
    assert not list(out.iterdir())  # no hidden .partial folder Harbor could load as a task
    (oracle / "en-033" / "broken.md").unlink()
    (oracle / "en-033" / "out33.md").write_text("answer")
    (oracle / "en-033" / ".DS_Store").write_text("finder")
    ad.WorkspaceBenchAdapter(out, tasks_root=repo, task_ids=["en-033"], oracle_dir=oracle).run()
    assert sorted(p.name for p in (out / "en-033" / "solution" / "output").iterdir()) == ["out33.md"]
    assert not list(out.glob(".*.partial"))
