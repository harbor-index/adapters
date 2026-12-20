"""Generation tests on a tiny fake source repo (no network)."""

from __future__ import annotations

import json
import subprocess
import tomllib
from pathlib import Path

import pytest

from agenticdatabench import adapter as ad

CHART = {
    "id": "agriculture_14",
    "question": "Plot it and save output.png; save the max to output.csv.",
    "domain": "agriculture",
    "output_file_name": ["output.png", "output.csv"],
    "gold_file_name": ["result.png", "result.csv"],
    "eval_func": [
        "compare_image('output.png', 'result.png', calculate_columns=['type'])",
        "compare_csv(output_file_name='output.csv', gold_file_name='result.csv', ignore_order=True)",
    ],
}
PLAIN = {
    "id": "loan_risk_5",
    "question": "Summarise input.csv into output.csv.",
    "domain": "loan_risk/loan_risk_5",
    "output_file_name": ["output.csv"],
    "gold_file_name": ["result.csv"],
    "eval_func": "compare_csv(output_file_name='output.csv', gold_file_name='result.csv')",
}


# Gold variants: more gold files than outputs, and a check that takes a list.
VARIANTS = {
    "id": "financial_276",
    "question": "Save the growth table to output.json and output.csv.",
    "domain": "financial",
    "output_file_name": ["output.json", "output.csv"],
    "gold_file_name": ["result.json", "result_alt.json", "result.csv", "result_candidates.csv"],
    "eval_func": [
        "compare_json(output_file_name='output.json', gold_file_name=['result.json', 'result_alt.json'])",
        "compare_csv(output_file_name='output.csv', gold_file_name='result.csv', key_columns=['k'],"
        " alternatives={'file': 'result_candidates.csv', 'group_by': ['k']})",
    ],
}
# Graded only on predictions against labels: no reference answer to copy.
PREDICTIONS = {
    "id": "loan_model_90",
    "question": "Save test-set scores to predictions.csv.",
    "domain": "loan_model",
    "output_file_name": ["predictions.csv"],
    "gold_file_name": ["labels.csv"],
    "eval_func": "compare_predictions(output_file_name='predictions.csv', gold_file_name='labels.csv',"
    " key_columns=['id'], score_column='score', metric='auc')",
}


def _filler(i: int) -> dict:
    return {
        "id": f"tourism_{i:03d}",
        "question": "q",
        "domain": "tourism",
        "output_file_name": ["output.csv"],
        "gold_file_name": ["result.csv"],
        "eval_func": "compare_csv('output.csv', 'result.csv')",
    }


def make_source(root: Path, extra: list[dict]) -> Path:
    tasks = [CHART, PLAIN] + extra
    tasks += [_filler(i) for i in range(246 - len(tasks))]
    (root / "testbed" / "tasks").mkdir(parents=True)
    (root / "testbed" / "tasks" / "dev.jsonl").write_text("".join(json.dumps(t) + "\n" for t in tasks))
    for t in tasks:
        gold = root / "testbed" / "gold" / t["id"]
        gold.mkdir(parents=True)
        for g in ad.as_list(t["gold_file_name"]):
            (gold / g).write_text(f"gold {g}")
    chart_gold = root / "testbed" / "gold" / "agriculture_14"
    (chart_gold / "result.json").write_text("{}")
    (chart_gold / "result.npy").write_bytes(b"npy")
    return root


# The fake sources are not git checkouts of the pinned commit; the check itself is
# tested below on a real repository.
CHECK_SOURCE_COMMIT = ad.AgenticDataBenchAdapter.check_source_commit


@pytest.fixture(autouse=True)
def any_source_commit(monkeypatch):
    monkeypatch.setattr(ad.AgenticDataBenchAdapter, "check_source_commit", staticmethod(lambda source: None))


@pytest.fixture
def source(tmp_path):
    return make_source(tmp_path / "AgenticDataBench", [])


