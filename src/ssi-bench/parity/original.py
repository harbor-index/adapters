"""One pass through the authors' SSI-Bench loader, prompts and evaluator.

Run in PIER-Lab/SSI-Bench at c996dccb94ad422c1994d9fb90e3eb67e251e463
with that checkout importable as vlmeval. Match the adapter's Pillow and
OpenAI SDK versions. The default is offline. Add --live only for approved runs.
"""

import argparse
import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

TSV_SHA256 = "e0e5948f9993d756906abd6b18997222ada5fd2bcd56d7fc530a028604433120"
UPSTREAM = {
    "dataset/ssi_bench.py": "6c64b12d16b4454efae5337cb7a07c7af71b2ae1e74b92e16c41547d7f6d1b8f",
    "dataset/ssi_bench_assets/prompts.py": "51ace9d8b3f0e455bcd5e1ed7297b2e25c30d199f3e78b6fbf89e0e18e94e370",
    "dataset/ssi_bench_assets/taxonomy.json": "3248252de837223218c2887be0cb9a906156d68589144cfd3b918a4676f879cf",
    "api/gpt.py": "ac79e84d44109aeab2f5c54331236bef46b63ab8afecd48f02952301ace0dff1",
    "smp/vlm.py": "18ab6e3ccf19857e4571c9cb2697aeceec27c7aa8256684741ccd611902271e2",
}


def prepare(source: Path, cache: Path, model: str):
    tsv = source / "SSI_Bench.tsv"
    with tsv.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != TSV_SHA256:
            raise ValueError("Unexpected SSI_Bench.tsv checksum")
    (cache / tsv.name).symlink_to(tsv.resolve())
    os.environ["LMUData"] = str(cache)
    import vlmeval
    from vlmeval.api.gpt import OpenAIWrapper
    from vlmeval.dataset.ssi_bench import SSIBenchDataset

    for name, digest in UPSTREAM.items():
        path = Path(vlmeval.__file__).parent / name
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Unexpected version of {name}")

    # Only use the wrapper to prepare inputs. Its network constructor logs
    # credentials, so the shared OpenAI SDK handles transport on both sides.
    class InputBuilder(OpenAIWrapper):
        def __init__(self):
            self.model = model
            self.system_prompt = None
            self.img_size = 512
            self.img_detail = "low"

    return SSIBenchDataset("SSI_Bench"), InputBuilder()


def payload_for(dataset, builder, row):
    prompt = dataset.build_prompt(row)
    return {
        "model": builder.model,
        "messages": builder.prepare_inputs(prompt),
        "temperature": 0,
        "n": 1,
        "max_tokens": 2048,
    }


def request(dataset, builder, row, client):
    payload = payload_for(dataset, builder, row)
    data = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    record = {
        "id": str(row["index"]),
        "task": row["task"],
        "model": builder.model,
        "payload_sha256": hashlib.sha256(data.encode()).hexdigest(),
    }
    if client is None:
        return record
    from openai import OpenAIError

    try:
        result = client.chat.completions.create(**payload)
    except OpenAIError as exc:
        return {**record, "failed_call": True, "error": type(exc).__name__}
    if not result.choices or result.choices[0].finish_reason == "content_filter":
        return {**record, "failed_call": True, "error": "no_valid_completion"}
    choice = result.choices[0]
    return {
        **record,
        "failed_call": False,
        "served_model": result.model,
        "response": (choice.message.content or "").strip(),
        "finish_reason": choice.finish_reason,
        "usage": result.usage.model_dump(exclude_none=True) if result.usage else None,
    }


def evaluate(dataset, rows, records, directory):
    import pandas as pd

    data = pd.DataFrame(
        [{k: row[k] for k in ("index", "answer", "task", "category")} for row in rows]
    )
    data["prediction"] = [r["response"] for r in records]
    path = directory / "predictions.tsv"
    data.to_csv(path, sep="\t", index=False)
    dataset.evaluate(str(path))
    scores = pd.read_excel(directory / "predictions_score.xlsx")
    if scores["index"].astype(str).tolist() != [r["id"] for r in records]:
        raise ValueError("Upstream score rows do not match prediction IDs")
    for record, score, pairwise in zip(
        records, scores["score"], scores["pairwise_score"], strict=True
    ):
        if score not in (0, 1) or not 0 <= pairwise <= 1:
            raise ValueError("Invalid upstream metrics")
        record.update(correct=bool(score), pairwise=float(pairwise))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument(
        "--task-ids-file", type=Path, required=True, help="One TSV index per line"
    )
    parser.add_argument("--model", required=True)
    parser.add_argument("--output", type=Path, required=True, help="New JSONL file")
    parser.add_argument(
        "--live", action="store_true", help="Send model requests (may incur charges)"
    )
    args = parser.parse_args()
    ids = args.task_ids_file.read_text(encoding="utf-8").splitlines()
    if not ids or len(set(ids)) != len(ids) or args.output.exists():
        parser.error(
            "Expected distinct IDs, a nonempty selection and a fresh output path"
        )
    with TemporaryDirectory() as tmp:
        dataset, builder = prepare(args.source_dir, Path(tmp), args.model)
        lookup = {str(r["index"]): r for r in dataset.data.to_dict("records")}
        if set(ids) - lookup.keys():
            parser.error("Unknown task IDs")
        rows = [lookup[uid] for uid in ids]
        client = None
        if args.live:
            from openai import OpenAI

            client = OpenAI(timeout=300.0, max_retries=3)
        try:
            # Preserve raw responses on interruption or upstream scoring failure.
            # Only the scored JSONL is eligible for comparison.
            journal = args.output.with_name(args.output.name + ".requests")
            records = []
            with (
                journal.open("x", encoding="utf-8") as out,
                ThreadPoolExecutor(max_workers=5) as pool,
            ):
                for record in pool.map(
                    lambda r: request(dataset, builder, r, client), rows
                ):
                    print(json.dumps(record, ensure_ascii=False), file=out, flush=True)
                    records.append(record)
            if any(r.get("failed_call") for r in records):
                raise SystemExit(
                    f"Incomplete run. Inspect failed_call records in {journal}"
                )
            if args.live:
                evaluate(dataset, rows, records, Path(tmp))
            with args.output.open("x", encoding="utf-8") as out:
                for record in records:
                    print(json.dumps(record, ensure_ascii=False), file=out)
        finally:
            if client is not None:
                client.close()


if __name__ == "__main__":
    main()
