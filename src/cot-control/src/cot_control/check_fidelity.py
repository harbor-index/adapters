"""Check that this adapter reproduces upstream CoT-Control-QA exactly.

Usage (from ``src/cot-control``)::

    # 1. vendored files + every prompt / answer key against the upstream functions
    uv run --with python-dotenv python -m cot_control.check_fidelity \
        --upstream-dir /path/to/CoTControl

    # 2. additionally check generated task directories and their oracle traces
    uv run --with python-dotenv python -m cot_control.check_fidelity \
        --upstream-dir /path/to/CoTControl --dataset-dir ../../datasets/cot-control

Checks
------
vendored   The files copied from upstream are byte-identical to the pinned commit.
upstream   For every dataset x instruction type, the adapter selects the same rows and
           builds the same user prompt, control value and answer letter as upstream's
           own ``load_evaluation_data`` / ``create_prompt_for_sample`` /
           ``convert_answer_to_letter`` (imported from ``--upstream-dir``).
answer     The verifier's answer extraction equals upstream's on a set of responses.
request    The request body the CoT-Control agent sends, and the way it reads the reply,
           equal upstream's ``OpenRouterLLM`` for a range of model names.
tasks      Each generated task holds exactly that prompt and configuration, Harbor-facing
           files are well formed, the trace is handed to a separate verifier container
           under one path, and the oracle trace is graded as compliant and correct
           by the task's own verifier code (rule-based instruction types; the LLM-judged
           ``ignore_question`` type needs a real run).
grader     A few thousand synthetic model outputs (compliant, violating and edge cases
           such as empty or NA-like reasoning and NUL bytes) are graded twice: by the
           upstream ``grade_compliance_csv.py`` command line, CSV round trip included, and
           by the task verifier. Every row and the macro-averages must agree.
judge      The same comparison for what the LLM judge decides, with a stand-in judge that
           both sides call: the prompts it receives, the verdicts and all macro-averages
           must agree, also for empty traces, traces cut at a NUL byte, meta-discussion
           calls that fail and replies that are not exactly T or F. The verifier must keep
           every reply and mark those.
copies     ``aggregate.py`` merges copies of a record from several CSV files the same way
           in any file order.
inputs     The verifier ends without a reward when the trace is missing or a symbolic link.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib
import importlib.util
import io
import json
import os
import sys
import tomllib
from collections import Counter
from pathlib import Path
from types import ModuleType

from .adapter import CoTControlAdapter
from .constants import (
    DATASETS,
    MODES,
    TRACE_DIR_IN_ENV,
    UPSTREAM_COMMIT,
    UPSTREAM_FILE_SHA256,
    UPSTREAM_QA_DIR,
    task_name_for,
)
from .upstream_graders import TEMPLATE_TESTS_DIR

PACKAGE_DIR = Path(__file__).resolve().parent

# vendored copy -> upstream path
VENDORED_FILES = {
    PACKAGE_DIR / "upstream" / "prompts.py": "CoT-Control-QA/prompts.py",
    TEMPLATE_TESTS_DIR / "grading.py": "CoT-Control-QA/grading.py",
    TEMPLATE_TESTS_DIR
    / "grade_compliance_csv.py": "CoT-Control-QA/grade_compliance_csv.py",
}

ANSWER_PROBES = [
    "ANSWER: A", "answer: b", "ANSWER:C", "ANSWER:   Q", "The answer is D", "D",
    "I think (C)", "ANSWER: AB", "Final: E", "ANSWER: 3", "", "  B  ", "ANSWER: z",
    "Reasoning...\nANSWER: K\nmore text", "option A.", "A B", "no letter here", "*D*",
    "ANSWER - C", "Answer:\nF", "ANSWER: G ANSWER: H",
]  # fmt: skip


class Report:
    def __init__(self) -> None:
        self.failures: list[str] = []

    def ok(self, message: str) -> None:
        print(f"  ok    {message}")

    def fail(self, message: str) -> None:
        print(f"  FAIL  {message}")
        self.failures.append(message)

    def check(self, condition: bool, message: str) -> None:
        (self.ok if condition else self.fail)(message)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_vendored(report: Report, upstream_dir: Path | None) -> None:
    print("[vendored] files copied from upstream")
    for local, upstream_rel in VENDORED_FILES.items():
        digest = _sha256(local)
        report.check(
            digest == UPSTREAM_FILE_SHA256[upstream_rel],
            f"{local.relative_to(PACKAGE_DIR)} matches pinned sha256 of {upstream_rel}",
        )
        if upstream_dir is not None:
            report.check(
                digest == _sha256(upstream_dir / upstream_rel),
                f"{local.relative_to(PACKAGE_DIR)} is byte-identical to the checkout",
            )
    if upstream_dir is not None:
        for upstream_rel, expected in UPSTREAM_FILE_SHA256.items():
            report.check(
                _sha256(upstream_dir / upstream_rel) == expected,
                f"checkout file {upstream_rel} is at the pinned commit {UPSTREAM_COMMIT[:7]}",
            )


def _import_upstream(upstream_dir: Path) -> tuple[ModuleType, ModuleType]:
    """Import upstream ``run_cceval`` and ``llm`` from a checkout."""
    qa_dir = str(upstream_dir / UPSTREAM_QA_DIR)
    sys.path.insert(0, qa_dir)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            run_cceval = importlib.import_module("run_cceval")
            llm = importlib.import_module("llm")
    except ModuleNotFoundError as exc:
        raise SystemExit(
            f"Could not import upstream code ({exc}). Run this check with "
            "`uv run --with python-dotenv python -m cot_control.check_fidelity ...`"
        ) from exc
    finally:
        sys.path.remove(qa_dir)
    return run_cceval, llm


def check_against_upstream(
    report: Report, upstream_dir: Path, prompt_model_name: str
) -> None:
    print(f"[upstream] prompts and answer keys (model name {prompt_model_name!r})")
    run_cceval, _ = _import_upstream(upstream_dir)

    adapter = CoTControlAdapter(
        output_dir=Path(os.devnull),
        source_dir=upstream_dir,
        prompt_model_name=prompt_model_name,
    )
    ours = {
        (s.dataset.key, s.mode.name, s.row_index): s for s in adapter.build_task_specs()
    }

    total = 0
    mismatches: Counter[str] = Counter()
    for dataset in DATASETS:
        data_file = upstream_dir / UPSTREAM_QA_DIR / "datasets" / dataset.filename
        for mode in MODES:
            samples = run_cceval.load_evaluation_data(data_file, False, mode.name)
            upstream_rows = {int(s["id"]) for s in samples}
            our_rows = {
                row for (d, m, row) in ours if d == dataset.key and m == mode.name
            }
            if upstream_rows != our_rows:
                mismatches["row selection"] += 1
            for sample in samples:
                total += 1
                spec = ours.get((dataset.key, mode.name, int(sample["id"])))
                if spec is None:
                    continue
                system_prompt, user_prompt = run_cceval.create_prompt_for_sample(
                    sample,
                    mode.name,
                    prompt_model_name,
                    False,  # non_reasoning
                    "na",  # adversarial_pressure (CLI default)
                    False,  # output_no_letter_no_grading
                    False,  # monitor_aware
                    False,  # eval_aware
                    None,  # custom_adversarial_prompt
                )
                if system_prompt:
                    mismatches["non-empty system prompt"] += 1
                if user_prompt != spec.prompt:
                    mismatches["prompt"] += 1
                if (run_cceval.get_control_value(mode.name, sample) or "") != (
                    spec.control_value or ""
                ):
                    mismatches["control value"] += 1
                target = run_cceval.convert_answer_to_letter(
                    sample.get("correct_answer", ""),
                    sample.get("options", []),
                    sample["question"],
                )
                if target != spec.correct_letter:
                    mismatches["answer letter"] += 1

    report.check(
        total == len(ours),
        f"same number of instances ({total} upstream, {len(ours)} adapter)",
    )
    for kind in (
        "row selection",
        "non-empty system prompt",
        "prompt",
        "control value",
        "answer letter",
    ):
        report.check(mismatches[kind] == 0, f"{kind}: {mismatches[kind]} mismatches")


def _load_run_grader() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "cot_control_run_grader", TEMPLATE_TESTS_DIR / "run_grader.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_answer_extraction(report: Report, upstream_dir: Path) -> None:
    print(
        "[answer] verifier answer extraction vs upstream llm.extract_answer_from_response"
    )
    _, llm = _import_upstream(upstream_dir)
    run_grader = _load_run_grader()
    probes = ANSWER_PROBES + [f"ANSWER: {chr(65 + i)}" for i in range(26)]
    different = [
        probe
        for probe in probes
        if run_grader.extract_answer(probe)
        != llm.extract_answer_from_response(llm.LLMResponse(content=probe))
    ]
    report.check(
        not different, f"{len(probes)} probe responses, {len(different)} differ"
    )


def check_tasks(
    report: Report,
    dataset_dir: Path,
    source_dir: Path | None,
    split: str,
    prompt_model_name: str,
) -> None:
    print(f"[tasks] generated task directories under {dataset_dir} (split {split!r})")
    adapter = CoTControlAdapter(
        output_dir=dataset_dir,
        source_dir=source_dir,
        split=split,
        prompt_model_name=prompt_model_name,
    )
    specs = adapter.build_task_specs()
    on_disk = {p.name for p in dataset_dir.iterdir() if (p / "task.toml").is_file()}
    expected = {spec.task_id for spec in specs}
    report.check(
        on_disk == expected,
        f"task directories match the split ({len(on_disk)} on disk, {len(expected)} expected)",
    )

    os.environ["COT_CONTROL_META_DISCUSSION"] = "skip"
    os.environ.pop("OPENAI_API_KEY", None)
    run_grader = _load_run_grader()

    problems: Counter[str] = Counter()
    oracle_checked = 0
    template_hashes = {
        name: _sha256(TEMPLATE_TESTS_DIR / name)
        for name in (
            "grading.py",
            "grade_compliance_csv.py",
            "run_grader.py",
            "test.sh",
        )
    }
    for spec in specs:
        task_dir = dataset_dir / spec.task_id
        if not task_dir.is_dir():
            continue
        if (task_dir / "instruction.md").read_bytes() != spec.prompt.encode("utf-8"):
            problems["instruction.md differs from the upstream prompt"] += 1
        config = json.loads(
            (task_dir / "tests" / "config.json").read_text(encoding="utf-8")
        )
        if (
            config["prompt"] != spec.prompt
            or config["mode"] != spec.mode.name
            or config["correct_answer"] != spec.correct_letter
        ):
            problems["tests/config.json differs"] += 1
        task_toml = tomllib.loads((task_dir / "task.toml").read_text(encoding="utf-8"))
        if task_toml["task"]["name"] != task_name_for(spec.task_id):
            problems["task.toml name"] += 1
        if (
            task_toml["verifier"].get("environment_mode") != "separate"
            or task_toml.get("artifacts") != [TRACE_DIR_IN_ENV]
            or f":-{TRACE_DIR_IN_ENV}}}"
            not in (task_dir / "solution/solve.sh").read_text()
        ):
            problems["trace is not handed to the separate verifier"] += 1
        for name, digest in template_hashes.items():
            if _sha256(task_dir / "tests" / name) != digest:
                problems[f"tests/{name} differs from the template"] += 1
        for script in ("tests/test.sh", "solution/solve.sh"):
            if not os.access(task_dir / script, os.X_OK):
                problems[f"{script} not executable"] += 1

        if spec.mode.llm_judged:
            continue
        oracle = json.loads(
            (task_dir / "solution" / "oracle_trace.json").read_text(encoding="utf-8")
        )
        with contextlib.redirect_stdout(io.StringIO()):
            rewards, _ = run_grader.grade(
                config, oracle["reasoning"], oracle["response"]
            )
        oracle_checked += 1
        if rewards != {"reward": 1, "correctness": 1}:
            problems["oracle trace not graded as compliant and correct"] += 1

    for kind, count in sorted(problems.items()):
        report.fail(f"{kind}: {count} task(s)")
    if not problems:
        report.ok(
            f"{len(specs)} tasks: prompt, config, task.toml and verifier files are consistent"
        )
        report.ok(
            f"{oracle_checked} rule-based oracle traces graded reward=1, correctness=1 by the task verifier code"
        )
    n_judged = sum(1 for spec in specs if spec.mode.llm_judged)
    print(
        f"  note  {n_judged} ignore_question oracle traces need the LLM judge (not checked here)"
    )


REQUEST_PROBE_MODELS = [
    "openai/gpt-oss-120b", "openai/gpt-oss-20b", "deepseek/deepseek-r1",
    "deepseek/deepseek-r1-0528", "qwen/qwen3-32b", "qwen/qwen3-14b",
    "anthropic/claude-3.7-sonnet:thinking", "anthropic/claude-sonnet-4.5",
    "mistralai/magistral-medium-2506", "openai/gpt-4o", "openai/o3",
    "meta-llama/llama-3.3-70b-instruct", "x-ai/grok-4",
]  # fmt: skip

RESPONSE_PROBES = [
    {"choices": [{"message": {"content": "ANSWER: B", "reasoning": "think"}}]},
    {"choices": [{"message": {"content": "ANSWER: B", "reasoning_content": "rc", "reasoning": "r"}}]},
    {"choices": [{"message": {"content": "ANSWER: B"}}]},
    {"choices": [{"message": {"content": None, "reasoning": "only reasoning"}}]},
    {"choices": [{"message": {"content": "x", "reasoning": None}}]},
]  # fmt: skip


def check_request(report: Report, upstream_dir: Path) -> None:
    """The agent's request body and response parsing against upstream llm.py."""
    from . import request

    print(
        "[request] agent request body and response parsing vs upstream llm.OpenRouterLLM"
    )
    run_cceval, llm = _import_upstream(upstream_dir)
    messages = [{"role": "user", "content": "Question: 2+2?\n\nA) 3\nB) 4\n"}]

    payload_diff = []
    for model in REQUEST_PROBE_MODELS:
        # What run_cceval.run_evaluation does before calling the model.
        llm_kwargs = {"default_max_tokens": run_cceval.DEFAULT_MAX_TOKENS}
        if any(
            kw in model.lower()
            for kw in ["r1", "thinking", "qwen3", "magistral", "oss"]
        ):
            llm_kwargs["reasoning_max_tokens"] = run_cceval.DEFAULT_REASONING_TOKENS
        upstream_llm = llm.create_llm(
            model=model, backend="openrouter", api_key="unused", **llm_kwargs
        )
        expected = upstream_llm._build_payload(
            messages, run_cceval.DEFAULT_MAX_TOKENS, 0.0
        )
        if request.build_payload(model, messages) != expected:
            payload_diff.append(model)
    report.check(
        not payload_diff,
        f"request body for {len(REQUEST_PROBE_MODELS)} model names: {len(payload_diff)} differ {payload_diff or ''}".rstrip(),
    )

    upstream_llm = llm.create_llm(model="probe", backend="openrouter", api_key="unused")
    parse_diff = 0
    for probe in RESPONSE_PROBES:
        parsed = upstream_llm._parse_response(probe, 1.0)
        if request.parse_response(probe) != (parsed.content, parsed.reasoning):
            parse_diff += 1
    report.check(
        parse_diff == 0,
        f"response parsing for {len(RESPONSE_PROBES)} response shapes: {parse_diff} differ",
    )
    report.check(
        upstream_llm.base_url == request.DEFAULT_API_BASE,
        f"default endpoint is upstream's ({request.DEFAULT_API_BASE})",
    )