@pytest.fixture
def data(monkeypatch):
    files = {
        "agriculture": [ad.DataFile("datasets/agriculture/a b.csv", "a b.csv", 300 * 2**20, "sha256", "ab")],
        "loan_risk/loan_risk_5": [
            ad.DataFile("datasets/loan_risk/loan_risk_5/input.csv", "input.csv", 2 * 2**30, "sha256", "cd")
        ],
        "tourism": [ad.DataFile("datasets/tourism/t.csv", "t.csv", 10, "gitsha1", "ef")],
        "financial": [ad.DataFile("datasets/financial/f.csv", "f.csv", 10, "gitsha1", "f0")],
        "loan_model": [ad.DataFile("datasets/loan_model/l.csv", "l.csv", 10, "gitsha1", "f1")],
    }
    monkeypatch.setattr(ad.AgenticDataBenchAdapter, "_data_files", staticmethod(lambda: files))
    return files


def test_generates_every_task_not_excluded(source, data, tmp_path):
    out = tmp_path / "out"
    ad.AgenticDataBenchAdapter(out, source_dir=source).run()
    names = {p.name for p in out.iterdir()}
    all_ids = {json.loads(line)["id"] for line in (source / "testbed" / "tasks" / "dev.jsonl").read_text().splitlines()}
    assert names == all_ids - ad.EXCLUDED_TASKS.keys()


def test_unnamed_output_is_named_in_the_prompt():
    # Upstream grades output.csv but the question never says so: the prompt names it.
    unnamed = dict(PLAIN, question="Summarise input.csv.")
    assert ad.AgenticDataBenchAdapter.instruction(ad.AdbTask(unnamed)).endswith(
        "saved in this directory. Save the result as output.csv."
    )
    sqlite = dict(
        PLAIN, question="Store the table in an SQLite database.", output_file_name=["output.db"],
        eval_func="compare_sqlite(output_file_name='output.db', gold_file_name='result.db',"
        " specified_schema={'patients': None, 'visits': ['id']})",
    )
    assert ad.output_name_note(sqlite["question"], sqlite["output_file_name"], [sqlite["eval_func"]]) == (
        " Save the result as output.db (tables patients, visits)."
    )
    named = dict(sqlite, question="Write table patients and table visits to output.db.")
    assert ad.output_name_note(named["question"], named["output_file_name"], [named["eval_func"]]) == ""
    # Every fixture whose question names its outputs keeps upstream's prompt unchanged.
    for task in (PLAIN, CHART, VARIANTS, PREDICTIONS):
        assert ad.output_name_note(task["question"], task["output_file_name"], ad.as_list(task["eval_func"])) == ""


def test_instruction_is_upstream_prompt(source, data, tmp_path):
    out = tmp_path / "out"
    ad.AgenticDataBenchAdapter(out, source_dir=source, task_ids=["agriculture_14", "loan_risk_5"]).run()
    plain = (out / "loan_risk_5" / "instruction.md").read_text()
    assert plain == (
        "Summarise input.csv into output.csv.\n\nYou are working in the directory: /workspace."
        " All required data files are available in this directory."
        " Complete the task and ensure all output files are saved in this directory."
    )
    chart = (out / "agriculture_14" / "instruction.md").read_text()
    assert "saved in this directory.\n### Plotting (REQUIRED)" in chart
    assert "Use ONLY these file names:\noutput.png\n" in chart
    assert 'Plotprocess.plot_process(fig, "output.png")' in chart
    assert chart.endswith("```") and not chart.endswith("\n")


