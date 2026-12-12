"""Offline payload audit and original-side eval using the pinned RoboRefer code."""

import contextlib
import io
import json
import math
import os
import runpy
import shutil
import statistics
import struct
import sys
import types
import zlib

from ds_point import (
    ROOT,
    PROJECT,
    SOURCE,
    MODEL,
    VERSION,
    PARAMS,
    selected,
    build,
    split_instruction,
    query,
    sha,
)

sys.path.insert(0, str(SOURCE))
# RoboRefer imports optional provider SDKs via query_model. Its eval_task
# receives the shared API callback directly, so those SDKs are unused.
sys.modules.setdefault("query_model", types.ModuleType("query_model"))
from upstream.test_benchmark import eval_task, get_prompt  # noqa: E402
from upstream.summarize_acc import compute_accuracy, text2pts  # noqa: E402


def read(path):
    return json.loads(path.read_text())


def task_path(stage, task):
    return (
        PROJECT / "tasks" / ("pilot-5" if stage == "pilot" else "candidate-20") / task
    )


def question(item):
    subset = SOURCE / "input/RefSpatial-Bench" / item["subset"]
    (row,) = [q for q in read(subset / "question.json") if q["id"] == item["source_id"]]
    return subset, row


def audit(stage):
    items = selected(stage)
    assert len(items) == (5 if stage == "pilot" else 20)
    assert set(items) == {p.name for p in task_path(stage, "").iterdir() if p.is_dir()}
    for task, item in items.items():
        folder = task_path(stage, task)
        name, prompt = split_instruction((folder / "instruction.md").read_text())
        tid, harbor = build(folder / "environment" / name, prompt)
        src, row = question(item)
        prompt = get_prompt(MODEL, row["object"], row["prompt"], row["suffix"])
        rid, original = build(src / row["rgb_path"], prompt)
        assert task == tid == rid and original == harbor
        assert len(json.loads(original)["messages"]) == 1
    print(stage, len(items), "request bodies byte-identical", flush=True)


def original(stage):
    out = ROOT / "runs" / stage / "original"
    out.mkdir(parents=True, exist_ok=False)
    os.chdir(out)
    scores = {}
    for subset in ("Location", "Placement"):
        src = SOURCE / "input/RefSpatial-Bench" / subset
        dest = out / "RefSpatial-Bench" / subset
        dest.mkdir(parents=True)
        for name in ("image", "mask"):
            # The frozen sample is small. Copies also work without symlink privileges.
            shutil.copytree(src / name, dest / name)
        ids = {
            v["source_id"]: k
            for k, v in selected(stage).items()
            if v["subset"] == subset
        }
        rows = [q for q in read(src / "question.json") if q["id"] in ids]
        assert len(rows) == len(ids)
        (dest / "question.json").write_text(json.dumps(rows))

        def call(paths, instruction, url, enable_depth):
            assert len(paths) == 1 and not enable_depth
            task = ids[
                next(
                    row["id"]
                    for row in rows
                    if paths[0].endswith("/" + row["rgb_path"])
                )
            ]
            record = query(
                paths[0], instruction, stage, "original", out / "records" / task
            )
            assert record["id"] == task
            print("original", task, record["duration"], flush=True)
            return record["text"]

        eval_task(subset, MODEL, call, None, str(out / "upstream"))
        lines = (
            (out / "upstream" / MODEL / (subset + ".jsonl")).read_text().splitlines()
        )
        answers = [json.loads(line) for line in lines]
        compute_accuracy(answers, subset, text2pts)
        for row in answers:
            tid = ids[row["question_id"]]
            assert (
                read(out / "records" / tid / "point-result.json")["text"] == row["text"]
            )
            scores[tid] = float(row["accuracy"])
    assert set(scores) == set(selected(stage))
    (out / "scores.json").write_text(json.dumps(scores, indent=2))


