"""Build independent upstream inputs and Harbor tasks for the fixed 20 cases."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from refspatial_bench.adapter import REVISION, RefspatialBenchAdapter, read_rows

UPSTREAM = "d97a995ad28376720a4c8beb64915c58ed16c844"
QUESTIONS = {
    "Location": "0c3a77a3f18e8b0a8a7c2609575d7c546a475d48b29c88bc18593ca2f9bf8ed4",
    "Placement": "4dd849b3032f6db30e954e40d50a75abaeaca98d82d3b8d35685398b9855837b",
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--roborefer", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=Path.home() / ".cache" / "refspatial-bench" / REVISION,
    )
    args = parser.parse_args()
    work = args.work.resolve()
    source = work / "source"
    source.mkdir(exist_ok=False, parents=True)
    (source / "upstream").mkdir()
    for file in ("test_benchmark.py", "summarize_acc.py"):
        data = subprocess.check_output(
            ["git", "-C", str(args.roborefer), "show", UPSTREAM + ":Evaluation/" + file]
        )
        (source / "upstream" / file).write_bytes(data)
    full = work / "tasks" / "candidate-20"
    ids = RefspatialBenchAdapter(full, args.cache_dir, split="parity").run()
    items = []
    for subset, expected in QUESTIONS.items():
        src = source / "input" / "RefSpatial-Bench" / subset
        (src / "image").mkdir(parents=True)
        (src / "mask").mkdir()
        cached = args.cache_dir / (subset + "-questions.json")
        if cached.exists():
            raw = cached.read_bytes()
        else:
            url = f"https://huggingface.co/datasets/BAAI/RefSpatial-Bench/resolve/{REVISION}/{subset}/question.json"
            with urllib.request.urlopen(url, timeout=120) as response:
                raw = response.read()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError("Question file revision mismatch")
        rows = []
        for q, rec in zip(
            json.loads(raw), read_rows(args.cache_dir, subset.lower()), strict=True
        ):
            tid = f"refspatial-bench-{subset.lower()}-{q['id']:03d}"
            if tid not in ids:
                continue
            if any(
                q[k] != rec[k] for k in ("id", "step", "prompt", "suffix", "object")
            ):
                raise ValueError(tid)
            for asset, field in (("image", "rgb_path"), ("mask", "mask_path")):
                path = Path(q[field])
                if len(path.parts) != 2 or path.parts[0] != asset or path.name == "..":
                    raise ValueError(field)
                (src / path).write_bytes(rec[asset]["bytes"])
            prompt = (q["prompt"] + " " + q["suffix"]).strip()
            items.append(
                dict(
                    id=tid,
                    subset=subset,
                    step=q["step"],
                    source_id=q["id"],
                    image_sha256=hashlib.sha256(rec["image"]["bytes"]).hexdigest(),
                    prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest(),
                )
            )
            rows.append(q)
        (src / "question.json").write_text(json.dumps(rows, indent=2), encoding="utf8")
    if {i["id"] for i in items} != set(ids) or len(items) != 20:
        raise ValueError("Task selection mismatch")
    pilot = [
        min(
            (i["id"] for i in items if i["step"] == step),
            key=lambda tid: hashlib.sha256(tid.encode()).digest(),
        )
        for step in range(1, 6)
    ]
    for tid in pilot:
        shutil.copytree(full / tid, work / "tasks" / "pilot-5" / tid)
    (source / "protocol.json").write_text(
        json.dumps(
            dict(pilot=pilot, items=items, upstream=UPSTREAM, dataset=REVISION),
            indent=2,
        )
    )
    print("Prepared", work, "without calling a model.")


if __name__ == "__main__":
    main()