def test_chart_task_files(source, data, tmp_path):
    out = tmp_path / "out"
    ad.AgenticDataBenchAdapter(out, source_dir=source, task_ids=["agriculture_14"]).run()
    t = out / "agriculture_14"
    assert (t / "environment" / "image.py").exists()
    assert "COPY image.py /workspace/image.py" in (t / "environment" / "Dockerfile").read_text()
    sol = t / "solution" / "output"
    assert sorted(p.name for p in sol.iterdir()) == ["output.csv", "output.json", "output.npy", "output.png"]
    assert (sol / "output.csv").read_text() == "gold result.csv"
    assert sorted(p.name for p in (t / "tests" / "gold").iterdir()) == [
        "result.csv", "result.json", "result.npy", "result.png"
    ]
    cfg = json.loads((t / "tests" / "task_config.json").read_text())
    assert cfg["eval_func"] == CHART["eval_func"] and "question" not in cfg
    toml = tomllib.loads((t / "task.toml").read_text())
    assert toml["task"]["name"] == "agenticdatabench/agenticdatabench__agriculture_14"
    assert toml["task"]["authors"][0] == {"name": "Zhaoyan Sun"}
    assert toml["metadata"]["output_types"] == ["csv", "png"]
    assert toml["environment"]["memory_mb"] == 8192
    assert toml["verifier"]["environment_mode"] == "separate"
    assert toml["artifacts"] == [
        "/workspace/output.png", "/workspace/output.csv", "/workspace/output.json", "/workspace/output.npy"
    ]


def test_plain_task_files(source, data, tmp_path):
    out = tmp_path / "out"
    ad.AgenticDataBenchAdapter(out, source_dir=source, task_ids=["loan_risk_5"]).run()
    t = out / "loan_risk_5"
    assert not (t / "environment" / "image.py").exists()
    dockerfile = (t / "environment" / "Dockerfile").read_text()
    assert "image.py" not in dockerfile and "{" not in dockerfile
    manifest = (t / "environment" / "data_manifest.tsv").read_text().splitlines()
    assert manifest == [
        f"{ad.DATA_REVISION}\tdatasets/loan_risk/loan_risk_5/input.csv\tinput.csv\t{2 * 2**30}\tsha256\tcd"
    ]
    toml = tomllib.loads((t / "task.toml").read_text())
    assert toml["metadata"]["domain"] == "loan_risk"
    assert toml["environment"]["memory_mb"] == 16384
    assert toml["environment"]["storage_mb"] >= 2 * 2048 + 8192
    assert toml["verifier"]["environment_mode"] == "separate"
    assert toml["artifacts"] == ["/workspace/output.csv"]


def test_artifacts_are_exactly_the_oracle_files(source, data, tmp_path):
    # The separate verifier sees only the artifacts, so they must cover every
    # file the oracle writes (or the oracle would score below 1.0), and nothing
    # else is needed by the grader.
    out = tmp_path / "out"
    ad.AgenticDataBenchAdapter(out, source_dir=source, task_ids=["agriculture_14", "loan_risk_5"]).run()
    for t in out.iterdir():
        toml = tomllib.loads((t / "task.toml").read_text())
        oracle = sorted(f"/workspace/{p.name}" for p in (t / "solution" / "output").iterdir())
        assert sorted(toml["artifacts"]) == oracle, t.name


def test_rendered_files_have_no_placeholders(source, data, tmp_path):
    out = tmp_path / "out"
    ad.AgenticDataBenchAdapter(out, source_dir=source, task_ids=["agriculture_14", "loan_risk_5"]).run()
    for t in out.iterdir():
        for name in ("task.toml", "environment/Dockerfile"):
            text = (t / name).read_text()
            for key in ("{task_id}", "{domain", "{image_helper}", "{memory_mb}", "{storage_mb}", "{output_types}",
                        "{artifacts}"):
                assert key not in text, (t.name, name, key)


def test_overwrite_and_skip(source, data, tmp_path):
    out = tmp_path / "out"
    ad.AgenticDataBenchAdapter(out, source_dir=source, task_ids=["loan_risk_5"]).run()
    marker = out / "loan_risk_5" / "marker"
    marker.write_text("x")
    ad.AgenticDataBenchAdapter(out, source_dir=source, task_ids=["loan_risk_5"]).run()
    assert marker.exists()
    ad.AgenticDataBenchAdapter(out, source_dir=source, task_ids=["loan_risk_5"], overwrite=True).run()
    assert not marker.exists()