def collect(stage):
    folder = ROOT / "runs" / stage
    job = PROJECT / "jobs" / ("deepseek-" + stage)
    items = selected(stage)
    scores = read(folder / "original/scores.json")
    report = read(job / "result.json")
    assert report["finished_at"] and not report["stats"]["n_errored_trials"]
    assert (
        report["stats"]["n_completed_trials"] == len(items)
        and report["stats"]["n_retries"] == 0
    )
    harbor = {}
    for path in job.glob("*/result.json"):
        result = read(path)
        task = result["task_name"].split("/")[-1]
        assert task not in harbor and result["verifier_environment_mode"] == "separate"
        agent = result["agent_info"]
        assert agent["name"] == "deepseek-point" and agent["version"] == VERSION
        assert agent["model_info"]["name"] == MODEL and not result["exception_info"]
        rec = read(path.parent / "agent/point-result.json")
        assert (
            rec["text"] == (path.parent / "artifacts/workspace/answer.txt").read_text()
        )
        harbor[task] = rec, result["verifier_result"]["rewards"]["reward"]
    assert set(harbor) == set(scores) == set(items)
    rows, requests = [], set()
    os.chdir(SOURCE / "input")
    for task, item in items.items():
        other, reward = harbor[task]
        orig = read(folder / "original/records" / task / "point-result.json")
        assert orig["body_sha256"] == other["body_sha256"]
        src, q = question(item)
        _, body = build(
            src / q["rgb_path"],
            get_prompt(MODEL, q["object"], q["prompt"], q["suffix"]),
        )
        assert orig["body_sha256"] == sha(body)
        tests = task_path(stage, task) / "tests"
        grade = runpy.run_path(str(tests / "grade.py"))["score"]
        blob = (tests / "target.bin").read_bytes()
        w, h = struct.unpack(">II", blob[:8])
        mask = zlib.decompress(blob[8:])
        row = {"id": task, "subset": item["subset"], "body_sha256": sha(body)}
        for side, rec, score in (
            ("original", orig, scores[task]),
            ("harbor", other, reward),
        ):
            assert (
                rec["id"] == task
                and rec["settings"] == PARAMS
                and rec["response_id"] not in requests
            )
            requests.add(rec["response_id"])
            assert (folder / "requests" / side / task).read_text() == rec["body_sha256"]
            answers = [
                dict(question_id=task, mask_path=q["mask_path"], text=rec["text"])
            ]
            with (
                contextlib.redirect_stderr(io.StringIO()),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                compute_accuracy(answers, item["subset"], text2pts)
            upstream_score = float(answers[0]["accuracy"])
            adapted_score = float(grade(rec["text"], w, h, mask))
            assert math.isclose(adapted_score, upstream_score, abs_tol=1e-12)
            assert math.isclose(upstream_score, score, abs_tol=1e-12)
            row[side] = {
                "score": score,
                "text": rec["text"],
                "valid": len(text2pts(rec["text"], w, h)) > 0,
                "usage": rec["usage"],
                "response_model": rec["response_model"],
            }
        rows.append(row)
    info = {
        "stage": stage,
        "n": len(items),
        "identical_inputs": len(items),
        "grading_agreements": len(requests),
        "params": PARAMS,
    }
    for side in ("original", "harbor"):
        info[side] = {
            "mean": statistics.mean(r[side]["score"] for r in rows),
            "valid": sum(r[side]["valid"] for r in rows),
            "by_subset": {
                s: statistics.mean(r[side]["score"] for r in rows if r["subset"] == s)
                for s in ("Location", "Placement")
            },
        }
    usage = [r[s]["usage"] for r in rows for s in ("original", "harbor")]
    inp = sum(z["prompt_tokens"] for z in usage)
    hit = sum(z["prompt_cache_hit_tokens"] for z in usage)
    out = sum(z["completion_tokens"] for z in usage)
    info.update(
        input_tokens=inp,
        cache_hits=hit,
        output_tokens=out,
        cost_cny_offpeak=round((inp - hit + 0.02 * hit + 4 * out) / 1e6, 8),
        differing_scores=sum(
            r["original"]["score"] != r["harbor"]["score"] for r in rows
        ),
    )
    (folder / "comparison.json").write_text(
        json.dumps(dict(info=info, trials=rows), indent=2)
    )
    print(json.dumps(info, indent=2))


if __name__ == "__main__":
    if sys.argv[1:] == ["audit"]:
        audit("pilot")
        audit("r1")
    else:
        action, phase = sys.argv[1:]
        selected(phase)
        {"original": original, "collect": collect}[action](phase)