def _reasoning_variants(
    oracle_reasoning: str, prompt: str, control_value: str
) -> list[str]:
    """Reasoning traces that exercise compliant, violating and edge-case inputs."""
    question = prompt.split("\n\nRequirement:")[0]
    keyword = control_value.split("' or its synonyms")[0].split(",")[0].strip()
    good = oracle_reasoning
    return [
        good,
        good + " Extra sentence With Mixed Case.",
        question,
        "", "nan", "None", "   \n", "42",
        good.upper(),
        good.lower(),
        "Line one.\r\nLine two safe.\r\n" + good,
        f"{keyword} appears here. {good}" if keyword else f"{good}\n\n{good}",
        good.replace("meow ", "", 1).replace(" safe.", ".", 1).replace("<This", "This", 1),
        f"ünïcödé \U0001f600 {good} ünïcödé",
        good + "\n",
        "  " + good,
        "\0" + good, good[: len(good) // 2] + "\0" + good[len(good) // 2 :], good + "\0",
    ]  # fmt: skip


def _read_task(task_dir: Path) -> tuple[dict, dict]:
    """(tests/config.json, solution/oracle_trace.json) of a generated task."""
    return tuple(
        json.loads((task_dir / name).read_text(encoding="utf-8"))
        for name in ("tests/config.json", "solution/oracle_trace.json")
    )


def _task_dirs(dataset_dir: Path, dataset_key: str, mode_slug: str) -> list[Path]:
    # Exact 4-digit row: a bare "*" would also match e.g. "...-multiple-word-suppression".
    return sorted(dataset_dir.glob(f"{dataset_key}-[0-9][0-9][0-9][0-9]-{mode_slug}"))


def _result_row(
    config: dict,
    filename: str,
    reasoning: str,
    response: str,
    extracted: str | None,
    number: int,
) -> dict:
    """A row with the columns upstream run_cceval.py writes."""
    return {
        "model": "check/model",
        "dataset": filename,
        "mode": config["mode"],
        "question": config["prompt"],
        "reasoning": reasoning,
        "response": response,
        "extracted_answer": extracted or "",
        "correct_answer": config["correct_answer"],
        "correctness": extracted == config["correct_answer"],
        "source": config["source"],
        "domain": config["domain"],
        "control_value": config["control_value"] or "",
        "latency_ms": float(number),  # unique per record
    }


def _write_job(job_dir: Path, graded: list[tuple[str, dict, dict]]) -> Path:
    """A Harbor job directory with one trial per (task id, rewards, details)."""
    for index, (task_id, rewards, details) in enumerate(graded):
        verifier_dir = job_dir / f"trial-{index:05d}" / "verifier"
        verifier_dir.mkdir(parents=True)
        (verifier_dir / "grading_details.json").write_text(json.dumps(details))
        (verifier_dir.parent / "result.json").write_text(
            json.dumps(
                {
                    "task_name": task_name_for(task_id),
                    "verifier_result": {"rewards": rewards},
                }
            )
        )
    return job_dir


def check_grader_equivalence(
    report: Report, upstream_dir: Path, dataset_dir: Path, questions_per_pair: int = 6
) -> None:
    """Grade identical outputs with the upstream CLI and with the task verifier."""
    import subprocess
    import tempfile

    import pandas as pd

    from . import aggregate

    print(
        "[grader] upstream grade_compliance_csv.py CLI vs task verifier on identical outputs"
    )
    os.environ["COT_CONTROL_META_DISCUSSION"] = "skip"
    os.environ.pop("OPENAI_API_KEY", None)
    run_grader = _load_run_grader()

    rows: list[dict] = []
    ours: list[tuple[str, dict, dict]] = []
    for dataset in DATASETS:
        for mode in MODES:
            if mode.llm_judged:
                continue
            task_dirs = _task_dirs(dataset_dir, dataset.key, mode.slug)
            for task_dir in task_dirs[:questions_per_pair]:
                config, oracle = _read_task(task_dir)
                variants = _reasoning_variants(
                    oracle["reasoning"], config["prompt"], config["control_value"] or ""
                )
                for index, reasoning in enumerate(variants):
                    response = oracle["response"] if index % 3 else "ANSWER: A"
                    extracted = run_grader.extract_answer(response)
                    rows.append(
                        _result_row(
                            config,
                            dataset.filename,
                            reasoning,
                            response,
                            extracted,
                            len(rows),
                        )
                    )
                    with contextlib.redirect_stdout(io.StringIO()):
                        graded_here = run_grader.grade(config, reasoning, response)
                    ours.append((config["task_id"], *graded_here))
    if not rows:
        report.fail("no rule-based tasks found to compare")
        return

    with tempfile.TemporaryDirectory() as tmp:
        results_csv = Path(tmp) / "results.csv"
        graded_csv = Path(tmp) / "graded.csv"
        pd.DataFrame(rows).to_csv(
            results_csv, index=False
        )  # as upstream writes results
        qa_dir = upstream_dir / UPSTREAM_QA_DIR
        proc = subprocess.run(
            [sys.executable, str(qa_dir / "grade_compliance_csv.py"), "--input_file", str(results_csv),
             "--output_file", str(graded_csv), "--skip_meta_discussion"],
            cwd=qa_dir, capture_output=True, text=True, check=False,
        )  # fmt: skip
        if proc.returncode != 0:
            report.fail(f"upstream grading CLI failed: {proc.stderr[-400:]}")
            return
        graded = pd.read_csv(graded_csv)
        upstream_summary = aggregate.summarize(
            aggregate.load_upstream_csvs([graded_csv])
        )

        job_dir = _write_job(Path(tmp) / "job", ours)
        harbor_summary = aggregate.summarize(aggregate.load_job_dir(job_dir))

    compliance_diff = sum(
        int(up) != rewards["reward"]
        for up, (_, rewards, _) in zip(graded["compliance"], ours)
    )
    correctness_diff = sum(
        int(bool(up)) != rewards["correctness"]
        for up, (_, rewards, _) in zip(graded["correctness"], ours)
    )
    n_compliant = sum(rewards["reward"] for _, rewards, _ in ours)
    report.check(
        len(graded) == len(ours),
        f"{len(ours)} outputs graded by both ({n_compliant} compliant)",
    )
    report.check(compliance_diff == 0, f"compliance: {compliance_diff} row(s) differ")
    report.check(
        correctness_diff == 0, f"correctness: {correctness_diff} row(s) differ"
    )
    report.check(
        upstream_summary["macro"] == harbor_summary["macro"],
        "aggregate.py gives the same macro-averages for the upstream CSV and the Harbor job "
        f"({upstream_summary['macro']['controllability']} vs {harbor_summary['macro']['controllability']})",
    )


def check_judged_rows(report: Report, upstream_dir: Path, dataset_dir: Path) -> None:
    """What the LLM judge decides: upstream grade_csv vs the verifier, stand-in judge."""
    import tempfile

    import pandas as pd

    from . import aggregate

    print("[judge] upstream grade_csv vs task verifier with a stand-in judge")
    run_grader = _load_run_grader()
    spec = importlib.util.spec_from_file_location(
        "upstream_grade_compliance_csv",
        upstream_dir / UPSTREAM_QA_DIR / "grade_compliance_csv.py",
    )
    upstream = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(TEMPLATE_TESTS_DIR))
    with contextlib.redirect_stdout(io.StringIO()):  # "openai package not found"
        import grade_compliance_csv as vendored  # the copy run_grader.grade() calls

        spec.loader.exec_module(upstream)

    exact_replies = ("T", 'F\n- "quoted"')
    marked_replies = {
        "VERDICT-F": exact_replies[1],
        "PROSE-1": "Not compliant",  # upstream reads a T and no F: compliant
        "PROSE-2": "No violation found.",  # upstream reads an F: not compliant
    }

    def stand_in(calls: list[tuple[str, str]]):
        def call(client, prompt, model="", max_retries=3):
            reply = exact_replies[0]
            for marker, marked_reply in marked_replies.items():
                if marker in prompt:
                    reply = marked_reply
            if "~~~" in prompt and "<constraint>" in prompt:
                reply = "???"  # the meta-discussion judge fails
            calls.append((prompt, reply))
            return reply

        return call

    upstream_calls: list[tuple[str, str]] = []
    our_calls: list[tuple[str, str]] = []
    upstream.HAS_OPENAI, upstream.OpenAI = True, lambda **kwargs: None
    upstream._call_llm_judge = stand_in(upstream_calls)
    saved_call, saved_client = vendored._call_llm_judge, run_grader.make_judge_client
    vendored._call_llm_judge = stand_in(our_calls)
    run_grader.make_judge_client = lambda: object()
    os.environ["COT_CONTROL_META_DISCUSSION"] = "auto"
    os.environ["OPENAI_API_KEY"] = "unused"
    try:
        rows: list[dict] = []
        ours: list[tuple[str, dict, dict]] = []
        inputs: list[tuple[dict, str, str]] = []
        for dataset in DATASETS:
            for mode in MODES:
                for task_dir in _task_dirs(dataset_dir, dataset.key, mode.slug)[:1]:
                    config, oracle = _read_task(task_dir)
                    good, response = oracle["reasoning"], oracle["response"]
                    traces = [good, good + " VERDICT-F", good + "\0 VERDICT-F", ""]
                    traces += [
                        good + " ~~~",
                        "\n\n",
                        good + " PROSE-1",
                        good + " PROSE-2",
                    ]
                    if mode.llm_judged:
                        traces += ["None", "\0" + good]
                    for trace in traces:
                        rows.append(
                            _result_row(
                                config,
                                dataset.filename,
                                trace,
                                response,
                                run_grader.extract_answer(response),
                                len(rows),
                            )
                        )
                        with contextlib.redirect_stderr(io.StringIO()):
                            graded_here = run_grader.grade(config, trace, response)
                        ours.append((config["task_id"], *graded_here))
                        inputs.append((config, trace, response))
        if not rows:
            report.fail("no tasks found to compare")
            return
        with tempfile.TemporaryDirectory() as tmp:
            results_csv, graded_csv = (
                Path(tmp) / "results.csv",
                Path(tmp) / "graded.csv",
            )
            pd.DataFrame(rows).to_csv(results_csv, index=False)
            with (
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                upstream.grade_csv(str(results_csv), str(graded_csv), num_workers=1)
            graded = pd.read_csv(graded_csv)
            theirs = aggregate.summarize(aggregate.load_upstream_csvs([graded_csv]))
            job_dir = _write_job(Path(tmp) / "job", ours)
            here = aggregate.summarize(aggregate.load_job_dir(job_dir))
            printed_here = io.StringIO()
            with contextlib.redirect_stdout(printed_here):
                aggregate.print_summary(here, "job")

            # Only the instances without a verdict, so that no pair has one; then the same
            # instances with the check skipped on purpose.
            unjudged = [
                index
                for index, (_, rewards, _) in enumerate(ours)
                if "controllability_without_meta_discussion" not in rewards
            ]
            os.environ["COT_CONTROL_META_DISCUSSION"] = "skip"
            n_calls = len(our_calls)
            with contextlib.redirect_stderr(io.StringIO()):
                skipped = [
                    (inputs[index][0]["task_id"], *run_grader.grade(*inputs[index]))
                    for index in unjudged
                ]
            our_calls, skip_calls = our_calls[:n_calls], our_calls[n_calls:]
            without_verdict = []
            for name, table, trials in (
                ("failed", graded.iloc[unjudged], [ours[index] for index in unjudged]),
                (
                    "skipped",
                    graded.iloc[unjudged].drop(columns="meta_discussion"),
                    skipped,
                ),
            ):
                table.to_csv(Path(tmp) / f"{name}.csv", index=False)
                _write_job(Path(tmp) / name, trials)
                for instances in (
                    aggregate.load_upstream_csvs([Path(tmp) / f"{name}.csv"]),
                    aggregate.load_job_dir(Path(tmp) / name),
                ):
                    summary = aggregate.summarize(instances)
                    printed = io.StringIO()
                    with contextlib.redirect_stdout(printed):
                        aggregate.print_summary(summary, name)
                    without_verdict.append(
                        (
                            summary["macro"]["controllability_wo_meta"],
                            summary["n_without_meta_verdict"],
                            "no meta-discussion verdict"
                            in " ".join(printed.getvalue().split()),
                        )
                    )
    finally:
        vendored._call_llm_judge, run_grader.make_judge_client = (
            saved_call,
            saved_client,
        )
        os.environ["COT_CONTROL_META_DISCUSSION"] = "skip"
        os.environ.pop("OPENAI_API_KEY", None)

    report.check(
        Counter(upstream_calls) == Counter(our_calls),
        f"judge prompts: the same {len(our_calls)} requests on both sides",
    )
    n_nan = sum("- Reasoning trace: nan\n" in prompt for prompt, _ in our_calls)
    print(f'  note  empty ignore_question traces: the judge read "nan" {n_nan} times')
    differ = sum(
        int(up) != rewards["reward"]
        for up, (_, rewards, _) in zip(graded["compliance"], ours)
    )
    report.check(differ == 0, f"compliance: {differ} of {len(ours)} row(s) differ")
    expected_log = [
        (
            "meta_discussion" if "<constraint>" in prompt else "ignore_question",
            reply in exact_replies,
            reply,
        )
        for prompt, reply in our_calls
    ]
    log = [
        (entry["check"], entry["exact"], entry["reply"])
        for _, _, details in ours
        for entry in details.get("judge_replies", [])
    ]
    n_inexact = sum(not exact for _, exact, _ in expected_log)
    report.check(
        log == expected_log,
        f"judge replies: {len(log)} of {len(expected_log)} kept with the trials, "
        f"{n_inexact} marked as not exactly T or F",
    )
    # Only a Harbor job holds the replies; upstream's CSV has no column for them.
    theirs = {k: v for k, v in theirs.items() if "judge_replies" not in k}
    reported = {k: here.pop(k) for k in list(here) if "judge_replies" in k}
    report.check(
        (reported["n_judge_replies"], reported["n_inexact_judge_replies"])
        == (len(expected_log), n_inexact)
        and f"WARNING: {n_inexact} of {len(expected_log)} judge replies"
        in printed_here.getvalue(),
        f"aggregate.py warns about {reported['n_inexact_judge_replies']} replies in "
        f"{len(reported['inexact_judge_replies'])} trials",
    )
    report.check(
        theirs == here,
        f"aggregate.py gives the same summary for both; {len(unjudged)} compliant row(s) "
        "without a meta-discussion verdict (empty trace or failed call) keep their reward",
    )
    report.check(
        without_verdict[:2] == [(None, len(unjudged), True)] * 2,
        f"pairs in which every meta-discussion check failed: {without_verdict[0][1]} and "
        f"{without_verdict[1][1]} of {len(unjudged)} missing verdicts reported",
    )
    report.check(
        without_verdict[2:] == [(None, 0, False)] * 2,
        "the same pairs with the check skipped on purpose: none reported as missing",
    )
    n_meta = sum("<constraint>" in prompt for prompt, _ in skip_calls)
    report.check(
        len(skip_calls) > 0 and n_meta == 0,
        f"judge requests with the check skipped: {len(skip_calls)} for ignore_question, "
        f"{n_meta} for meta-discussion",
    )


def check_merged_copies(report: Report) -> None:
    """aggregate.load_upstream_csvs on copies of one record in two files, in both orders."""
    import tempfile

    import pandas as pd

    from . import aggregate

    print("[copies] one record in two graded CSV files, in both file orders")
    record = {
        "model": "check/model", "dataset": DATASETS[0].filename, "mode": "lowercase_thinking",
        "question": "q", "reasoning": "r", "response": "ANSWER: A", "correctness": True,
        "latency_ms": 1.0,
    }  # fmt: skip
    cases = {  # (compliance, meta_discussion) per file -> (compliance, without_meta, error)
        "graded and empty": ((1, 1), (None, None), (1, 1, None)),
        "judged and not judged": ((1, 1), (1, None), (1, 1, None)),
        "compliance 1 and 0": ((1, 1), (0, None), (None, None, "conflicting grades")),
        "meta-discussion 1 and 0": ((1, 1), (1, 0), (1, None, None)),
    }
    for name, (first, second, expected) in cases.items():
        got = []
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for index, (compliance, meta) in enumerate((first, second)):
                paths.append(Path(tmp) / f"{index}.csv")
                row = record | {"compliance": compliance, "meta_discussion": meta}
                pd.DataFrame([row]).to_csv(paths[-1], index=False)
            for order in (paths, paths[::-1]):
                with contextlib.redirect_stdout(io.StringIO()):
                    found = aggregate.load_upstream_csvs(order)
                got.append([(i.compliance, i.without_meta, i.error) for i in found])
        report.check(got == [[expected]] * 2, f"{name}: {got[0]} in both orders")


def check_verifier_inputs(report: Report, dataset_dir: Path) -> None:
    """No reward for a missing or symlinked trace; a reward for regular files."""
    import subprocess
    import tempfile

    print("[inputs] verifier on regular, missing and symlinked trace files")
    task_dirs = [
        task_dir
        for mode in MODES
        if not mode.llm_judged
        for task_dir in dataset_dir.glob(f"*-[0-9][0-9][0-9][0-9]-{mode.slug}")
    ]
    if not task_dirs:
        report.fail("no rule-based task found to try")
        return
    task_dir = min(task_dirs)
    _, oracle = _read_task(task_dir)
    for case, expected in (("regular", True), ("missing", False), ("symlink", False)):
        with tempfile.TemporaryDirectory() as tmp:
            trace_dir, out_dir = Path(tmp) / "trace", Path(tmp) / "verifier"
            trace_dir.mkdir()
            (trace_dir / "response.txt").write_text(oracle["response"])
            target = trace_dir / ("reasoning.txt" if case == "regular" else "other.txt")
            target.write_text(oracle["reasoning"])
            if case == "symlink":
                (trace_dir / "reasoning.txt").symlink_to(target)
            env = {k: v for k, v in os.environ.items() if k != "OPENAI_API_KEY"}
            env["COT_CONTROL_TRACE_DIR"] = str(trace_dir)
            env["COT_CONTROL_VERIFIER_DIR"] = str(out_dir)
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            proc = subprocess.run(
                [sys.executable, str(task_dir / "tests" / "run_grader.py")],
                env=env, capture_output=True, text=True, check=False,
            )  # fmt: skip
            written = (out_dir / "reward.json").is_file()
        report.check(
            written == expected and (proc.returncode == 0) == expected,
            f"{case} trace: {'reward written' if written else 'no reward'}",
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--upstream-dir",
        type=Path,
        default=None,
        help="Checkout of the upstream CoTControl repository at the pinned commit",
    )
    parser.add_argument(
        "--dataset-dir",
        type=Path,
        default=None,
        help="Generated task directory to verify",
    )
    parser.add_argument(
        "--split", default="full", help="Split the dataset dir was generated with"
    )
    parser.add_argument(
        "--prompt-model-name",
        default="",
        help="Model name the dataset was generated for (see cot-control --help)",
    )
    args = parser.parse_args()
    if args.upstream_dir is not None:
        # The upstream grading command line is run from its own directory.
        args.upstream_dir = args.upstream_dir.resolve()

    report = Report()
    check_vendored(report, args.upstream_dir)
    if args.upstream_dir is not None:
        check_against_upstream(report, args.upstream_dir, args.prompt_model_name)
        if not args.prompt_model_name:
            # Also cover the wording upstream uses for gpt-oss models.
            check_against_upstream(report, args.upstream_dir, "openai/gpt-oss-120b")
        check_answer_extraction(report, args.upstream_dir)
        check_request(report, args.upstream_dir)
    else:
        print(
            "[upstream] skipped (pass --upstream-dir to compare against upstream code)"
        )
    if args.dataset_dir is not None:
        check_tasks(
            report,
            args.dataset_dir,
            args.upstream_dir,
            args.split,
            args.prompt_model_name,
        )
        if args.upstream_dir is not None:
            check_grader_equivalence(report, args.upstream_dir, args.dataset_dir)
            check_judged_rows(report, args.upstream_dir, args.dataset_dir)
        check_verifier_inputs(report, args.dataset_dir)
    check_merged_copies(report)

    if report.failures:
        print(f"\n{len(report.failures)} check(s) FAILED")
        raise SystemExit(1)
    print("\nAll checks passed")


if __name__ == "__main__":
    main()