def test_oracle_writes_the_gold_each_check_names(tmp_path, data):
    # Positional pairing would give output.csv the second JSON variant.
    source = make_source(tmp_path / "AgenticDataBench", [VARIANTS])
    out = tmp_path / "out"
    ad.AgenticDataBenchAdapter(out, source_dir=source, task_ids=["financial_276"]).run()
    t = out / "financial_276"
    sol = t / "solution" / "output"
    assert sorted(p.name for p in sol.iterdir()) == ["output.csv", "output.json"]
    assert (sol / "output.json").read_text() == "gold result.json"
    assert (sol / "output.csv").read_text() == "gold result.csv"
    # Every gold file, the variants and candidates included, reaches the grader.
    assert sorted(p.name for p in (t / "tests" / "gold").iterdir()) == sorted(VARIANTS["gold_file_name"])
    toml = tomllib.loads((t / "task.toml").read_text())
    assert toml["artifacts"] == ["/workspace/output.json", "/workspace/output.csv"]


def test_references_follow_the_checks():
    assert ad.AdbTask(VARIANTS).references == {"output.json": "result.json", "output.csv": "result.csv"}
    assert ad.AdbTask(CHART).references == {"output.png": "result.png", "output.csv": "result.csv"}
    assert ad.AdbTask(PREDICTIONS).references == {}
    no_gold = dict(PLAIN, eval_func="compare_json_normalized(output_file_name='output.csv', thresholds={})")
    assert ad.AdbTask(no_gold).references == {}
    clash = dict(PLAIN, eval_func=["compare_csv('output.csv', 'result.csv')", "compare_csv('output.csv', 'b.csv')"])
    with pytest.raises(ValueError, match="both"):
        ad.AdbTask(clash).references


def test_kept_task_without_a_reference_answer_is_refused(tmp_path, data):
    source = make_source(tmp_path / "AgenticDataBench", [PREDICTIONS])
    with pytest.raises(ValueError, match="no check compares"):
        ad.AgenticDataBenchAdapter(tmp_path / "out", source_dir=source, task_ids=["loan_model_90"]).run()
    # Nothing is left behind for a later run to skip as "exists".
    assert not any((tmp_path / "out").iterdir())


def test_a_failed_overwrite_keeps_the_previous_task(source, data, tmp_path, monkeypatch):
    out = tmp_path / "out"
    ad.AgenticDataBenchAdapter(out, source_dir=source, task_ids=["loan_risk_5"]).run()
    before = sorted(p.relative_to(out) for p in out.rglob("*"))

    def broken(self, *args, **kwargs):
        raise RuntimeError("generation failed")

    monkeypatch.setattr(ad.AgenticDataBenchAdapter, "instruction", broken)
    with pytest.raises(RuntimeError, match="generation failed"):
        ad.AgenticDataBenchAdapter(out, source_dir=source, task_ids=["loan_risk_5"], overwrite=True).run()
    assert sorted(p.relative_to(out) for p in out.rglob("*")) == before


def test_excluded_task_without_a_reference_answer_is_generated(tmp_path, data, monkeypatch):
    monkeypatch.setitem(ad.EXCLUDED_TASKS, "loan_model_90", "test")
    source = make_source(tmp_path / "AgenticDataBench", [PREDICTIONS])
    out = tmp_path / "out"
    ad.AgenticDataBenchAdapter(out, source_dir=source, task_ids=["loan_model_90"], include_excluded=True).run()
    t = out / "loan_model_90"
    assert not any((t / "solution" / "output").iterdir())
    assert sorted(p.name for p in (t / "tests" / "gold").iterdir()) == ["labels.csv"]


