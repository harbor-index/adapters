"""Tests for the MotifBench Harbor adapter (anti-leakage and generated task shape)."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import stat
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import cast

import pytest
from pypdf import PdfReader

from motifbench import metric
from motifbench.adapter import (
    PDF_TITLE,
    TEMPLATE_DIR,
    Granularity,
    MotifBenchAdapter,
    SplitMode,
    clean_pdf_metadata,
)


@pytest.fixture(scope="module")
def generated(
    tmp_path_factory: pytest.TempPathFactory,
) -> tuple[MotifBenchAdapter, list[Path]]:
    adapter = MotifBenchAdapter(
        tmp_path_factory.mktemp("datasets") / "motifbench",
        cache_dir=tmp_path_factory.mktemp("cache"),
        overwrite=True,
    )
    task_dirs = adapter.run()
    return adapter, task_dirs


def test_generates_twelve_scene_group_tasks(
    generated: tuple[MotifBenchAdapter, list[Path]],
) -> None:
    _, task_dirs = generated
    assert len(task_dirs) == 12
    total = 0
    for task_dir in task_dirs:
        queries = json.loads(
            (task_dir / "environment" / "queries.json").read_text(encoding="utf-8")
        )
        total += len(queries)
    assert total == 270


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file permissions")
def test_downloaded_play_is_readable_by_others(
    generated: tuple[MotifBenchAdapter, list[Path]],
) -> None:
    _, task_dirs = generated
    play = task_dirs[0] / "environment" / "macbeth.txt"
    assert play.stat().st_mode & stat.S_IROTH, (
        "A non-root, non-owner user must be able to read the play"
    )


def test_emits_dataset_metric(
    generated: tuple[MotifBenchAdapter, list[Path]],
) -> None:
    adapter, _ = generated
    assert (adapter.output_dir / "metric.py").read_bytes() == Path(
        metric.__file__
    ).read_bytes()


@pytest.mark.skipif(sys.platform == "win32", reason="Linux verifier shell entry point")
@pytest.mark.parametrize(
    ("predictions", "corrupt_ground_truth", "load_error"),
    [
        pytest.param(None, "missing-key", None, id="corrupt-ground-truth"),
        pytest.param(None, "huge-integer", None, id="huge-integer-ground-truth"),
        pytest.param(b"\xff\xfe\x00\x80", None, "Invalid JSON", id="non-utf8"),
        pytest.param(
            b'{"line":' + b"[" * 100_000 + b"]" * 100_000 + b"}",
            None,
            "recursion depth exceeded",
            id="deeply-nested-json",
        ),
        # CPython raises a plain ValueError past 4,300 integer digits.
        pytest.param(
            b'{"unknown": ' + b"1" * 4_301 + b"}",
            None,
            "Invalid JSON",
            id="huge-integer",
        ),
        pytest.param(None, None, "Missing predictions file", id="no-op"),
    ],
)
def test_verifier_entry_point(
    generated: tuple[MotifBenchAdapter, list[Path]],
    tmp_path: Path,
    predictions: bytes | None,
    corrupt_ground_truth: str | None,
    load_error: str | None,
) -> None:
    _, task_dirs = generated
    source = task_dirs[0] / "tests"
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    # Relocate container paths to run the generated shell entry point without Docker.
    for name in ("test.sh", "verifier.py"):
        text = (source / name).read_text(encoding="utf-8")
        for mount in ("/logs/verifier", "/tests", "/workspace"):
            text = text.replace(mount, f".{mount}")
        (tests_dir / name).write_text(text, encoding="utf-8")
    ground_truth = json.loads(
        (source / "ground_truth.json").read_text(encoding="utf-8")
    )
    total_queries = len(ground_truth["queries"])
    if corrupt_ground_truth == "missing-key":
        del ground_truth["queries"][0]["line_id"]
    gt_text = json.dumps(ground_truth)
    if corrupt_ground_truth == "huge-integer":
        gt_text = gt_text[:-1] + ', "unknown": ' + "1" * 4_301 + "}"
    (tests_dir / "ground_truth.json").write_text(gt_text, encoding="utf-8")
    if predictions is not None:
        workspace = tmp_path / "workspace"
        workspace.mkdir()
        (workspace / "predictions.json").write_bytes(predictions)

    result = subprocess.run(
        ["bash", "tests/test.sh"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    logs = tmp_path / "logs" / "verifier"
    reward = logs / "reward.json"
    if corrupt_ground_truth:
        # Trusted ground-truth errors must fail loudly, not score zero.
        assert result.returncode != 0
        assert (
            "KeyError: 'line_id'"
            if corrupt_ground_truth == "missing-key"
            else "ValueError: Exceeds the limit"
        ) in result.stderr
        assert not reward.exists()
        assert not (logs / "reward.txt").exists()
    else:
        assert result.returncode == 0, result.stderr
        reward_payload = json.loads(reward.read_text(encoding="utf-8"))
        assert reward_payload["reward"] == 0.0
        assert reward_payload["total_queries"] == total_queries > 0
        details = json.loads(
            (logs / "grading_details.json").read_text(encoding="utf-8")
        )
        assert load_error is not None and load_error in details["load_error"]


def test_agent_visible_files_do_not_name_benchmark(
    generated: tuple[MotifBenchAdapter, list[Path]],
) -> None:
    """instruction.md and every environment/* file have zero case-insensitive 'motifbench' hits."""
    _, task_dirs = generated
    pdf_hashes: set[str] = set()
    for task_dir in task_dirs:
        instruction = (task_dir / "instruction.md").read_text(encoding="utf-8")
        assert instruction.startswith("# Long-Document Literary Motif Recovery (")
        visible = [
            task_dir / "instruction.md",
            *sorted((task_dir / "environment").rglob("*")),
        ]
        for path in visible:
            if path.is_file():
                assert b"motifbench" not in path.read_bytes().lower(), path
        pdf_hashes.add(
            hashlib.sha256(
                (task_dir / "environment" / "macbeth.pdf").read_bytes()
            ).hexdigest()
        )
    assert len(pdf_hashes) == 1


def test_pdf_metadata_clean_and_pages_unchanged(
    generated: tuple[MotifBenchAdapter, list[Path]],
) -> None:
    adapter, task_dirs = generated
    cleaned = PdfReader(task_dirs[0] / "environment" / "macbeth.pdf", strict=True)
    source = PdfReader(adapter._resolve_assets()["macbeth_full.pdf"], strict=True)
    metadata = cleaned.metadata
    assert metadata is not None and metadata.title == PDF_TITLE
    for value in metadata.values():
        assert "motifbench" not in str(value).lower()
    xmp = cleaned.xmp_metadata
    assert xmp is not None and xmp.dc_title == {"x-default": PDF_TITLE}
    assert len(cleaned.pages) == len(source.pages) == 43
    for cleaned_page, source_page in zip(cleaned.pages, source.pages, strict=True):
        cleaned_contents = cleaned_page.get_contents()
        source_contents = source_page.get_contents()
        assert cleaned_contents is not None and source_contents is not None
        assert cleaned_contents.get_data() == source_contents.get_data()
        assert "motifbench" not in cleaned_page.extract_text().lower()


def test_clean_pdf_metadata_rejects_unsupported_layout() -> None:
    with pytest.raises(ValueError):
        clean_pdf_metadata(b"%PDF-1.7\nnot a classic xref pdf\n")


def test_task_toml_parses_without_docs_comment(
    generated: tuple[MotifBenchAdapter, list[Path]],
) -> None:
    _, task_dirs = generated
    for task_dir in task_dirs:
        raw = (task_dir / "task.toml").read_text(encoding="utf-8")
        assert raw.startswith('schema_version = "1.3"\n')
        assert "harborframework.com/docs" not in raw
        config = tomllib.loads(raw)
        # Task-config schema version; docs/adapters.mdx requires exactly "1.0".
        assert config["task"]["version"] == "1.0"
        assert config["artifacts"] == ["/workspace/predictions.json"]
        assert config["verifier"]["environment_mode"] == "separate"
        assert config["agent"]["timeout_sec"] == 1800.0
        assert config["task"]["description"]


def test_agent_runs_as_non_root_user_with_read_only_app(
    generated: tuple[MotifBenchAdapter, list[Path]],
) -> None:
    _, task_dirs = generated
    for task_dir in task_dirs:
        config = tomllib.loads((task_dir / "task.toml").read_text(encoding="utf-8"))
        assert config["agent"]["user"] == "agent"
        assert config["verifier"]["user"] == "root"
        dockerfile = (task_dir / "environment" / "Dockerfile").read_text(
            encoding="utf-8"
        )
        # Join continuation lines so each instruction is one logical line.
        lines = [
            line.strip()
            for line in re.sub(r"\\\n\s*", " ", dockerfile).splitlines()
            if line.strip()
        ]
        assert any(
            "useradd --create-home --shell /bin/bash agent" in line for line in lines
        )
        chowns = [line for line in lines if "chown" in line]
        assert chowns and all(
            re.search(r"chown agent:agent /workspace\b", line) for line in chowns
        )
        assert not any("/app" in line for line in chowns)
        assert not any(line.startswith("USER ") for line in lines)
        app_copies = [
            i for i, line in enumerate(lines) if re.match(r"COPY \S+ /app/", line)
        ]
        lock = lines.index("RUN chmod -R a+rX,a-w /app")
        assert len(app_copies) == 4 and max(app_copies) < lock


def test_agent_run_has_no_network_but_setup_keeps_baseline(
    generated: tuple[MotifBenchAdapter, list[Path]],
) -> None:
    _, task_dirs = generated
    for task_dir in task_dirs:
        config = tomllib.loads((task_dir / "task.toml").read_text(encoding="utf-8"))
        # Harbor applies [agent] only to agent.run() and adds the model API host;
        # agent.setup() keeps the [environment] baseline so installs still work.
        assert config["agent"]["network_mode"] == "no-network"
        assert "network_mode" not in config["environment"]
        assert config["verifier"]["environment"]["network_mode"] == "no-network"


def test_filtered_rows_log_warning(
    generated: tuple[MotifBenchAdapter, list[Path]],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    adapter, _ = generated
    assets = adapter._resolve_assets()
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    for name, path in assets.items():
        (data_dir / name).write_bytes(path.read_bytes())
    rows = (data_dir / "macbeth_clean.jsonl").read_text(encoding="utf-8").splitlines()
    extra = json.loads(rows[0])
    extra["motif_id"] = "not-a-real-motif"
    rows.append(json.dumps(extra))
    (data_dir / "macbeth_clean.jsonl").write_text(
        "\n".join(rows) + "\n", encoding="utf-8"
    )
    with caplog.at_level(logging.WARNING):
        MotifBenchAdapter(tmp_path / "out", data_dir=data_dir, overwrite=True).run()
    assert any("not-a-real-motif" in record.getMessage() for record in caplog.records)


def test_leftover_tasks_from_earlier_run_log_warning(
    generated: tuple[MotifBenchAdapter, list[Path]],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    adapter, scene_dirs = generated
    out = tmp_path / "out"

    def run(granularity: Granularity, split: SplitMode) -> list[logging.LogRecord]:
        caplog.clear()
        with caplog.at_level(logging.WARNING):
            MotifBenchAdapter(
                out,
                cache_dir=adapter.cache_dir,
                granularity=granularity,
                split=split,
                overwrite=True,
            ).run()
        return [
            r for r in caplog.records if "not generated by this run" in r.getMessage()
        ]

    assert run("scene-group", "full") == []
    assert run("scene-group", "full") == []
    [warning] = run("query", "parity")
    assert warning.getMessage().startswith(f"12 task directories in {out} ")
    assert all(d.name in warning.getMessage() for d in scene_dirs)
    assert sum(1 for p in out.iterdir() if (p / "task.toml").is_file()) == 62


def _example_predictions(instruction: str) -> dict[str, list[str]]:
    match = re.search(
        r"Example format[^\n]*:\s*```json\n(.*?)\n```", instruction, re.DOTALL
    )
    assert match is not None, "instruction has no example predictions block"
    example = cast(dict[str, list[str]], json.loads(match.group(1)))
    assert example and all(example.values())
    return example


def test_output_example_carries_no_label_signal(
    generated: tuple[MotifBenchAdapter, list[Path]],
) -> None:
    """The shared output example names no query line and no real motif, at any granularity or split."""
    adapter, task_dirs = generated
    motifs, records = adapter._load_records(adapter._resolve_assets())
    example = _example_predictions(
        (TEMPLATE_DIR / "instruction.md")
        .read_text(encoding="utf-8")
        .format(
            task_title="",
            num_motifs=0,
            num_queries=0,
            timeout_minutes=0,
            query_list_markdown="",
        )
    )
    query_ids = {r.line_id for r in records}
    assert len(query_ids) == 270
    assert query_ids & example.keys() == set()
    example_motifs = {m for ranked in example.values() for m in ranked}
    assert example_motifs & {m["motif_id"] for m in motifs} == set()
    granularities: tuple[Granularity, ...] = ("scene-group", "act", "query")
    splits: tuple[SplitMode, ...] = ("full", "parity")
    for granularity in granularities:
        for split in splits:
            specs = MotifBenchAdapter(
                adapter.output_dir,
                cache_dir=adapter.cache_dir,
                granularity=granularity,
                split=split,
            )._build_task_specs(records)
            assert specs, (granularity, split)
            for spec in specs:
                assert {q.line_id for q in spec.queries} & example.keys() == set()
    for task_dir in task_dirs:
        assert (
            _example_predictions(
                (task_dir / "instruction.md").read_text(encoding="utf-8")
            )
            == example
        )


# Independent of (and broader than) the adapter's strip pattern: any Roman or Arabic
# act.scene.line reference, with `.` or `:` separators and optional spaces.
_CITATION_DETECTOR = re.compile(
    r"\b(?:[ivxlcdm]+|\d+)\s*[.:]\s*(?:[ivxlcdm]+|\d+)\s*[.:]\s*\d+", re.IGNORECASE
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "macduff's confusion (iv.iii.138–39)",
            "macduff's confusion",
        ),
        ("the knocking (2.3.1-20) at the gate", "the knocking at the gate"),
        ("sleep imagery (II.ii.35; ii.ii.40)", "sleep imagery"),
        ("the dagger speech at 2.1.33", "the dagger speech at"),
        ("blood (cf. v.i.30 — 31) on the hand", "blood (cf.) on the hand"),
        ("vaulting ambition (the spur)", "vaulting ambition (the spur)"),
        (
            "sound (e.g., the drowsy hums of the beetle)",
            "sound (e.g., the drowsy hums of the beetle)",
        ),
    ],
)
def test_strip_passage_citations(raw: str, expected: str) -> None:
    from motifbench import adapter as adapter_module

    stripped = adapter_module.strip_passage_citations(raw)
    assert stripped == expected
    assert _CITATION_DETECTOR.search(stripped) is None


def test_motif_descriptors_carry_no_passage_citation(
    generated: tuple[MotifBenchAdapter, list[Path]],
) -> None:
    """No agent-visible descriptor can be matched to a query by its act.scene.line citation."""
    adapter, task_dirs = generated
    raw = json.loads(
        adapter._resolve_assets()["motifs_clean.json"].read_text(encoding="utf-8")
    )
    raw_by_id = {m["motif_id"]: m["descriptor"] for m in raw}
    assert any(_CITATION_DETECTOR.search(d) for d in raw_by_id.values())
    for task_dir in task_dirs:
        motifs = json.loads(
            (task_dir / "environment" / "motifs.json").read_text(encoding="utf-8")
        )
        assert [m["motif_id"] for m in motifs] == list(raw_by_id)
        descriptors = [m["descriptor"] for m in motifs]
        assert len(set(descriptors)) == len(descriptors)
        for m in motifs:
            descriptor = m["descriptor"]
            assert descriptor and descriptor == descriptor.strip(), m
            assert _CITATION_DETECTOR.search(descriptor) is None, m
            if _CITATION_DETECTOR.search(raw_by_id[m["motif_id"]]) is None:
                assert descriptor == raw_by_id[m["motif_id"]]