# The 230 kept task ids at the pinned commit, by domain.
KEPT_IDS = {
    "agriculture": "02 03 04 06 07 09 10 12 14 15 16 18 20 21 22 24 25 28 29 30 31 32",
    "ecommerce": "01 03 06 07 10 13 14 15 16 21 26 30 32 35",
    "energy": "01 03 09 10",
    "entertainment": "02 03 04 07 08",
    "financial": "163 167 234 236 270 276 290 293 297 310 311 317 318 325 364 365 425 44 52 536 71 83 84 95",
    "healthcare": "01 02 03 04 05 06 08 11 12 13 14 15 16 17 18 19 20 23 24 25 26 27 31 33",
    "loan_model": "13 14 18 20",
    "loan_risk": "10 11 13 14 2 20 25 3 31 33 35 36 37 4 41 42 43 44 5 6 7 8 9",
    "real_estate": "01 03 04 06 07 08 09 11 12 13 14 15 16 17 18 19 21 22 25 26 27 29 30 31 32",
    "social_network": "01 02 05 06 08 10 11 16 18 21 22 23 24 25 26 27 30 31 33",
    "sports": "06 07 08 09 11 13 14 16 17 20 24 25 27 28 30 32 33",
    "strategy": "2 3 5 7",
    "tourism": "01 02 04 05 08 10 11 12 14 15 16 17 19 20 23 24 25 28 29 30 31 32",
    "transportation": "02 05 06 07 08 10 11 13 16 18 19 21 22 23 24 26 27 28 29 30 31 32 35",
}
# The parity subset (`--split parity`).
PARITY_TASKS = {
    "agriculture_03", "agriculture_14", "agriculture_20", "agriculture_21", "agriculture_25",
    "ecommerce_10", "ecommerce_14", "ecommerce_15", "energy_10", "entertainment_04",
    "financial_52", "financial_270", "financial_290", "financial_310", "financial_425",
    "healthcare_04", "healthcare_05", "healthcare_12", "healthcare_23", "healthcare_25",
    "loan_model_14", "loan_risk_7", "loan_risk_9", "loan_risk_11", "loan_risk_13", "loan_risk_31",
    "real_estate_06", "real_estate_14", "real_estate_15", "real_estate_19", "real_estate_22",
    "social_network_11", "social_network_22", "social_network_25", "social_network_27",
    "sports_06", "sports_17", "sports_27", "sports_30", "strategy_2",
    "tourism_01", "tourism_04", "tourism_19", "tourism_31", "tourism_32",
    "transportation_13", "transportation_19", "transportation_26", "transportation_30", "transportation_35",
}


def test_parity_split_is_the_fixed_subset():
    ids = [f"{d}_{n}" for d, nums in KEPT_IDS.items() for n in nums.split()]
    assert len(ids) == 230
    assert not set(ids) & ad.EXCLUDED_TASKS.keys()
    # The draw's pool still holds loan_risk_1, excluded after the subset was drawn.
    pool = ids + sorted(ad.PARITY_DRAW_ALSO)
    assert ad.AgenticDataBenchAdapter.parity_ids(pool) == PARITY_TASKS
    assert ad.AgenticDataBenchAdapter.parity_ids(list(reversed(pool))) == PARITY_TASKS
    assert not PARITY_TASKS & ad.PARITY_DRAW_ALSO
    assert len(PARITY_TASKS) == ad.PARITY_SIZE
    # every domain is in it
    assert {t.rsplit("_", 1)[0] for t in PARITY_TASKS} == KEPT_IDS.keys()


def test_parity_split_generates_only_the_subset(source, data, tmp_path):
    out = tmp_path / "out"
    ad.AgenticDataBenchAdapter(out, source_dir=source, split="parity").run()
    names = {p.name for p in out.iterdir()}
    all_ids = [json.loads(line)["id"] for line in (source / "testbed" / "tasks" / "dev.jsonl").read_text().splitlines()]
    assert names == ad.AgenticDataBenchAdapter.parity_ids([i for i in all_ids if i not in ad.EXCLUDED_TASKS])
    assert len(names) == ad.PARITY_SIZE
    assert {"agriculture_14", "loan_risk_5"} <= names  # one-task domains still get one


def test_unknown_split_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        ad.AgenticDataBenchAdapter(tmp_path, split="lite")


def git_source(root: Path) -> str:
    """Commit a fake source to a new git repository; returns the commit."""
    make_source(root, [])
    git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(git + ["add", "-A"], check=True)
    subprocess.run(git + ["commit", "-q", "-m", "fake"], check=True)
    return subprocess.run(git + ["rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()


def test_source_dir_must_be_the_pinned_commit(tmp_path, monkeypatch, data):
    root = tmp_path / "AgenticDataBench"
    head = git_source(root)
    monkeypatch.setattr(ad.AgenticDataBenchAdapter, "check_source_commit", staticmethod(CHECK_SOURCE_COMMIT))
    out = tmp_path / "out"
    with pytest.raises(RuntimeError, match="not the pinned"):
        ad.AgenticDataBenchAdapter(out, source_dir=root, task_ids=["loan_risk_5"]).run()
    assert not out.exists()

    monkeypatch.setattr(ad, "SOURCE_COMMIT", head)
    ad.AgenticDataBenchAdapter(out, source_dir=root, task_ids=["loan_risk_5"]).run()
    assert (out / "loan_risk_5" / "task.toml").exists()

    # A changed or added gold file is not the pinned commit either.
    (root / "testbed" / "gold" / "loan_risk_5" / "extra.csv").write_text("x")
    with pytest.raises(RuntimeError, match="local changes"):
        ad.AgenticDataBenchAdapter(out, source_dir=root, task_ids=["loan_risk_5"], overwrite=True).run()


def test_source_dir_that_is_not_a_checkout_is_refused(source, tmp_path, monkeypatch):
    monkeypatch.setattr(ad.AgenticDataBenchAdapter, "check_source_commit", staticmethod(CHECK_SOURCE_COMMIT))
    with pytest.raises(RuntimeError, match="not a git checkout"):
        ad.AgenticDataBenchAdapter(tmp_path / "out", source_dir=source).run()


@pytest.mark.parametrize(
    ("ids", "kwargs", "message"),
    [
        (["loan_risk_5", "agriculture_99"], {}, "no such task"),
        (["loan_model_2"], {}, "excluded"),
        (["tourism_000"], {"split": "parity"}, "not in the parity split"),
    ],
)
def test_task_ids_that_would_not_be_generated_are_an_error(tmp_path, monkeypatch, ids, kwargs, message):
    source = make_source(tmp_path / "AgenticDataBench", [dict(PLAIN, id="loan_model_2", domain="loan_model")])

    def no_listing():
        raise AssertionError("the Hugging Face listing ran before the task ids were checked")

    monkeypatch.setattr(ad.AgenticDataBenchAdapter, "_data_files", staticmethod(no_listing))
    if kwargs.get("split") == "parity":
        all_ids = [json.loads(line)["id"] for line in (source / "testbed" / "tasks" / "dev.jsonl").read_text().splitlines()]
        assert "tourism_000" not in ad.AgenticDataBenchAdapter.parity_ids([i for i in all_ids if i not in ad.EXCLUDED_TASKS])
    with pytest.raises(ValueError, match=message):
        ad.AgenticDataBenchAdapter(tmp_path / "out", source_dir=source, task_ids=ids, **kwargs).run()


def test_excluded_task_ids_are_generated_with_include_excluded(tmp_path, data):
    source = make_source(tmp_path / "AgenticDataBench", [dict(PLAIN, id="loan_model_2", domain="loan_model")])
    out = tmp_path / "out"
    ad.AgenticDataBenchAdapter(out, source_dir=source, task_ids=["loan_model_2"], include_excluded=True).run()
    assert [p.name for p in out.iterdir()] == ["loan_model_2"]
